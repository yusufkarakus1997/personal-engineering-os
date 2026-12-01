"""v2.0.1 AI-task starvation benchmark with the REAL local qwen3:8b.

Question: while live captions keep arriving, do assistant/mentor/explain calls still finish, how
long do they take, and what does that cost the live captions?

Phases:
  A  live captions alone (baseline latency);
  B  for each caption interval (default 2.0 s = typical lecture, 1.0 s = dense): live captions
     run for --live-s seconds while assistant-type requests are issued one after another.
Measured: live p50/p95/p99/max, wrong-caption check (each caption carries a unique step number that
must come back in its own translation and no other), per-request end-to-end time and the job
registry's wait/gen/preemptions/protected slices (if the code has one), CPU load, GPU memory.
Works against older code too (no job registry -> end-to-end times only), so the same script can
compare V2.0.0-RC1 and v2.0.1.
Usage: env -u PYTHONPATH .venv/bin/python benchmarks/llm_starvation_benchmark.py [--intervals 2.0,1.0] [--live-s 75] [--tag x]"""
import argparse
import asyncio
import json
import os
import re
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
T0 = time.perf_counter()
TRACE: list = []  # gate + model-call timeline (diagnostics)


def instrument(app):
    """Record every gate slot (priority, wait, hold, preempted) and every model call (load/prefill/gen)."""
    gate = app.state.translator.gate
    orig_run = gate.run

    async def run(ticket, fn):
        q = time.perf_counter()
        st = {}

        async def wrapped():
            st["s"] = time.perf_counter()
            return await fn()
        try:
            return await orig_run(ticket, wrapped)
        finally:
            e = time.perf_counter()
            TRACE.append({"ev": "slot", "prio": ticket.priority, "preemptible": ticket.preemptible, "t_q": round(q - T0, 2),
                          "wait_ms": round(((st.get("s") or e) - q) * 1000), "hold_ms": round((e - st["s"]) * 1000) if "s" in st else None,
                          "preempted": bool(getattr(ticket, "preempted", False))})
    gate.run = run
    client = app.state.translator.client
    orig_chat, orig_stream = client.chat, getattr(client, "stream_chat", None)  # no streaming before v2.0.1

    async def chat(messages, **kw):
        t = time.perf_counter()
        r = await orig_chat(messages, **kw)
        TRACE.append({"ev": "chat", "t": round(t - T0, 2), "wall_ms": round((time.perf_counter() - t) * 1000), "load_ms": round(r.load_ms),
                      "prompt_tokens": r.prompt_tokens, "prompt_eval_ms": round(r.prompt_eval_ms), "gen_tokens": r.gen_tokens,
                      "gen_ms": round(r.gen_ms), "attempts": r.attempts})
        return r

    async def stream_chat(messages, **kw):
        t = time.perf_counter()
        first = None
        n = 0
        done = {}
        try:
            async for kind, val in orig_stream(messages, **kw):
                if kind == "token":
                    n += 1
                    first = first or time.perf_counter()
                else:
                    done = val or {}
                yield kind, val
        finally:
            TRACE.append({"ev": "stream", "t": round(t - T0, 2), "wall_ms": round((time.perf_counter() - t) * 1000),
                          "first_token_ms": round((first - t) * 1000) if first else None, "tokens": n, "grammar": kw.get("fmt") is not None,
                          "prefill": len(messages) > 2, **{k: (round(v) if isinstance(v, float) else v) for k, v in done.items()}})
    client.chat = chat
    if orig_stream is not None:
        client.stream_chat = stream_chat
NOUNS = ["controller", "planner", "filter", "estimator", "observer", "tracker", "regulator", "scheduler", "localizer",
         "navigator", "supervisor", "watchdog", "monitor", "governor", "arbiter", "pilot", "driver", "manager"]
VERBS = ["keeps the robot on the planned path", "checks the wheel odometry", "limits the motor current",
         "updates the covariance matrix", "rejects the outlier measurements", "smooths the velocity command"]


def sentence(n: int) -> str:
    return f"In step {n}, the {NOUNS[n % len(NOUNS)]} {VERBS[n % len(VERBS)]} while the sensors update the state."


