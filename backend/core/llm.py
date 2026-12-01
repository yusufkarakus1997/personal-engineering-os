"""Shared qwen3 access for Engineering OS modules (v2.0.1: resumable generation).

Problem (measured in v2.0.0): Ollama serves one request at a time (NUM_PARALLEL=1) and live
captions arrive every 1-3 s, so a preempted OS answer was thrown away and restarted — while
captions flowed, the assistant never answered.

Scheduling now (live captions still first):
* Every OS call STREAMS tokens and holds a preemptible ticket. A live caption request cancels
  the stream (Ollama stops generating), but the text generated so far is KEPT (checkpoint).
* The call re-queues at once and resumes from that text (assistant prefill). Ollama keeps the
  prompt prefix in its KV cache, so a resume costs ~0.03 s, not a full prompt evaluation.
* Priority aging on PROGRESS (v2.0.1, measured): a preempted slice that still produced tokens
  lost nothing, so it does not count. Only when `aging_preemptions` slices in a row were
  preempted before their first token, or no token arrived for `aging_s` seconds, the next
  slice is protected (not preemptible) and capped to `protected_tokens` tokens. That bounds
  the extra wait of a live caption (≈ 0.3 s Ollama request overhead + protected_tokens / 46
  tok/s) and only happens when captions leave no gap at all (otherwise the job advances in
  the gaps between captions without delaying them).
* JSON answers: the first slice uses the JSON-schema grammar; resumed slices continue the
  partial JSON without grammar and generation stops as soon as the top-level object closes.
* Progress (state, tokens, preemptions, waiting time) is visible at /api/os/llm/jobs and a
  user can cancel a job there.
Results are always labelled provenance="model" by the callers; user/document text is wrapped
as DATA with '<' neutralised (prompt injection)."""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time

from ..notes import repair_truncated_json
from ..scheduler import PRIORITY_BACKGROUND, PRIORITY_PREFETCH, Ticket

log = logging.getLogger("ult.os.llm")
PRIORITY = {"interactive": PRIORITY_PREFETCH, "background": PRIORITY_BACKGROUND}
MODEL_DISCLAIMER = "Model çıktısı (qwen3:8b, yerel). Hatalı olabilir; doğrulanmış bilgi değildir."


def as_data(tag: str, text: str, limit: int = 6000) -> str:
    """Wrap untrusted text so the model treats it as data."""
    clean = str(text or "")[:limit].replace("<", "‹").replace(">", "›")
    return f"<{tag}>{clean}</{tag}>"


class LlmUnavailable(RuntimeError):
    code = "model_unavailable"


class LlmCancelled(RuntimeError):
    code = "cancelled"


class JsonScanner:
    """Incremental scanner: tells when the first top-level JSON object is complete."""

    def __init__(self):
        self.depth = 0
        self.started = False
        self.in_str = False
        self.esc = False
        self.end: int | None = None
        self.pos = 0

    def feed(self, text: str) -> bool:
        for ch in text:
            self.pos += 1
            if self.end is not None:
                break
            if self.in_str:
                if self.esc:
                    self.esc = False
                elif ch == "\\":
                    self.esc = True
                elif ch == '"':
                    self.in_str = False
                continue
            if ch == '"' and self.started:
                self.in_str = True
            elif ch == "{":
                self.depth += 1
                self.started = True
            elif ch == "}" and self.started:
                self.depth -= 1
                if self.depth == 0:
                    self.end = self.pos
        return self.end is not None


def first_json_object(text: str):
    sc = JsonScanner()
    if sc.feed(text):
        start = text.find("{")
        try:
            return json.loads(text[start:sc.end])
        except ValueError:
            pass
    out = repair_truncated_json(text)
    return out if isinstance(out, dict) else None


class Job:
    _ids = itertools.count(1)

    def __init__(self, title: str, priority: str):
        self.id = next(self._ids)
        self.title = title[:120]
        self.priority = priority
        self.state = "queued"  # queued | generating | preempted | done | failed | cancelled
        self.tokens = 0
        self.preemptions = 0
        self.slices = 0
        self.protected_slices = 0
        self.starved = 0  # consecutive slices preempted before their first token
        self.last_progress = time.time()
        self.created = time.time()
        self.first_token_at: float | None = None
        self.finished: float | None = None
        self.wait_s = 0.0
        self.gen_s = 0.0
        self.cancelled = False
        self.task: asyncio.Task | None = None
        self.error = ""

    def public(self) -> dict:
        now = self.finished or time.time()
        return {"id": self.id, "title": self.title, "priority": self.priority, "state": self.state, "tokens": self.tokens,
                "preemptions": self.preemptions, "slices": self.slices, "protected_slices": self.protected_slices,
                "elapsed_s": round(now - self.created, 1), "wait_s": round(self.wait_s, 1), "gen_s": round(self.gen_s, 1),
                "first_token_s": round(self.first_token_at - self.created, 1) if self.first_token_at else None, "error": self.error}


