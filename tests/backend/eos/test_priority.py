"""Live captions must not wait for Engineering OS model calls (directive §15)."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

pytestmark = pytest.mark.anyio


async def test_live_caption_preempts_an_in_flight_os_model_call(api, fake):
    def responder(payload):
        if "<subtitle>" in payload["messages"][-1]["content"]:
            return "Kontrolcü robotu yolda tutar."  # Turkish output: no untranslated-output retry
        return json.dumps({"steps": ["Adım"], "concerns": []})
    fake.responder = responder
    fake.delay = 1.0
    t0 = time.perf_counter()
    explain = asyncio.create_task(api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "x^2", "result": "2*x"}))
    await asyncio.sleep(0.3)  # the OS call now holds the model slot
    r = await api.post("/api/translate", json={"text": "The controller keeps the robot on the path.", "priority": "live"})
    live_s = time.perf_counter() - t0 - 0.3
    assert r.status_code == 200
    ex = await explain
    total = time.perf_counter() - t0
    assert ex.status_code == 200 and ex.json()["steps"] == ["Adım"]  # retried after the live request
    assert live_s < 1.5, f"live caption waited for the OS call ({live_s:.2f}s)"  # own call ≈ 1.0 s; waiting would be ≈ 1.7 s
    assert total >= 2.0  # the OS call was restarted after the live request
    assert api.app.state.os.llm.stats.get("preempted", 0) >= 1
    assert fake.cancelled >= 1  # the in-flight OS generation was really stopped
