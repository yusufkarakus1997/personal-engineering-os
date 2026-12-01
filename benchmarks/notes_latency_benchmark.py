"""v2.0.1 (Görev 4): why does notes generation sometimes exceed the 60 s E2E limit?

Replays the E2E scenario `notes_generation_and_jump_to_time` on the REAL qwen3:8b: the same lesson
(mock lecture 1001 cues), the same notes pipeline, the same viewer state (video paused, as in the
E2E), repeatedly and under controlled conditions:
  paused     video paused, nothing else added (only the machine's own load)
  cpu+N      the same plus N synthetic CPU-bound processes (busy loops, nice 0) during the run
  playing    live captions every 2 s for --play-s seconds while the job waits (live always wins),
             then the viewer pauses -> shows the queue wait a playing video causes
Per run: total time, queue wait (time spent waiting for a free slot), per-call wall/prompt-eval/
generation ms, tokens, tokens/s, done_reason, preemptions; machine load1, CPU %, VRAM.
Writes benchmarks/results/notes_latency_<ts>.json.
Usage: env -u PYTHONPATH .venv/bin/python benchmarks/notes_latency_benchmark.py [--reps 5] [--cpu-reps 4] [--cpu-n 8] [--play-reps 2]"""
import argparse
import asyncio
import json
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
from benchmarks.resources import ResourceSampler, pct  # noqa: E402

TOKEN = "notes-latency-token-0123456789abcdef"
E2E_LIMIT_S = 60.0


def lecture_1001() -> tuple[str, list[dict]]:
    """The E2E mock lecture 1001 cues (tests/e2e/mock_site/cues.js), parsed, not copied."""
    js = (ROOT / "tests/e2e/mock_site/cues.js").read_text()
    block = js[js.index("1001: {"):js.index("2002: {")]
    title = re.search(r"title: '([^']*)'", block).group(1)
    cues = [{"start": float(a), "end": float(b), "en": t.replace("\\'", "'")}
            for a, b, t in re.findall(r"\[([\d.]+), ([\d.]+), '((?:[^'\\]|\\.)*)'\]", block)]
    return title, cues


class CallLog:
    """Proxy for the notes generator's Ollama client: records every model call."""

    def __init__(self, inner):
        self.inner = inner
        self.calls: list[dict] = []

    def __getattr__(self, k):
        return getattr(self.inner, k)

    async def chat(self, messages, **kw):
        t0 = time.perf_counter()
        r = await self.inner.chat(messages, **kw)
        self.calls.append({"wall_ms": round((time.perf_counter() - t0) * 1000), "prompt_tokens": r.prompt_tokens,
                           "prompt_eval_ms": round(r.prompt_eval_ms), "gen_tokens": r.gen_tokens, "gen_ms": round(r.gen_ms),
                           "tok_s": r.gen_tok_per_s, "load_ms": round(r.load_ms), "done_reason": r.raw.get("done_reason"),
                           "num_predict": kw.get("num_predict")})
        return r


