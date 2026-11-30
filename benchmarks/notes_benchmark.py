#!/usr/bin/env python3
"""v0.4.0/v0.4.1: lecture-notes generation (with accuracy labels) on the real local qwen3:8b.

1. Idle: generate notes for the 40-line robotics corpus (3 s per line).
2. Worst case: force generation while live captions keep arriving every 2 s,
   and measure live latency with vs. without the background job.
Writes benchmarks/results/notes_<ts>.{json,md}. All numbers measured.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.main import create_app  # noqa: E402
from benchmarks.resources import ResourceSampler, pct  # noqa: E402

TOKEN = "notes-benchmark-token-0123456789abcdef"
RESULTS = ROOT / "benchmarks" / "results"


async def wait_done(api, nid, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        n = (await api.get(f"/api/library/notes/{nid}")).json()
        if n["status"] in ("done", "failed"):
            return n
        await asyncio.sleep(0.5)
    raise TimeoutError


async def live_loop(api, lines, stop: asyncio.Event, out: list, tag: str):
    i = 0
    while not stop.is_set():
        text = f"{lines[i % len(lines)]} ({tag} {i})"  # unique -> always a cache miss
        t0 = time.perf_counter()
        await api.post("/api/translate", json={"text": text, "priority": "live"})
        out.append((time.perf_counter() - t0) * 1000)
        i += 1
        try:
            await asyncio.wait_for(stop.wait(), 2.0)
        except asyncio.TimeoutError:
            pass


async def run() -> dict:
    lines = json.loads((ROOT / "benchmarks" / "corpus_robotics.json").read_text())["lines"]
    segs = [{"start": 3.0 * i, "end": 3.0 * i + 3, "en": t} for i, t in enumerate(lines)]
    tmp = Path(tempfile.mkdtemp(prefix="ult-notes-"))
    s = Settings(db_path=tmp / "c.sqlite3", token_path=tmp / "t", library_path=tmp / "l.sqlite3",
                 warmup_on_start=False, notes_idle_s=0)
    app = create_app(s, token=TOKEN)
    report = {"timestamp": datetime.now().isoformat(timespec="seconds"), "segments": len(segs),
              "load_avg": float(Path("/proc/loadavg").read_text().split()[0])}
    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841",
                                headers={"X-ULT-Token": TOKEN}, timeout=600)
        await api.post("/api/warmup", json={})
        lid = (await api.post("/api/library/session", json={
            "platform": "udemy", "course_slug": "bench-course", "lesson_id": "1", "lesson_title": "ROS 2 first node",
            "url_path": "/course/bench-course/learn/lecture/1", "duration_s": 120, "segments": segs})).json()["lesson"]

        # 1) idle generation
        with ResourceSampler(0.5, {"ollama_runner": "llama-server"}) as res:
            t0 = time.perf_counter()
            nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
            n = await wait_done(api, nid)
            idle_s = time.perf_counter() - t0
        report["idle"] = {"status": n["status"], "seconds": round(idle_s, 1), "stats": n["stats"],
                          "resources": {k: v for k, v in res.summary().items() if k in ("gpu_util", "gpu_vram_used", "gpu_temp", "cpu_pct")},
                          "counts": {k: len(v) for k, v in (n["content"] or {}).items() if isinstance(v, list)},
                          "content": n["content"]}
        print("idle notes:", report["idle"]["seconds"], "s", report["idle"]["counts"], flush=True)

        # 2) live latency baseline (no background job)
        base: list[float] = []
        stop = asyncio.Event()
        task = asyncio.create_task(live_loop(api, lines, stop, base, "base"))
        await asyncio.sleep(20)
        stop.set()
        await task

        # 3) worst case: notes forced while live captions keep coming for a fixed
        #    40 s window (notes are preempted by every live caption), then the
        #    user stops watching and the notes job completes.
        during: list[float] = []
        stop = asyncio.Event()
        t0 = time.perf_counter()
        # regenerate: v0.4.1 would otherwise return the notes already done for this transcript
        nid2 = (await api.post(f"/api/library/lessons/{lid}/notes", json={"force": True, "regenerate": True})).json()["notes_id"]
        assert nid2 != nid, "forced run must be a new job"
        await asyncio.sleep(1.5)  # a notes call is on the GPU now
        task = asyncio.create_task(live_loop(api, lines, stop, during, "during"))
        await asyncio.sleep(40)
        stop.set()
        await task
        n2 = await wait_done(api, nid2)
        forced_s = time.perf_counter() - t0
        report["preemptions"] = app.state.translator.gate.preemptions
        report["live_latency_ms"] = {
            "baseline": {"n": len(base), "p50": pct(base, 0.5), "p95": pct(base, 0.95), "max": round(max(base), 1)},
            "during_forced_notes": {"n": len(during), "p50": pct(during, 0.5), "p95": pct(during, 0.95),
                                    "max": round(max(during), 1)},
            "forced_notes_seconds": round(forced_s, 1), "forced_status": n2["status"],
            "forced_stats": n2["stats"],
        }
        md = (await api.get(f"/api/library/lessons/{lid}/export.md")).text
        report["markdown_head"] = md[:2500]
        await api.aclose()
    return report


def main():
    r = asyncio.run(run())
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (RESULTS / f"notes_{stamp}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2))
    i, l = r["idle"], r["live_latency_ms"]
    md = [f"# Lecture notes benchmark — {r['timestamp']}\n",
          f"- transcript {r['segments']} lines · load average {r['load_avg']}",
          f"- idle generation: **{i['seconds']} s**, {i['stats']['chunks']} chunk(s), {i['stats']['model_calls']} call(s), "
          f"dropped unsupported {i['stats']['dropped_unsupported']}",
          f"- accuracy labels: {i['stats'].get('labels')} · entailment verdicts {i['stats'].get('entailment')} · "
          f"evidence found by {i['stats'].get('evidence')}",
          f"- items kept: {i['counts']}",
          f"- live latency baseline p50 {l['baseline']['p50']} / p95 {l['baseline']['p95']} / max {l['baseline']['max']} ms",
          f"- live latency during FORCED notes p50 {l['during_forced_notes']['p50']} / p95 {l['during_forced_notes']['p95']} / "
          f"max {l['during_forced_notes']['max']} ms over a 40 s window; {r.get('preemptions')} notes call(s) preempted; "
          f"notes finished {l['forced_notes_seconds']} s after start ({l['forced_status']})",
          "\n## Generated Markdown (head)\n", "```markdown", r["markdown_head"], "```"]
    (RESULTS / f"notes_{stamp}.md").write_text("\n".join(md) + "\n")
    print("\n".join(md[:8]))


if __name__ == "__main__":
    main()
