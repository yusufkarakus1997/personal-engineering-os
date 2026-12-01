"""Shared qwen3 access for Engineering OS modules.

* Goes through the V1 PriorityGate: live subtitles (0) always first, then
  interactive OS calls (10), then background work (20, preemptible).
* JSON-schema constrained output; truncated JSON is repaired or dropped.
* Results are always labelled ``provenance="model"`` by the callers: the model
  never decides numbers, grades, regulations or verification status.
* User/document text is wrapped as DATA with '<' neutralised (prompt injection).
"""
from __future__ import annotations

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
                   priority: str = "interactive", timeout_s: float = 120.0) -> dict:
        if self.client is None or self.translator is None:
            raise LlmUnavailable("local model is not configured")
        ticket = Ticket(PRIORITY.get(priority, PRIORITY_PREFETCH))
        t0 = time.perf_counter()
        self.stats["calls"] += 1
        try:
            r = await self.translator.gate.run(ticket, lambda: self.client.chat(
                [{"role": "system", "content": system}, {"role": "user", "content": user}],
                fmt=schema, num_predict=num_predict, num_predict_cap=max(num_predict, 200),
                deadline_s=timeout_s + 30, timeout_s=timeout_s))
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
