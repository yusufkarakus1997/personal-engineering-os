"""Transcript text parser (V1.1). Produces a DRAFT for the user to review;
nothing is stored until the user confirms rows (``provenance=imported``,
``verified=false``). Transcript layouts differ between universities, so each
row carries the raw line, a confidence and the reasons it might be wrong."""
from __future__ import annotations

import re

CODE = r"(?P<code>[A-ZÇĞİÖŞÜ]{2,6}\s?-?\s?\d{3,4}[A-Z]?)"
LETTERS = ("AA", "BA", "BB", "CB", "CC", "DC", "DD", "FD", "FF", "NA", "DZ", "YT", "YZ", "EK", "G", "K", "P", "S", "U",
           "M", "EX", "W", "I", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F")
LETTER_RE = "|".join(re.escape(x) for x in sorted(LETTERS, key=len, reverse=True))
NUM = r"\d{1,2}(?:[.,]\d{1,2})?"
ROW_RE = re.compile(
    rf"^\s*{CODE}\s+(?P<name>.+?)\s+(?P<n1>{NUM})\s+(?:(?P<n2>{NUM})\s+)?(?:(?P<n3>{NUM})\s+)?(?P<letter>{LETTER_RE})"
    rf"(?:\s+(?P<pts>{NUM}))?\s*$")
TERM_RE = re.compile(r"(?P<y1>20\d\d|19\d\d)\s*[-/–]\s*(?P<y2>20\d\d|19\d\d)\s+(?P<season>Güz|Guz|GÜZ|Bahar|BAHAR|Yaz|YAZ|"
                     r"Fall|FALL|Spring|SPRING|Summer|SUMMER)", re.I)
SEASONS = {"güz": "fall", "guz": "fall", "fall": "fall", "bahar": "spring", "spring": "spring", "yaz": "summer", "summer": "summer"}
PASS_FAIL = {"FF": "failed", "FD": "failed", "F": "failed", "NA": "failed", "DZ": "failed", "U": "failed", "K": "failed",
             "W": "withdrawn", "I": "incomplete", "EX": "exempt", "M": "exempt", "YT": "passed", "G": "passed", "P": "passed",
             "S": "passed", "EK": "passed", "YZ": "failed"}


def _num(x: str | None) -> float | None:
    return None if x is None else float(x.replace(",", "."))


def parse(text: str, max_lines: int = 5000) -> dict:
    rows, unparsed = [], []
    term = None
    for raw in (text or "").splitlines()[:max_lines]:
        line = raw.replace(" ", " ").rstrip()
        if not line.strip():
            continue
        tm = TERM_RE.search(line)
        if tm and not ROW_RE.match(line):
            term = {"year": int(tm.group("y1")), "season": SEASONS[tm.group("season").lower()],
                    "title": f"{tm.group('y1')}-{tm.group('y2')} {tm.group('season').capitalize()}"}
            continue
        m = ROW_RE.match(line)
        if not m:
            if re.match(rf"^\s*{CODE}\b", line):
                unparsed.append(line.strip()[:200])
            continue
        nums = [_num(m.group(k)) for k in ("n1", "n2", "n3") if m.group(k)]
        issues = []
        credits = ects = None
        if len(nums) >= 2:
            # most layouts: (theory/practice/)credit then ECTS; the last number before the letter is ECTS
            credits, ects = nums[-2], nums[-1]
            if ects < credits:
                issues.append("AKTS kredi değerinden küçük; sütun sırası farklı olabilir")
        elif len(nums) == 1:
            ects = nums[0]
            issues.append("yalnızca bir sayısal sütun bulundu (AKTS varsayıldı)")
        letter = m.group("letter").upper()
        status = PASS_FAIL.get(letter, "passed")
        if term is None:
            issues.append("dönem başlığı bulunamadı")
        conf = 0.9 - 0.2 * len(issues)
        rows.append({"code": re.sub(r"\s|-", "", m.group("code")), "title": m.group("name").strip()[:200],
                     "credits": credits, "ects": ects, "letter": letter, "points": _num(m.group("pts")), "status": status,
                     "term": term, "confidence": round(max(0.1, conf), 2), "issues": issues, "raw": line.strip()[:240]})
    return {"rows": rows, "unparsed_lines": unparsed[:100], "terms": sorted({(r["term"] or {}).get("title") or "?" for r in rows}),
            "note": "Taslak: satırları kontrol edip onaylamadan hiçbir şey kaydedilmez. Ayrıştırma düzenlere göre hata yapabilir."}