def gpu():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().split(",")
        return {"mem_mib": int(out[0]), "util": int(out[1]), "temp_c": int(out[2])}
    except Exception:
        return None


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else None


def summary(xs):
    return {"n": len(xs), "p50": pct(xs, 0.5), "p95": pct(xs, 0.95), "p99": pct(xs, 0.99), "max": max(xs) if xs else None,
            "mean": round(statistics.mean(xs)) if xs else None}


def caption_ok(n: int, tr: str) -> bool:
    nums = set(re.findall(r"\d+", tr or ""))
    return str(n) in nums and nums <= {str(n)}


async def live(c, start: int, count: int | None, interval: float, until: float | None, rec: list):
    n = start
    while (count is None or n < start + count) and (until is None or time.perf_counter() < until):
        t0 = time.perf_counter()
        r = await c.post("/api/translate", json={"text": sentence(n), "priority": "live"})
        ms = round((time.perf_counter() - t0) * 1000)
        tr = r.json().get("translation", "") if r.status_code == 200 else ""
        rec.append({"n": n, "t": round(t0 - T0, 2), "ms": ms, "status": r.status_code, "ok": r.status_code == 200 and caption_ok(n, tr),
                    "tr": tr[:160]})
        n += 1
        await asyncio.sleep(max(0.0, interval - (time.perf_counter() - t0)))
    return n


def job_list(app):
    llm = app.state.os.llm
    return llm.list_jobs() if hasattr(llm, "list_jobs") else []


async def os_requests(c, app, stop_at: float, rec: list, sessions: dict, max_n: int | None = None):
    kinds = ["assistant", "mentor", "explain"]
    i = 0
    while time.perf_counter() < stop_at and (max_n is None or i < max_n):
        kind = kinds[i % 3]
        before = {j["id"] for j in job_list(app)}
        t0 = time.perf_counter()
        if kind == "assistant":
            r = await c.post(f"/api/os/assistant/sessions/{sessions['a']}/ask",
                             json={"question": "24 V 20 Ah batarya 120 W yükte yaklaşık ne kadar dayanır? Kısaca."})
        elif kind == "mentor":
            r = await c.post(f"/api/os/mentor/sessions/{sessions['m']}/message", json={"text": "EKF'de Jacobian neden gerekir? Kısaca açıkla."})
        else:
            r = await c.post("/api/os/mathlab/explain", json={"op": "integrate", "problem": "∫ x e^x dx", "result": "(x-1)*exp(x)"})
        e2e = round(time.perf_counter() - t0, 1)
        jobs = [j for j in job_list(app) if j["id"] not in before]
        rec.append({"kind": kind, "t": round(t0 - T0, 2), "status": r.status_code, "e2e_s": e2e, "done_while_captions_ran": time.perf_counter() < stop_at,
                    "jobs": [{k: j.get(k) for k in ("state", "tokens", "preemptions", "slices", "protected_slices", "wait_s", "gen_s",
                                                    "first_token_s", "elapsed_s")} for j in jobs]})
        i += 1


