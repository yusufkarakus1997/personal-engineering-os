"""Editable technical glossary (data/glossary.json).

Only the terms that actually occur in a subtitle are sent to the model, which
keeps prompts short. The signature of the matched terms is part of the cache
key, so editing one term invalidates only the cached lines that use it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

log = logging.getLogger("ult.glossary")


class GlossaryTerm(BaseModel):
    model_config = {"extra": "forbid"}
    en: str = Field(min_length=1, max_length=80)
    tr: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=200)
    case_sensitive: bool = False

    @field_validator("en", "tr", "note")
    @classmethod
    def _strip(cls, v):
        if v is None:
            return v
        v = " ".join(v.split())
        if any(c in v for c in "<>"):
            raise ValueError("glossary text must not contain '<' or '>'")
        return v


class GlossaryCategory(BaseModel):
    model_config = {"extra": "forbid"}
    id: str = Field(pattern=r"^[a-z0-9_]{1,40}$")
    label: str = Field(min_length=1, max_length=60)
    enabled: bool = True
    terms: list[GlossaryTerm] = Field(default_factory=list, max_length=2000)


class GlossaryDoc(BaseModel):
    model_config = {"extra": "forbid"}
    version: int = Field(1, ge=1)
    description: str | None = Field(default=None, max_length=2000)
    categories: list[GlossaryCategory] = Field(default_factory=list, max_length=100)

    @field_validator("categories")
    @classmethod
    def _unique_ids(cls, v):
        ids = [c.id for c in v]
        if len(ids) != len(set(ids)):
            raise ValueError("category ids must be unique")
        return v


@dataclass(frozen=True)
class _Compiled:
    pattern: re.Pattern
    term: dict
    length: int


def _term_regex(term: GlossaryTerm) -> re.Pattern:
    words = term.en.split()
    body = r"[\s\-]+".join(re.escape(w) for w in words)
    # Optional English plural on the last word ("joint" also matches "joints").
    if words[-1][-1:].isalpha():
        body += r"(?:s|es)?"
    flags = 0 if term.case_sensitive else re.IGNORECASE
    return re.compile(r"(?<![\w])" + body + r"(?![\w])", flags)


class Glossary:
    def __init__(self, path: Path):
        self.path = path
        self.doc = GlossaryDoc()
        self._compiled: list[_Compiled] = []
        self.hash = "empty"
        self.load()

    # ------------------------------------------------------------- loading
    def load(self) -> None:
        if not self.path.exists():
            log.warning("glossary file %s not found; continuing with an empty glossary", self.path)
            self._apply(GlossaryDoc())
            return
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self._apply(GlossaryDoc.model_validate(raw))

    def _apply(self, doc: GlossaryDoc) -> None:
        compiled: list[_Compiled] = []
        for cat in doc.categories:
            if not cat.enabled:
                continue
            for t in cat.terms:
                compiled.append(_Compiled(
                    pattern=_term_regex(t),
                    term={"en": t.en, "tr": t.tr, "note": t.note, "category": cat.id},
                    length=len(t.en),
                ))
        # Longest terms first so "inverse kinematics" wins over "kinematics".
        compiled.sort(key=lambda c: -c.length)
        self.doc = doc
        self._compiled = compiled
        canonical = json.dumps(doc.model_dump(), sort_keys=True, ensure_ascii=False)
        self.hash = hashlib.sha256(canonical.encode()).hexdigest()[:16]

    def replace(self, doc: GlossaryDoc) -> None:
        """Validate, persist atomically (keeping a .bak) and activate."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(doc.model_dump(exclude_none=True), ensure_ascii=False, indent=2) + "\n"
        if self.path.exists():
            bak = self.path.with_suffix(self.path.suffix + ".bak")
            bak.write_bytes(self.path.read_bytes())
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".glossary-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._apply(doc)

    # ------------------------------------------------------------ matching
    @property
    def term_count(self) -> int:
        return len(self._compiled)

    def find(self, text: str, limit: int = 24) -> list[dict]:
        """Glossary terms occurring in ``text`` (longest first, non-overlapping)."""
        if not text or not self._compiled:
            return []
        taken: list[tuple[int, int]] = []
        found: list[tuple[int, dict]] = []
        seen: set[str] = set()
        for c in self._compiled:
            for m in c.pattern.finditer(text):
                s, e = m.span()
                if any(s < te and e > ts for ts, te in taken):
                    continue
                taken.append((s, e))
                key = c.term["en"].lower()
                if key not in seen:
                    seen.add(key)
                    found.append((s, c.term))
                break
        found.sort(key=lambda x: x[0])
        return [t for _, t in found[:limit]]

    @staticmethod
    def signature(terms: list[dict]) -> str:
        if not terms:
            return "none"
        canon = "|".join(f"{t['en']}={t['tr']}={t.get('note') or ''}" for t in sorted(terms, key=lambda t: t["en"].lower()))
        return hashlib.sha256(canon.encode()).hexdigest()[:16]
