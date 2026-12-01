"""V2.0 resource/priority benchmark with the REAL local qwen3:8b.

Phase A: live caption translations alone.  Phase B: the same number of live translations while
Engineering OS load runs concurrently (interactive model calls: assistant/mentor/explain; CPU
compute: math + simulations in the sandbox). Measures live latency p50/p95/max, OS work done,
preemptions, CPU load, backend + worker RSS and GPU memory. Writes benchmarks/results/os_priority_<ts>.json.
Usage: env -u PYTHONPATH .venv/bin/python benchmarks/os_priority_benchmark.py"""
import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import httpx  # noqa: E402

from backend.config import EXTENSION_ID, Settings  # noqa: E402
from backend.main import create_app  # noqa: E402

TOKEN = "bench-token-0123456789abcdefghijklmnop"
SENT = [f"In step {i}, the {w} keeps the robot on the planned path while the sensors update the state estimate."
        for i, w in enumerate(["controller", "planner", "filter", "estimator", "observer", "tracker", "regulator", "scheduler",
                               "localizer", "navigator", "supervisor", "watchdog", "monitor", "governor", "arbiter", "pilot",
                               "driver", "manager", "coordinator", "executive"], start=1)]


def rss(pid):
    try:
        for ln in Path(f"/proc/{pid}/status").read_text().splitlines():
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) // 1024
    except OSError:
        return None


def gpu_mem():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().split(",")
        return {"mem_mib": int(out[0]), "util": int(out[1]), "temp_c": int(out[2])}
    except Exception:
        return None


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


async def live_phase(c, sents):
    lat = []
    for s in sents:
        t0 = time.perf_counter()
        r = await c.post("/api/translate", json={"text": s, "priority": "live"})
        r.raise_for_status()
        lat.append(round((time.perf_counter() - t0) * 1000))
        await asyncio.sleep(1.0)  # captions arrive every ~1-3 s in a lecture
    return lat


async def os_load(c, stop: asyncio.Event, counts: dict):
    s = (await c.post("/api/os/assistant/sessions", json={"context": "hardware"})).json()
    m = (await c.post("/api/os/mentor/sessions", json={"mode": "assistant", "topic": "EKF"})).json()
    qs = ["24 V 20 Ah batarya 120 W yükte ne kadar dayanır?", "40 kg robot 15 derece eğimde teker başına ne kadar tork ister?"]
    i = 0
    while not stop.is_set():
        try:
            if i % 3 == 0:
                r = await c.post(f"/api/os/assistant/sessions/{s['id']}/ask", json={"question": qs[i % 2]})
            elif i % 3 == 1:
                r = await c.post(f"/api/os/mentor/sessions/{m['id']}/message", json={"text": "EKF'de Jacobian neden gerekir? Kısaca açıkla."})
            else:
                r = await c.post("/api/os/mathlab/explain", json={"op": "integrate", "problem": "∫ x e^x dx", "result": "(x-1)*exp(x)"})
            counts["model_calls"] += 1
            if r.status_code >= 400:
                counts["errors"] += 1
                counts["model_calls"] -= 1
                counts.setdefault("busy_503", 0)
                counts["busy_503"] += r.status_code == 503
        except httpx.HTTPError:
            counts["errors"] += 1
        i += 1


async def cpu_load(c, stop: asyncio.Event, counts: dict):
    j = 0
    while not stop.is_set():
        r = await c.post("/api/os/mathlab/compute", json={"op": "ode", "equation": "y'' + 2y' + 5y = sin(x)",
                                                          "ics": [{"k": 0, "at": "0", "value": "1"}, {"k": 1, "at": "0", "value": "0"}]})
        counts["compute"] += r.status_code == 200
        r2 = await c.post("/api/os/robotics/sim/suite", json={}) if j % 4 == 0 else None
        if r2 is not None:
            counts["sims"] += r2.status_code == 200
        j += 1