async def sampler(stop: asyncio.Event, samples: list):
    while not stop.is_set():
        samples.append({"load1": float(Path("/proc/loadavg").read_text().split()[0]), "gpu": gpu()})
        await asyncio.sleep(2.0)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--intervals", default="2.0,1.0")
    ap.add_argument("--live-s", type=float, default=75.0)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="ult-starve-"))
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "lib.sqlite3",
                 glossary_path=ROOT / "data" / "glossary.json", warmup_on_start=False)
    app = create_app(s, token=TOKEN)
    out = {"trace_note": "TRACE: gate slotları ve model çağrıları (tanı amaçlı)","started": time.strftime("%Y-%m-%d %H:%M:%S"), "code": a.tag or str(ROOT), "model": s.model,
           "note": "gerçek qwen3:8b; geçici veri dizini; sentetik altyazı cümleleri; makinede başka yük olabilir (load1 kaydedildi)",
           "policy": {k: getattr(s, k, None) for k in ("llm_aging_preemptions", "llm_aging_s", "llm_protected_tokens", "llm_max_total_s")}}
    async with app.router.lifespan_context(app):
        instrument(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841", timeout=600,
                                     headers={"X-ULT-Token": TOKEN, "Origin": f"chrome-extension://{EXTENSION_ID}"}) as c:
            await c.post("/api/warmup", json={})
            await c.post("/api/translate", json={"text": "Warm-up sentence for the benchmark.", "priority": "live"})
            sessions = {"a": (await c.post("/api/os/assistant/sessions", json={"context": "hardware"})).json()["id"],
                        "m": (await c.post("/api/os/mentor/sessions", json={"mode": "assistant", "topic": "EKF"})).json()["id"]}
            stop, samples = asyncio.Event(), []
            smp = asyncio.create_task(sampler(stop, samples))
            base: list = []
            nxt = await live(c, 1, 12, 1.5, None, base)
            # assistant alone (no captions) as the reference response time
            alone: list = []
            await os_requests(c, app, time.perf_counter() + 3600, alone, sessions, max_n=3)
            scen = []
            for iv in [float(x) for x in a.intervals.split(",")]:
                cap: list = []
                reqs: list = []
                pre0 = app.state.translator.gate.preemptions
                t_end = time.perf_counter() + a.live_s
                lt = asyncio.create_task(live(c, nxt, None, iv, t_end, cap))
                await asyncio.sleep(1.0)
                await os_requests(c, app, t_end, reqs, sessions)
                nxt = await lt
                nxt += 1
                lat = [x["ms"] for x in cap if x["status"] == 200]
                scen.append({"caption_interval_s": iv, "live_ms": summary(lat), "captions": len(cap), "caption_records": cap,
                             "wrong_or_failed_captions": [x for x in cap if not x["ok"]],
                             "os_requests": reqs, "os_done": sum(1 for r in reqs if r["status"] == 200),
                             "os_done_while_captions_ran": sum(1 for r in reqs if r["status"] == 200 and r["done_while_captions_ran"]),
                             "os_failed": [r["status"] for r in reqs if r["status"] != 200],
                             "os_e2e_s": summary([r["e2e_s"] for r in reqs if r["status"] == 200]),
                             "gate_preemptions": app.state.translator.gate.preemptions - pre0})
                await asyncio.sleep(3)
            stop.set()
            await smp
            out.update({"baseline_live_ms": summary([x["ms"] for x in base]),
                        "baseline_wrong": [x for x in base if not x["ok"]],
                        "os_alone": alone, "scenarios": scen,
                        "llm_stats": dict(getattr(app.state.os.llm, "stats", {})),
                        "load1": summary([x["load1"] for x in samples]),
                        "gpu_mem_mib_max": max((x["gpu"] or {}).get("mem_mib", 0) for x in samples),
                        "gpu_temp_c_max": max((x["gpu"] or {}).get("temp_c", 0) for x in samples), "trace": TRACE})
    path = ROOT / f"benchmarks/results/llm_starvation_{a.tag + '_' if a.tag else ''}{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    for sc in scen:
        slow = [x for x in sc["caption_records"] if x["ms"] > 3000]
        for x in slow:  # show what held the model around each slow caption
            print("SLOW caption", x["n"], "t", x["t"], x["ms"], "ms")
            for ev in TRACE:
                te = ev.get("t", ev.get("t_q"))
                if te is not None and x["t"] - 20 <= te <= x["t"] + x["ms"] / 1000 + 1:
                    print("   ", ev)
    brief = {"baseline_live_ms": out["baseline_live_ms"], "os_alone_e2e_s": [r["e2e_s"] for r in alone], "load1": out["load1"],
             "scenarios": [{k: v for k, v in sc.items() if k not in ("os_requests", "caption_records")} | {"os_e2e_all": [r["e2e_s"] for r in sc["os_requests"]]}
                           for sc in scen], "llm_stats": out["llm_stats"]}
    print(json.dumps(brief, ensure_ascii=False, indent=1))
    print("→", path)


if __name__ == "__main__":
    asyncio.run(main())
