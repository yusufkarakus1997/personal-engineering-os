"""Live captions vs Engineering OS model calls (v2.0.1 resumable scheduling).

* a live caption preempts an in-flight OS call (the stream is closed) and does not wait for it;
* the OS call RESUMES from its partial output (assistant prefill, no grammar) instead of restarting;
* with captions arriving continuously the OS call still finishes (no starvation: aging gives it
  short protected slices) and every caption's extra wait stays bounded;
* a user can see the job's progress and cancel it."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

pytestmark = pytest.mark.anyio
EXPLAIN = json.dumps({"steps": ["Önce çarpım kuralını yazın.", "Sonra her terimin türevini alın.", "En sonda toplayın."], "concerns": []})


def responder(payload):
    if "<subtitle>" in payload["messages"][-1]["content"]:
        return "Kontrolcü robotu yolda tutar."  # Turkish: no untranslated-output retry
    return EXPLAIN


async def _translate(api, i):
    t0 = time.perf_counter()
    r = await api.post("/api/translate", json={"text": f"The controller keeps robot {i} on the path.", "priority": "live"})
    assert r.status_code == 200
    return time.perf_counter() - t0


async def test_live_caption_preempts_and_the_os_call_resumes_without_restarting(api, fake):
    fake.responder = responder
    fake.delay = 1.0
    explain = asyncio.create_task(api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "x^2 sin x", "result": "..."}))
    await asyncio.sleep(0.35)  # the OS call is streaming now
    live_s = await _translate(api, 1)
    ex = await explain
    assert ex.status_code == 200 and ex.json()["steps"] == json.loads(EXPLAIN)["steps"]
    assert live_s < 1.5, f"live caption waited for the OS call ({live_s:.2f}s)"  # own call ≈ 1.0 s
    resumed = [c for c in fake.calls if c["messages"][-1].get("role") == "assistant"]
    assert resumed, "the OS call was not resumed with its partial output"
    assert "format" not in resumed[0] and resumed[0]["messages"][-1]["content"].startswith('{"steps"')  # prefill, no grammar
    st = api.app.state.os.llm.stats
    assert st["preempted"] >= 1 and st["resumed"] >= 1 and fake.cancelled >= 1


async def test_no_starvation_while_captions_keep_coming(api, fake):
    llm = api.app.state.os.llm
    llm.aging_preemptions, llm.aging_s, llm.protected_tokens = 1, 0.0, 4
    fake.responder = responder
    fake.delay = 0.6
    explain = asyncio.create_task(api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "x^3", "result": "3x^2"}))
    await asyncio.sleep(0.2)
    lat = []
    t_end = time.perf_counter() + 12
    while not explain.done() and time.perf_counter() < t_end:  # a caption every ~0.65 s: the model is never idle for long
        lat.append(await _translate(api, len(lat)))
        await asyncio.sleep(0.05)
    assert explain.done(), "the OS call starved while captions were flowing"
    ex = await explain
    assert ex.status_code == 200 and ex.json()["steps"][0].startswith("Önce")
    # a protected slice is at most 4 pieces of a 0.6 s stream (~0.04 s each): bounded extra wait per caption
    assert max(lat) < 0.6 + 0.6, f"caption latency not bounded: {max(lat):.2f}s"
    assert llm.stats["protected_slices"] >= 1


async def test_progress_and_user_cancel(api, fake):
    fake.responder = responder
    fake.delay = 5.0
    explain = asyncio.create_task(api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "x", "result": "1"}))
    job = None
    t_end = time.perf_counter() + 5.0  # a fixed 0.4 s sleep raced under full-suite CPU load (seen once in 3 runs)
    while time.perf_counter() < t_end and not (job and job["tokens"] >= 1):
        await asyncio.sleep(0.1)
        jobs = (await api.get("/api/os/llm/jobs")).json()["jobs"]
        job = next((j for j in jobs if j["title"] == "Matematik açıklaması" and j["state"] in ("generating", "queued")), None)
    assert job and job["tokens"] >= 1, job  # progress is visible while the job runs
    r = (await api.post(f"/api/os/llm/jobs/{job['id']}/cancel", json={})).json()
    assert r["cancelled"]
    ex = await explain
    assert ex.status_code == 409 and ex.json()["error"]["code"] == "cancelled"
    after = next(j for j in (await api.get("/api/os/llm/jobs")).json()["jobs"] if j["id"] == job["id"])
    assert after["state"] == "cancelled"
    assert (await api.post(f"/api/os/llm/jobs/{job['id']}/cancel", json={})).json()["cancelled"] is False


async def test_a_slice_that_made_progress_is_not_protected(api, fake):
    """v2.0.1 aging on progress: a preempted slice that produced tokens lost nothing, so the
    next slice stays preemptible and live captions never wait behind a protected slice."""
    llm = api.app.state.os.llm
    llm.aging_preemptions, llm.aging_s, llm.protected_tokens = 1, 60.0, 4
    fake.responder = responder
    fake.delay = 1.0
    explain = asyncio.create_task(api.post("/api/os/mathlab/explain", json={"op": "diff", "problem": "x^2", "result": "2x"}))
    await asyncio.sleep(0.35)  # tokens are streaming
    await _translate(api, 1)
    ex = await explain
    assert ex.status_code == 200 and ex.json()["steps"][0].startswith("Önce")
    assert llm.stats["preempted"] >= 1 and llm.stats["resumed"] >= 1
    assert llm.stats["protected_slices"] == 0, llm.stats