async def sampler(stop, samples, pid, app):
    while not stop.is_set():
        sb = app.state.os.sandbox.status()
        samples.append({"t": time.time(), "load1": float(Path("/proc/loadavg").read_text().split()[0]), "backend_rss_mib": rss(pid),
                        "worker_rss_mib": [rss(p) for p in sb.get("worker_pids", [])], "gpu": gpu_mem()})
        await asyncio.sleep(1.0)


async def main():
    tmp = Path(tempfile.mkdtemp(prefix="ult-bench-"))
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "lib.sqlite3",
                 glossary_path=ROOT / "data" / "glossary.json", warmup_on_start=False)
    app = create_app(s, token=TOKEN)
    out = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "model": s.model, "note": "gerçek qwen3:8b; geçici veri dizini; sentetik cümleler"}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841", timeout=300,
                                     headers={"X-ULT-Token": TOKEN, "Origin": f"chrome-extension://{EXTENSION_ID}"}) as c:
            await c.post("/api/warmup", json={})
            await c.post("/api/translate", json={"text": "Warm-up sentence for the benchmark.", "priority": "live"})
            stop0, samples0 = asyncio.Event(), []
            smp = asyncio.create_task(sampler(stop0, samples0, os.getpid(), app))
            base = await live_phase(c, SENT[:10])
            stop0.set()
            await smp
            stop, samples = asyncio.Event(), []
            counts = {"model_calls": 0, "errors": 0, "compute": 0, "sims": 0}
            pre0 = app.state.translator.gate.preemptions
            tasks = [asyncio.create_task(os_load(c, stop, counts)), asyncio.create_task(cpu_load(c, stop, counts)),
                     asyncio.create_task(sampler(stop, samples, os.getpid(), app))]
            await asyncio.sleep(3)  # let the OS load occupy the model first
            loaded = await live_phase(c, SENT[10:20])
            calls_during = counts["model_calls"]
            t_live_end = time.perf_counter()
            while counts["model_calls"] == calls_during and time.perf_counter() - t_live_end < 120:  # captions stopped
                await asyncio.sleep(0.2)
            recovery_s = round(time.perf_counter() - t_live_end, 1)
            await asyncio.sleep(20)  # 20 s of OS work without live captions
            calls_after = counts["model_calls"] - calls_during
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            out.update({
                "baseline_live_ms": {"p50": statistics.median(base), "p95": pct(base, 0.95), "max": max(base), "n": len(base), "all": base},
                "loaded_live_ms": {"p50": statistics.median(loaded), "p95": pct(loaded, 0.95), "max": max(loaded), "n": len(loaded), "all": loaded},
                "os_work_during_load": {**counts, "model_calls_while_captions_ran": calls_during,
                                        "first_os_call_done_after_captions_stopped_s": recovery_s, "model_calls_in_next_20s": calls_after},
                "gate_preemptions": app.state.translator.gate.preemptions - pre0,
                "llm_stats": app.state.os.llm.stats, "sandbox": app.state.os.sandbox.status(),
                "resources_baseline": {"load1_max": max(x["load1"] for x in samples0), "backend_rss_mib_max": max(x["backend_rss_mib"] or 0 for x in samples0),
                                       "gpu_mem_mib_max": max((x["gpu"] or {}).get("mem_mib", 0) for x in samples0)},
                "resources_loaded": {"load1_max": max(x["load1"] for x in samples), "backend_rss_mib_max": max(x["backend_rss_mib"] or 0 for x in samples),
                                     "worker_rss_mib_max": max((max(x["worker_rss_mib"] or [0]) or 0) for x in samples),
                                     "gpu_mem_mib_max": max((x["gpu"] or {}).get("mem_mib", 0) for x in samples),
                                     "gpu_temp_c_max": max((x["gpu"] or {}).get("temp_c", 0) for x in samples)},
            })
    path = ROOT / f"benchmarks/results/os_priority_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps({k: out[k] for k in ("baseline_live_ms", "loaded_live_ms", "os_work_during_load", "gate_preemptions",
                                         "resources_baseline", "resources_loaded")}, ensure_ascii=False, indent=1))
    print("→", path.relative_to(ROOT))


if __name__ == "__main__":
    asyncio.run(main())
