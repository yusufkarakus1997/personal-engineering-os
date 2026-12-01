"""Shared qwen3 access for Engineering OS modules.

* Goes through the V1 PriorityGate: live subtitles (0) always first, then
  interactive OS calls (10), then background work (20, preemptible).
* JSON-schema constrained output; truncated JSON is repaired or dropped.
* Results are always labelled ``provenance="model"`` by the callers: the model
  never decides numbers, grades, regulations or verification status.
* User/document text is wrapped as DATA with '<' neutralised (prompt injection).
"""
from __future__ import annotations

import asyncio
import logging
import time

from ..scheduler import PRIORITY_BACKGROUND, PRIORITY_PREFETCH, Ticket
from ..notes import repair_truncated_json

log = logging.getLogger("ult.os.llm")
PRIORITY = {"interactive": PRIORITY_PREFETCH, "background": PRIORITY_BACKGROUND}
MODEL_DISCLAIMER = "Model çıktısı (qwen3:8b, yerel). Hatalı olabilir; doğrulanmış bilgi değildir."


def as_data(tag: str, text: str, limit: int = 6000) -> str:
    """Wrap untrusted text so the model treats it as data."""
    clean = str(text or "")[:limit].replace("<", "‹").replace(">", "›")
    return f"<{tag}>{clean}</{tag}>"


class LlmUnavailable(RuntimeError):
    code = "model_unavailable"


class Llm:
    def __init__(self, client, translator):
        self.client = client
        self.translator = translator
        self.stats = {"calls": 0, "failures": 0, "total_ms": 0}

    async def json(self, system: str, user: str, schema: dict, *, num_predict: int = 600,
                   priority: str = "interactive", timeout_s: float = 120.0, max_preemptions: int = 30,
                   max_wait_s: float = 90.0) -> dict:
        """Every OS call is PREEMPTIBLE: a live-caption request that arrives while it holds the
        GPU slot cancels it; the call then waits for live idle and retries (V1 notes pattern)."""
        if self.client is None or self.translator is None:
            raise LlmUnavailable("local model is not configured")
        t0 = time.perf_counter()
        self.stats["calls"] += 1
        preempted = 0
        idle_needed = 1.5 if priority == "interactive" else 10.0
        give_up_at = time.monotonic() + max_wait_s
        try:
            while True:
                ticket = Ticket(PRIORITY.get(priority, PRIORITY_PREFETCH), preemptible=True)
                try:
                    r = await self.translator.gate.run(ticket, lambda: self.client.chat(
                        [{"role": "system", "content": system}, {"role": "user", "content": user}],
                        fmt=schema, num_predict=num_predict, num_predict_cap=max(num_predict, 200),
                        deadline_s=timeout_s + 30, timeout_s=timeout_s))
                    break
                except asyncio.CancelledError:
                    if not ticket.preempted:
                        raise  # the caller went away (e.g. HTTP client disconnected)
                    task = asyncio.current_task()
                    if task is not None:
                        task.uncancel()
                    preempted += 1
                    self.stats["preempted"] = self.stats.get("preempted", 0) + 1
                    while time.time() - (self.translator.last_live_at or 0) < idle_needed:  # let live captions finish
                        if time.monotonic() > give_up_at:
                            break
                        await asyncio.sleep(0.25)
                    if preempted > max_preemptions or time.monotonic() > give_up_at:
                        raise LlmUnavailable("Model şu an canlı altyazıya ayrılmış (öncelik altyazıda). Video duraklatıldığında "
                                             "tekrar deneyin.") from None
        except LlmUnavailable:
            self.stats["failures"] += 1
            raise
        except Exception:
            self.stats["failures"] += 1
            raise
        finally:
            self.stats["total_ms"] += round((time.perf_counter() - t0) * 1000)
        out = repair_truncated_json(r.content)
        if not isinstance(out, dict):
            log.info("os llm: unusable JSON (%d chars)", len(r.content or ""))
            self.stats["failures"] += 1
            return {}
        return out
