"""Translation engine: cache → de-dup → priority gate → Qwen3 → validation.

Per line the flow is:
1. normalise the text; empty / letter-less lines (♪, "...") skip the model;
2. look up memory + SQLite cache;
3. join an identical in-flight request if there is one (duplicate detection);
4. wait for the GPU slot (live before prefetch);
5. call Ollama, clean the output, validate it (code tokens kept, really
   Turkish, not rambling) and retry once with a corrective note if needed;
6. store clean results in both cache layers.
"""
from __future__ import annotations

import asyncio
import json
import logging
import statistics
import time
from collections import deque
from dataclasses import dataclass, field

from .cache import TranslationCache, make_key
from .config import Settings
from .glossary import Glossary
from .ollama_client import ChatResult, OllamaClient, OllamaError, OllamaUnavailable
from .prompts import BATCH_SCHEMA, PROMPT_VERSION, build_batch_messages, build_single_messages
from .scheduler import (
    PRIORITY_BACKGROUND,
    PRIORITY_LIVE,
    PRIORITY_PREFETCH,
    InflightRegistry,
    PriorityGate,
    Ticket,
)
from .textutil import (
    clean_output,
    detect_language,
    has_letters,
    looks_untranslated,
    missing_tokens,
    normalize_text,
    protected_tokens,
    suspicious_length,
)

log = logging.getLogger("ult.translator")

PRIORITIES = {"live": PRIORITY_LIVE, "prefetch": PRIORITY_PREFETCH, "background": PRIORITY_BACKGROUND}

# Translation profiles (the extension's Fast / Balanced / Quality modes).
#   context:   how many preceding lines the model sees
#   following: how many upcoming lines it may see (only when the client knows them)
#   predict:   extra generation budget per character of input
PROFILES = {
    "fast": {"context": 1, "following": 0, "predict_factor": 0.9},
    "balanced": {"context": 3, "following": 0, "predict_factor": 1.0},
    "quality": {"context": 6, "following": 3, "predict_factor": 1.2},
}


class TranslationFailed(Exception):
    code = "translation_failed"


@dataclass
class TranslationResult:
    source: str
    translation: str
    language: str = "en"
    profile: str = "balanced"
    cached: bool = False
    cache_layer: str | None = None
    skipped: bool = False
    terms: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    model_ms: float | None = None
    attempts: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass
class _ModelOutput:
    translation: str
    model_ms: float
    attempts: int
    warnings: list[str]


class _Stats:
    def __init__(self) -> None:
        self.started = time.time()
        self.requests = 0
        self.cache_hits = 0
        self.skipped = 0
        self.model_calls = 0
        self.retries = 0
        self.failures = 0
        self.cancelled = 0
        self.latency_ms: deque[float] = deque(maxlen=200)   # uncached end-to-end
        self.model_ms: deque[float] = deque(maxlen=200)
        self.tok_per_s: deque[float] = deque(maxlen=200)
        self.last_latency_ms: float | None = None

    def snapshot(self) -> dict:
        def pct(values, q):
            if not values:
                return None
            s = sorted(values)
            return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 1)
        return {
            "requests": self.requests,
            "cache_hits": self.cache_hits,
            "skipped": self.skipped,
            "model_calls": self.model_calls,
            "retries": self.retries,
            "failures": self.failures,
            "cancelled": self.cancelled,
            "uncached_p50_ms": pct(self.latency_ms, 0.5),
            "uncached_p95_ms": pct(self.latency_ms, 0.95),
            "model_p50_ms": pct(self.model_ms, 0.5),
            "last_uncached_ms": self.last_latency_ms,
            "gen_tok_per_s": round(statistics.fmean(self.tok_per_s), 1) if self.tok_per_s else None,
            "samples": len(self.latency_ms),
        }