class Llm:
    def __init__(self, client, translator, *, aging_preemptions: int = 3, aging_s: float = 8.0, protected_tokens: int = 24,
                 max_total_s: float = 300.0):
        self.client = client
        self.translator = translator
        self.aging_preemptions = aging_preemptions
        self.aging_s = aging_s
        self.protected_tokens = protected_tokens
        self.max_total_s = max_total_s
        self.stats = {"calls": 0, "failures": 0, "total_ms": 0, "preempted": 0, "resumed": 0, "protected_slices": 0, "cancelled": 0}
        self.jobs: dict[int, Job] = {}

    # ---------------------------------------------------------------- jobs
    def list_jobs(self) -> list[dict]:
        now = time.time()
        for jid in [j for j, job in self.jobs.items() if job.finished and now - job.finished > 600]:
            del self.jobs[jid]
        return [j.public() for j in sorted(self.jobs.values(), key=lambda j: -j.id)][:50]

    def cancel(self, jid: int) -> bool:
        job = self.jobs.get(jid)
        if job is None or job.finished:
            return False
        job.cancelled = True
        if job.task is not None and not job.task.done():
            job.task.cancel()
        return True

    # ---------------------------------------------------------------- call
    async def json(self, system: str, user: str, schema: dict, *, num_predict: int = 600, priority: str = "interactive",
                   timeout_s: float = 120.0, title: str = "model çağrısı", **_ignored) -> dict:
        if self.client is None or self.translator is None:
            raise LlmUnavailable("local model is not configured")
        job = Job(title, priority)
        job.task = asyncio.current_task()
        self.jobs[job.id] = job
        self.stats["calls"] += 1
        t0 = time.perf_counter()
        base = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        partial = ""
        scanner = JsonScanner()
        complete = False
        eos = False
        try:
            while not complete:
                if job.cancelled:
                    raise LlmCancelled("iptal edildi")
                if time.time() - job.created > self.max_total_s:
                    raise LlmUnavailable("Model çok uzun süre canlı altyazıyla meşgul kaldı; daha sonra tekrar deneyin.")
                budget = num_predict - job.tokens
                if budget <= 0:
                    break
                # once a job needed protection, the next starved slice is protected at once
                need = self.aging_preemptions if job.protected_slices == 0 else 1
                aged = job.starved >= need or (time.time() - job.last_progress) >= self.aging_s
                protected = aged and job.preemptions > 0 and self.protected_tokens > 0
                if protected:
                    budget = min(budget, self.protected_tokens)
                ticket = Ticket(PRIORITY.get(priority, PRIORITY_PREFETCH), preemptible=not protected)
                msgs = base + ([{"role": "assistant", "content": partial}] if partial else [])
                fmt = schema if not partial else None  # a grammar cannot resume mid-object
                job.state = "queued"
                q0 = time.perf_counter()
                started = {"t": None}
                slice_tokens = {"n": job.tokens}

                async def run():
                    nonlocal partial, complete, eos
                    started["t"] = time.perf_counter()
                    job.wait_s += started["t"] - q0
                    job.state = "generating"
                    job.slices += 1
                    if partial:
                        self.stats["resumed"] += 1
                    agen = self.client.stream_chat(msgs, fmt=fmt, num_predict=budget, num_predict_cap=max(budget, 1),
                                                   timeout_s=timeout_s)
                    try:
                        async for kind, val in agen:
                            if kind != "token":
                                eos = (val or {}).get("done_reason") == "stop"
                                return
                            if job.first_token_at is None:
                                job.first_token_at = time.time()
                            job.last_progress = time.time()
                            job.starved = 0
                            partial += val
                            job.tokens += 1
                            if scanner.feed(val):
                                complete = True
                                return  # stop as soon as the top-level JSON object closes
                            if job.cancelled:
                                return
                    finally:
                        await agen.aclose()
                        job.gen_s += time.perf_counter() - started["t"]

                try:
                    await self.translator.gate.run(ticket, run)
                    if protected:
                        job.protected_slices += 1
                        self.stats["protected_slices"] += 1
                    if not complete and (eos or not protected) and not job.cancelled:
                        break  # the model finished (EOS) or used its whole budget
                except asyncio.CancelledError:
                    task = asyncio.current_task()
                    if job.cancelled:
                        if task is not None:
                            task.uncancel()
                        raise LlmCancelled("iptal edildi") from None
                    if not ticket.preempted:
                        raise  # the caller went away (e.g. HTTP client disconnected)
                    if task is not None:
                        task.uncancel()
                    if started["t"] is None:
                        job.wait_s += time.perf_counter() - q0
                    job.preemptions += 1
                    if slice_tokens["n"] == job.tokens:
                        job.starved += 1  # preempted before producing anything
                    job.state = "preempted"
                    self.stats["preempted"] += 1
                    await asyncio.sleep(0)  # the live caption takes the slot now; re-queue immediately
            out = first_json_object(partial)
            if not isinstance(out, dict):
                log.info("os llm: unusable JSON (%d chars)", len(partial))
                self.stats["failures"] += 1
                job.state, job.error = "failed", "kullanılamaz JSON"
                return {}
            job.state = "done"
            return out
        except LlmCancelled:
            job.state = "cancelled"
            self.stats["cancelled"] += 1
            raise
        except Exception as e:
            self.stats["failures"] += 1
            job.state, job.error = "failed", type(e).__name__
            raise
        finally:
            job.finished = time.time()
            job.task = None
            self.stats["total_ms"] += round((time.perf_counter() - t0) * 1000)