def burners(n: int) -> list[subprocess.Popen]:
    return [subprocess.Popen([sys.executable, "-c", "while True: pass"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(n)]


def load1() -> float:
    return float(Path("/proc/loadavg").read_text().split()[0])


async def one_run(c, app, lesson_id: int, cond: str, play_s: float, log: CallLog) -> dict:
    notes = app.state.notes
    wait = {"s": 0.0}
    orig_wait = notes._wait_for_slot

    async def timed_wait(*a, **kw):
        t = time.perf_counter()
        try:
            return await orig_wait(*a, **kw)
        finally:
            wait["s"] += time.perf_counter() - t

    notes._wait_for_slot = timed_wait
    log.calls.clear()
    pre0 = notes.preempted
    l0 = load1()
    caps: list[int] = []
    if cond == "playing":
        notes.viewer_activity("playing")
    else:
        notes.viewer_activity("paused")  # E2E: seek() leaves the mock video paused
        await asyncio.sleep(2.1)
    t0 = time.perf_counter()
    r = await c.post(f"/api/library/lessons/{lesson_id}/notes", json={"regenerate": True})
    nid = r.json()["notes_id"]
    if cond == "playing":
        i = 0
        while time.perf_counter() - t0 < play_s:
            ts = time.perf_counter()
            rr = await c.post("/api/translate", json={"text": f"Caption number {i} while the lecture video is playing.", "priority": "live"})
            caps.append(round((time.perf_counter() - ts) * 1000) if rr.status_code == 200 else -rr.status_code)
            i += 1
            await asyncio.sleep(max(0.0, 2.0 - (time.perf_counter() - ts)))
        notes.viewer_activity("paused")
    status, first_call_at = None, None
    while time.perf_counter() - t0 < 600:
        n = (await c.get(f"/api/library/notes/{nid}")).json()
        status = n["status"]
        if first_call_at is None and log.calls:
            first_call_at = time.perf_counter() - t0
        if status in ("done", "failed", "cancelled"):
            break
        await asyncio.sleep(0.25)
    total = time.perf_counter() - t0
    notes._wait_for_slot = orig_wait
    calls = list(log.calls)
    model_ms = sum(x["wall_ms"] for x in calls)
    return {"cond": cond, "status": status, "total_s": round(total, 1), "over_e2e_limit": total > E2E_LIMIT_S,
            "queue_wait_s": round(wait["s"], 1), "model_s": round(model_ms / 1000, 1),
            "other_s": round(total - wait["s"] - model_ms / 1000, 1), "calls": len(calls),
            "gen_tokens": sum(x["gen_tokens"] for x in calls), "prompt_tokens": sum(x["prompt_tokens"] for x in calls),
            "gen_s": round(sum(x["gen_ms"] for x in calls) / 1000, 1), "prompt_eval_s": round(sum(x["prompt_eval_ms"] for x in calls) / 1000, 1),
            "tok_s": round(sum(x["gen_tokens"] for x in calls) / max(1e-6, sum(x["gen_ms"] for x in calls) / 1000), 1),
            "truncated_calls": sum(1 for x in calls if x["done_reason"] == "length"), "preemptions": notes.preempted - pre0,
            "load1_start": l0, "load1_end": load1(), "live_caption_ms": caps, "per_call": calls}


def stats(xs: list[float]) -> dict:
    return {"n": len(xs), "p50": pct(xs, 0.5), "p95": pct(xs, 0.95), "p99": pct(xs, 0.99), "max": max(xs) if xs else None,
            "mean": round(statistics.fmean(xs), 1) if xs else None}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--cpu-reps", type=int, default=4)
    ap.add_argument("--cpu-n", type=int, default=8)
    ap.add_argument("--play-reps", type=int, default=2)
    ap.add_argument("--play-s", type=float, default=30.0)
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="ult-notes-lat-"))
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "lib.sqlite3",
                 glossary_path=ROOT / "data" / "glossary.json", warmup_on_start=False)
    app = create_app(s, token=TOKEN)
    title, cues = lecture_1001()
    out = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "model": s.model, "lesson": {"title": title, "cues": len(cues)},
           "e2e_limit_s": E2E_LIMIT_S, "settings": {"notes_idle_s": s.notes_idle_s, "notes_poll_s": s.notes_poll_s, "num_ctx": s.num_ctx},
           "note": "gerçek qwen3:8b; E2E dersinin aynısı; geçici veri dizini; makinenin kendi yükü (load1) kaydedildi", "runs": []}
    with ResourceSampler(1.0) as rs:
        async with app.router.lifespan_context(app):
            log = CallLog(app.state.notes.client)
            app.state.notes.client = log
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841", timeout=600,
                                         headers={"X-ULT-Token": TOKEN, "Origin": f"chrome-extension://{EXTENSION_ID}"}) as c:
                await c.post("/api/warmup", json={})
                lib = app.state.library
                lid = lib.upsert_lesson(platform="udemy", course_slug="mock-course", course_title="Mock course", lesson_external_id="1001",
                                        lesson_title=title, url_path="/course/mock-course/learn/lecture/1001", duration_s=60.0)
                lib.add_segments(lid, cues)
                plan = [("paused", 0)] * a.reps + [(f"cpu+{a.cpu_n}", a.cpu_n)] * a.cpu_reps + [("playing", 0)] * a.play_reps
                for i, (cond, n) in enumerate(plan):
                    procs = burners(n) if n else []
                    try:
                        if procs:
                            await asyncio.sleep(3)
                        run = await one_run(c, app, lid, cond, a.play_s, log)
                    finally:
                        for p in procs:
                            p.kill()
                        for p in procs:
                            p.wait()
                    run["rep"] = i
                    out["runs"].append(run)
                    print(f"[{i + 1}/{len(plan)}] {cond}: {run['status']} {run['total_s']} s (wait {run['queue_wait_s']}, model {run['model_s']}, "
                          f"{run['calls']} calls, {run['gen_tokens']} tok @ {run['tok_s']} tok/s, load {run['load1_start']}->{run['load1_end']})", flush=True)
                    await asyncio.sleep(3)
    out["resources"] = rs.summary()
    by: dict = {}
    for r in out["runs"]:
        by.setdefault(r["cond"], []).append(r)
    out["summary"] = {cond: {"total_s": stats([r["total_s"] for r in rs_]), "queue_wait_s": stats([r["queue_wait_s"] for r in rs_]),
                             "model_s": stats([r["model_s"] for r in rs_]), "tok_s": stats([r["tok_s"] for r in rs_]),
                             "gen_tokens": stats([r["gen_tokens"] for r in rs_]), "calls": stats([r["calls"] for r in rs_]),
                             "timeout_rate": round(sum(r["over_e2e_limit"] for r in rs_) / len(rs_), 2),
                             "failed": sum(r["status"] != "done" for r in rs_), "preemptions": sum(r["preemptions"] for r in rs_),
                             "load1": stats([r["load1_start"] for r in rs_])} for cond, rs_ in by.items()}
    path = ROOT / f"benchmarks/results/notes_latency_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out["summary"], ensure_ascii=False, indent=1))
    print("→", path)


if __name__ == "__main__":
    asyncio.run(main())