class Translator:
    def __init__(self, settings: Settings, client: OllamaClient, cache: TranslationCache,
                 glossary: Glossary):
        self.s = settings
        self.client = client
        self.cache = cache
        self.glossary = glossary
        self.gate = PriorityGate(settings.max_concurrency)
        self.inflight = InflightRegistry()
        self.stats = _Stats()
        self.warmup_state: dict = {"state": "idle"}
        self.last_live_at: float = 0.0  # wall time of the last sign of a watching user

    # ----------------------------------------------------------- helpers
    def _context(self, context: list[str] | None, limit: int | None = None) -> list[str]:
        out = []
        n = self.s.max_context_items if limit is None else min(limit, self.s.max_context_items)
        if n <= 0:
            return out
        for c in (context or [])[-n:]:
            c = normalize_text(c)[: self.s.max_context_chars]
            if c:
                out.append(c)
        return out

    def _following(self, following: list[str] | None, limit: int) -> list[str]:
        """Upcoming lines: the FIRST ``limit`` items (closest to the subtitle)."""
        out = []
        for c in (following or [])[:max(0, limit)]:
            c = normalize_text(c)[: self.s.max_context_chars]
            if c:
                out.append(c)
        return out

    def _terms(self, text: str, use_glossary: bool) -> list[dict]:
        if not use_glossary:
            return []
        return self.glossary.find(text, limit=self.s.max_glossary_terms_in_prompt)

    def _key(self, text: str, terms: list[dict], use_glossary: bool, profile: str = "balanced") -> str:
        sig = Glossary.signature(terms) if use_glossary else "off"
        return make_key(prompt_version=PROMPT_VERSION, model=self.s.model, glossary_sig=sig, text=text,
                        profile=profile)

    def _num_predict(self, text: str, profile: str = "balanced") -> int:
        factor = PROFILES.get(profile, PROFILES["balanced"])["predict_factor"]
        return min(self.s.num_predict_max, int(48 + len(text) * factor))

    # ------------------------------------------------------- single line
    async def translate(self, text: str, *, context: list[str] | None = None,
                        use_glossary: bool = True, priority: str = "live",
                        profile: str = "balanced", following: list[str] | None = None) -> TranslationResult:
        t0 = time.perf_counter()
        self.stats.requests += 1
        if priority == "live":
            self.last_live_at = time.time()
        profile = profile if profile in PROFILES else "balanced"
        src = normalize_text(text)
        if not src or not has_letters(src):
            self.stats.skipped += 1
            return TranslationResult(source=src, translation=src, skipped=True, profile=profile,
                                     latency_ms=round((time.perf_counter() - t0) * 1000, 2))
        if len(src) > self.s.max_text_chars:
            src = src[: self.s.max_text_chars]
        language = detect_language(src)
        if language == "tr":
            # Already Turkish (e.g. the platform picked a Turkish caption track).
            self.stats.skipped += 1
            return TranslationResult(source=src, translation=src, skipped=True, language="tr", profile=profile,
                                     latency_ms=round((time.perf_counter() - t0) * 1000, 2))
        terms = self._terms(src, use_glossary)
        key = self._key(src, terms, use_glossary, profile)
        term_names = [t["en"] for t in terms]

        hit = self.cache.get(key)
        if hit is not None:
            self.stats.cache_hits += 1
            return TranslationResult(source=src, translation=hit.translation, cached=True, language=language,
                                     profile=profile, cache_layer=hit.layer, terms=term_names,
                                     latency_ms=round((time.perf_counter() - t0) * 1000, 2))

        prof = PROFILES[profile]
        ctx = self._context(context, prof["context"])
        fol = self._following(following, prof["following"])
        prio = PRIORITIES.get(priority, PRIORITY_LIVE)

        async def job(ticket: Ticket) -> _ModelOutput:
            out = await self._translate_with_model(src, ctx, terms, ticket, following=fol, profile=profile)
            if out.warnings:
                # Imperfect output: reuse it this session, but do not persist it.
                self.cache.put_memory_only(key, out.translation)
            else:
                self.cache.put(key, source=src, translation=out.translation, model=self.s.model,
                               prompt_version=PROMPT_VERSION)
            return out

        try:
            out = await self.inflight.run(key, prio, job)
        except asyncio.CancelledError:
            self.stats.cancelled += 1
            raise
        latency = round((time.perf_counter() - t0) * 1000, 1)
        self.stats.latency_ms.append(latency)
        self.stats.last_latency_ms = latency
        return TranslationResult(source=src, translation=out.translation, terms=term_names,
                                 language=language, profile=profile,
                                 latency_ms=latency, model_ms=round(out.model_ms, 1),
                                 attempts=out.attempts, warnings=out.warnings)

    async def _call(self, ticket: Ticket, messages: list[dict], *, fmt=None,
                    num_predict: int | None = None) -> ChatResult:
        r: ChatResult = await self.gate.run(
            ticket, lambda: self.client.chat(messages, fmt=fmt, num_predict=num_predict)
        )
        self.stats.model_calls += 1
        self.stats.model_ms.append(r.wall_ms)
        if r.gen_tok_per_s:
            self.stats.tok_per_s.append(r.gen_tok_per_s)
        return r

    async def _translate_with_model(self, src: str, ctx: list[str], terms: list[dict],
                                    ticket: Ticket, *, following: list[str] | None = None,
                                    profile: str = "balanced") -> _ModelOutput:
        keep = protected_tokens(src)
        note = None
        total_ms = 0.0
        out = ""
        problems: list[str] = []
        for attempt in (1, 2):
            msgs = build_single_messages(src, context=ctx, terms=terms, keep=keep, retry_note=note,
                                         following=following)
            try:
                r = await self._call(ticket, msgs, num_predict=self._num_predict(src, profile))
            except OllamaError:
                self.stats.failures += 1
                raise
            total_ms += r.wall_ms
            out = clean_output(r.content, src)
            problems = self._problems(src, out, keep)
            if not problems:
                return _ModelOutput(out, total_ms, attempt, [])
            if attempt == 1:
                self.stats.retries += 1
                note = ("Your previous answer was invalid: " + "; ".join(problems)
                        + ". Translate the subtitle again and output only the Turkish translation.")
                log.info("retrying translation: %s", "; ".join(problems))
        if not out:
            self.stats.failures += 1
            raise TranslationFailed("model returned an empty translation")
        return _ModelOutput(out, total_ms, 2, problems)

    @staticmethod
    def _problems(src: str, out: str, keep: list[str]) -> list[str]:
        problems = []
        if not out:
            return ["the answer was empty"]
        missing = missing_tokens(keep, out)
        if missing:
            problems.append("keep these exactly as written: " + " | ".join(missing))
        if looks_untranslated(src, out):
            problems.append("the answer was not translated into Turkish")
        if suspicious_length(src, out):
            problems.append("the answer was much longer than the subtitle")
        return problems

    # ------------------------------------------------------------- batch
    async def translate_batch(self, items: list[tuple[str, str]], *, context: list[str] | None = None,
                              use_glossary: bool = True, priority: str = "prefetch",
                              mode: str = "sequential", profile: str = "balanced") -> tuple[list[dict], int]:
        """Translate many lines. Returns (results, model_calls_made).

        ``sequential`` (default) translates line by line, each line seeing the
        previous lines as context; this measured as fast as one big JSON call
        on qwen3:8b and never misaligns lines. ``json`` asks for all lines of a
        chunk in one structured-output call and falls back to sequential for a
        chunk whose ids do not line up.
        """
        calls_before = self.stats.model_calls
        rolling = list(self._context(context))
        results: dict[str, dict] = {}
        ollama_down: OllamaError | None = None

        pending: list[tuple[str, str]] = []
        for item_id, text in items:
            src = normalize_text(text)
            terms = self._terms(src, use_glossary)
            hit = (self.cache.get(self._key(src, terms, use_glossary, profile), record_miss=False)
                   if src and has_letters(src) else None)
            if hit is not None:
                self.stats.requests += 1
                self.stats.cache_hits += 1
                results[item_id] = {"id": item_id, "source": src, "translation": hit.translation,
                                    "cached": True, "error": None}
            else:
                pending.append((item_id, text))

        if mode == "json" and pending:
            pending = await self._batch_json(pending, rolling, use_glossary, priority, results)

        for item_id, text in pending:
            if ollama_down is not None:
                results[item_id] = {"id": item_id, "source": normalize_text(text), "translation": None,
                                    "cached": False, "error": ollama_down.code}
                continue
            try:
                # In quality mode the next items of the batch are the "following" context.
                idx = next((n for n, (iid, _) in enumerate(items) if iid == item_id), 0)
                fol = [t for _, t in items[idx + 1: idx + 4]] if profile == "quality" else None
                r = await self.translate(text, context=rolling, use_glossary=use_glossary, priority=priority,
                                         profile=profile, following=fol)
                results[item_id] = {"id": item_id, "source": r.source, "translation": r.translation,
                                    "cached": r.cached, "error": None}
                if r.source:
                    rolling = (rolling + [r.source])[-self.s.max_context_items:]
            except OllamaUnavailable as e:
                ollama_down = e
                results[item_id] = {"id": item_id, "source": normalize_text(text), "translation": None,
                                    "cached": False, "error": e.code}
            except (OllamaError, TranslationFailed) as e:
                results[item_id] = {"id": item_id, "source": normalize_text(text), "translation": None,
                                    "cached": False, "error": e.code}
        ordered = [results[i] for i, _ in items if i in results]
        return ordered, self.stats.model_calls - calls_before

    async def _batch_json(self, pending, rolling, use_glossary, priority, results) -> list:
        """Structured-output batch; returns the items that still need translating."""
        leftover = []
        size = self.s.batch_chunk_size
        prio = PRIORITIES.get(priority, PRIORITY_PREFETCH)
        for start in range(0, len(pending), size):
            chunk = pending[start:start + size]
            srcs = [normalize_text(t) for _, t in chunk]
            numbered = [(n + 1, s) for n, s in enumerate(srcs)]
            joined = " ".join(srcs)
            terms = self._terms(joined, use_glossary)
            keep = protected_tokens(joined)
            msgs = build_batch_messages(numbered, context=rolling, terms=terms, keep=keep)
            budget = min(4096, 64 + sum(24 + len(s) for s in srcs))
            try:
                r = await self._call(Ticket(prio), msgs, fmt=BATCH_SCHEMA, num_predict=budget)
                data = json.loads(r.content)
                got = {int(t["id"]): clean_output(str(t["tr"]), s)
                       for t, s in zip(data["translations"], srcs)}
            except (ValueError, KeyError, TypeError) as e:
                log.info("json batch unparsable (%s); falling back", type(e).__name__)
                leftover.extend(chunk)
                continue
            if sorted(got) != [n for n, _ in numbered] or not all(got.values()):
                log.info("json batch misaligned (%d/%d ids); falling back", len(got), len(chunk))
                leftover.extend(chunk)
                continue
            for (item_id, _), (n, src) in zip(chunk, numbered):
                tr = got[n]
                t_terms = self._terms(src, use_glossary)
                self.cache.put(self._key(src, t_terms, use_glossary), source=src, translation=tr,
                               model=self.s.model, prompt_version=PROMPT_VERSION)
                results[item_id] = {"id": item_id, "source": src, "translation": tr,
                                    "cached": False, "error": None}
            rolling = (rolling + srcs)[-self.s.max_context_items:]
        return leftover

    # ------------------------------------------------------------ warm-up
    async def warmup(self) -> dict:
        self.warmup_state = {"state": "warming", "started_at": time.time()}
        t0 = time.perf_counter()
        try:
            msgs = build_single_messages("Hi everyone, and welcome back to the course.", context=[],
                                         terms=[], keep=[])
            r = await self.gate.run(Ticket(PRIORITY_LIVE), lambda: self.client.warmup(msgs))
            self.warmup_state = {"state": "ready", "wall_ms": round(r.wall_ms, 1),
                                 "load_ms": round(r.load_ms, 1), "finished_at": time.time()}
        except asyncio.CancelledError:
            self.warmup_state = {"state": "idle"}
            raise
        except Exception as e:  # noqa: BLE001 - reported via /api/status
            self.warmup_state = {"state": "failed", "error": str(e)[:200],
                                 "wall_ms": round((time.perf_counter() - t0) * 1000, 1)}
            log.warning("warm-up failed: %s", e)
        return self.warmup_state
