#!/usr/bin/env python3
"""Real performance benchmark of the translation backend on the local GPU.

Runs the actual FastAPI app in-process (temp cache DB) against the real local
Ollama + qwen3:8b. Every number reported is measured, nothing is estimated.

Usage (via ./benchmark.sh):
    python benchmarks/run_benchmark.py [--cold] [--ctx-sweep] [--lines N]

--cold       unload qwen3:8b first (keep_alive=0) to measure a true cold start.
             This only frees VRAM; Ollama reloads the model on the next request.
--ctx-sweep  also measure VRAM / latency for num_ctx 2048/4096/8192 (reloads the model).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.main import create_app  # noqa: E402
from benchmarks.resources import ResourceSampler  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
TOKEN = "benchmark-token-0123456789abcdefghij"
RESULTS = ROOT / "benchmarks" / "results"


# ------------------------------------------------------------------- GPU
class GpuSampler:
    """Samples nvidia-smi every 250 ms in a background thread."""

    def __init__(self):
        self.samples: list[tuple[float, int, int]] = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=3).stdout.strip().splitlines()[0]
                mem, util = (int(x.strip()) for x in out.split(","))
                self.samples.append((time.time(), mem, util))
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(0.25)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(2)

    def summary(self) -> dict | None:
        if not self.samples:
            return None
        mems = [m for _, m, _ in self.samples]
        utils = [u for _, _, u in self.samples]
        return {"samples": len(self.samples), "vram_used_min_mib": min(mems), "vram_used_max_mib": max(mems),
                "util_mean_pct": round(statistics.fmean(utils), 1), "util_max_pct": max(utils)}


def gpu_now() -> dict | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3)
        name, total, used = (x.strip() for x in out.stdout.strip().splitlines()[0].split(","))
        return {"name": name, "total_mib": int(total), "used_mib": int(used)}
    except Exception:  # noqa: BLE001
        return None


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 1)


def dist(values) -> dict:
    return {"n": len(values), "min": round(min(values), 1) if values else None, "p50": pct(values, 0.5),
            "p90": pct(values, 0.9), "p95": pct(values, 0.95), "max": round(max(values), 1) if values else None,
            "mean": round(statistics.fmean(values), 1) if values else None}


# ------------------------------------------------------------- helpers
async def ollama_ps(client: httpx.AsyncClient) -> list[dict]:
    r = await client.get(f"{OLLAMA}/api/ps")
    return r.json().get("models", [])


async def unload(client: httpx.AsyncClient, model: str) -> None:
    await client.post(f"{OLLAMA}/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)
    for _ in range(40):
        if not any(m["name"] == model for m in await ollama_ps(client)):
            return
        await asyncio.sleep(0.25)


async def translate(api: httpx.AsyncClient, text: str, **kw) -> tuple[dict, float]:
    t0 = time.perf_counter()
    r = await api.post("/api/translate", json={"text": text, **kw})
    wall = (time.perf_counter() - t0) * 1000
    r.raise_for_status()
    return r.json(), wall


def make_app(tmp: Path, **overrides):
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "lib.sqlite3",
                 warmup_on_start=False, **overrides)
    return create_app(s, token=TOKEN), s


# ------------------------------------------------------------ benchmark
async def run(args) -> dict:
    corpus = json.loads((ROOT / "benchmarks" / "corpus_robotics.json").read_text())["lines"][: args.lines]
    report: dict = {"timestamp": datetime.now().isoformat(timespec="seconds"), "corpus_lines": len(corpus)}
    raw = httpx.AsyncClient(timeout=120)
    report["ollama_version"] = (await raw.get(f"{OLLAMA}/api/version")).json()["version"]
    report["gpu_idle"] = gpu_now()
    # Idle baseline of the whole machine (other apps keep running: this is the
    # real background load the translator shares the machine with).
    with ResourceSampler(1.0) as idle:
        await asyncio.sleep(args.idle_seconds)
    report["resources_idle"] = idle.summary()

    tmp = Path(tempfile.mkdtemp(prefix="ult-bench-"))
    app, settings = make_app(tmp)
    report["config"] = {"model": settings.model, "num_ctx": settings.num_ctx, "temperature": settings.temperature,
                        "keep_alive": settings.keep_alive, "max_concurrency": settings.max_concurrency}

    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841",
                                headers={"X-ULT-Token": TOKEN}, timeout=180)
        tr = app.state.translator

        # 1. cold start ------------------------------------------------------
        if args.cold:
            await unload(raw, settings.model)
            report["gpu_after_unload"] = gpu_now()
        loaded = any(m["name"] == settings.model for m in await ollama_ps(raw))
        t0 = time.perf_counter()
        w = (await api.post("/api/warmup", json={})).json()
        report["first_request"] = {"model_was_loaded": loaded, "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
                                   "ollama_load_ms": w.get("load_ms"), "state": w.get("state")}
        ps = await ollama_ps(raw)
        m = next((x for x in ps if x["name"] == settings.model), {})
        report["model_loaded"] = {"size_mib": round(m.get("size", 0) / 2**20),
                                  "size_vram_mib": round(m.get("size_vram", 0) / 2**20),
                                  "context_length": m.get("context_length")}
        report["gpu_after_load"] = gpu_now()
        print("first request:", report["first_request"], report["model_loaded"], flush=True)

        # 2. warm, uncached, sequential live translations -------------------
        rows = []
        context: list[str] = []
        res_live = ResourceSampler(0.5, {"benchmark_process": "run_benchmark.py", "ollama_runner": "llama-server"})
        with GpuSampler() as gpu, res_live:
            for line in corpus:
                before_calls = tr.stats.model_calls
                data, wall = await translate(api, line, context=context[-3:])
                rows.append({"text": line, "translation": data["translation"], "wall_ms": round(wall, 1),
                             "cached": data["cached"], "skipped": data["skipped"], "attempts": data["attempts"],
                             "warnings": data["warnings"], "model_calls": tr.stats.model_calls - before_calls})
                context.append(line)
                print(f"  {wall:7.1f} ms  {'C' if data['cached'] else ' '} {line[:60]!r} -> {data['translation'][:70]!r}", flush=True)
        uncached = [r["wall_ms"] for r in rows if not r["cached"] and not r["skipped"]]
        report["live_uncached"] = dist(uncached)
        report["live_uncached"]["under_1000ms_pct"] = round(100 * sum(x < 1000 for x in uncached) / len(uncached), 1)
        report["live_uncached"]["under_1500ms_pct"] = round(100 * sum(x < 1500 for x in uncached) / len(uncached), 1)
        report["live_uncached"]["under_2000ms_pct"] = round(100 * sum(x < 2000 for x in uncached) / len(uncached), 1)
        report["retries"] = sum(1 for r in rows if r["attempts"] > 1)
        report["lines_with_warnings"] = [r for r in rows if r["warnings"]]
        report["repeated_lines_served_from_cache"] = sum(1 for r in rows if r["cached"])
        report["gpu_during_live"] = gpu.summary()
        report["resources_during_live"] = res_live.summary()
        snap = tr.stats.snapshot()
        report["model_gen_tok_per_s_mean"] = snap["gen_tok_per_s"]
        report["translations"] = rows

        # Prompt prefix reuse: look at Ollama's own counters for two calls.
        client = app.state.client
        from backend.prompts import build_single_messages
        r1 = await client.chat(build_single_messages("A first probe line about the robot.", context=[], terms=[], keep=[]))
        r2 = await client.chat(build_single_messages("A second probe line about the sensor.", context=[], terms=[], keep=[]))
        report["prompt_eval"] = {"prompt_tokens": r2.prompt_tokens, "prompt_eval_ms_first": round(r1.prompt_eval_ms, 1),
                                 "prompt_eval_ms_second": round(r2.prompt_eval_ms, 1),
                                 "gen_tokens": r2.gen_tokens, "gen_ms": round(r2.gen_ms, 1)}

        # 3. cache hits --------------------------------------------------------
        mem = []
        for line in corpus[:20]:
            _, wall = await translate(api, line)
            mem.append(wall)
        app.state.cache._mem.clear()  # force the SQLite layer
        sql = []
        for line in corpus[:20]:
            _, wall = await translate(api, line)
            sql.append(wall)
        report["cache_hit_memory_ms"] = dist(mem)
        report["cache_hit_sqlite_ms"] = dist(sql)
        report["cache_stats"] = (await api.get("/api/cache/stats")).json()

        # 4. batch: sequential vs json ------------------------------------------
        await api.delete("/api/cache")
        batch_lines = corpus[:12]
        items = [{"id": str(i), "text": t} for i, t in enumerate(batch_lines)]
        t0 = time.perf_counter()
        seq = (await api.post("/api/translate/batch", json={"items": items, "mode": "sequential"})).json()
        seq_ms = (time.perf_counter() - t0) * 1000
        await api.delete("/api/cache")
        t0 = time.perf_counter()
        js = (await api.post("/api/translate/batch", json={"items": items, "mode": "json"})).json()
        js_ms = (time.perf_counter() - t0) * 1000
        report["batch"] = {
            "items": len(items),
            "sequential": {"total_ms": round(seq_ms, 1), "per_item_ms": round(seq_ms / len(items), 1),
                           "model_calls": seq["model_calls"], "errors": sum(1 for r in seq["results"] if r["error"])},
            "json": {"total_ms": round(js_ms, 1), "per_item_ms": round(js_ms / len(items), 1),
                     "model_calls": js["model_calls"], "errors": sum(1 for r in js["results"] if r["error"]),
                     "note": "model_calls > ceil(items/chunk) means some chunks fell back to sequential"},
            "json_vs_sequential_identical": sum(1 for a, b in zip(seq["results"], js["results"])
                                                if a["translation"] == b["translation"]),
            "json_sample": [{"en": r["source"], "tr": r["translation"]} for r in js["results"][:6]],
        }
        print("batch:", report["batch"]["sequential"], report["batch"]["json"], flush=True)

        # 5. concurrency + priority --------------------------------------------
        await api.delete("/api/cache")
        conc = corpus[12:20]
        t0 = time.perf_counter()
        res = await asyncio.gather(*[translate(api, t) for t in conc])
        report["concurrent_8"] = {"total_ms": round((time.perf_counter() - t0) * 1000, 1),
                                  "latencies": dist([w for _, w in res]),
                                  "note": "max_concurrency=1: requests are queued on the single GPU slot"}
        await api.delete("/api/cache")
        pre_items = [{"id": str(i), "text": t} for i, t in enumerate(corpus[20:32])]
        batch_task = asyncio.create_task(api.post("/api/translate/batch",
                                                  json={"items": pre_items, "priority": "prefetch"}))
        await asyncio.sleep(1.0)
        _, live_ms = await translate(api, "This live line arrives while a prefetch batch is running.", priority="live")
        await batch_task
        report["live_during_prefetch_ms"] = round(live_ms, 1)
        print("live during prefetch:", live_ms, flush=True)

        # 6. stale cancellation: abandon a request, check Ollama stops -----------
        await api.delete("/api/cache")
        t = asyncio.create_task(tr.translate(corpus[5] + " " + corpus[9], priority="live"))
        await asyncio.sleep(0.3)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
        _, after_cancel = await translate(api, "Short line after a cancelled one.")
        report["request_after_cancel_ms"] = round(after_cancel, 1)
        report["stale_cancelled_count"] = tr.inflight.cancelled
        await api.aclose()

    # 7. num_ctx sweep --------------------------------------------------------------
    if args.ctx_sweep:
        sweep = []
        for ctx in (2048, 4096, 8192):
            app2, _ = make_app(tmp, num_ctx=ctx)
            async with app2.router.lifespan_context(app2):
                api2 = httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://127.0.0.1:17841",
                                         headers={"X-ULT-Token": TOKEN}, timeout=180)
                await api2.delete("/api/cache")
                t0 = time.perf_counter()
                await api2.post("/api/warmup", json={})
                reload_ms = (time.perf_counter() - t0) * 1000
                ps = await ollama_ps(raw)
                m = next((x for x in ps if x["name"] == "qwen3:8b"), {})
                lat = []
                for line in corpus[20:30]:
                    _, w = await translate(api2, line)
                    lat.append(w)
                sweep.append({"num_ctx": ctx, "reload_ms": round(reload_ms, 1),
                              "size_vram_mib": round(m.get("size_vram", 0) / 2**20),
                              "gpu_used_mib": (gpu_now() or {}).get("used_mib"), "latency": dist(lat)})
                print("ctx", sweep[-1], flush=True)
                await api2.aclose()
        report["num_ctx_sweep"] = sweep
        # restore the default context so the next real use does not pay a reload
        app3, _ = make_app(tmp)
        async with app3.router.lifespan_context(app3):
            api3 = httpx.AsyncClient(transport=httpx.ASGITransport(app=app3), base_url="http://127.0.0.1:17841",
                                     headers={"X-ULT-Token": TOKEN}, timeout=180)
            await api3.post("/api/warmup", json={})
            await api3.aclose()

    report["gpu_end"] = gpu_now()
    await raw.aclose()
    return report


def to_markdown(r: dict) -> str:
    L = []
    a = L.append
    a(f"# Benchmark — {r['timestamp']}\n")
    a(f"- Ollama {r['ollama_version']}, model `{r['config']['model']}`, num_ctx {r['config']['num_ctx']}, "
      f"temperature {r['config']['temperature']}, corpus {r['corpus_lines']} lines")
    g = r.get("gpu_idle") or {}
    a(f"- GPU: {g.get('name')} ({g.get('total_mib')} MiB)\n")
    fr = r["first_request"]
    a("## First request\n")
    a(f"- model loaded before: {fr['model_was_loaded']} · wall {fr['wall_ms']} ms · Ollama load {fr['ollama_load_ms']} ms")
    ml = r["model_loaded"]
    a(f"- loaded model: {ml['size_vram_mib']} MiB in VRAM of {ml['size_mib']} MiB total, context {ml['context_length']}\n")
    lu = r["live_uncached"]
    a("## Live translation (warm model, cache miss, end-to-end backend)\n")
    a("| n | min | p50 | p90 | p95 | max | mean | <1 s | <1.5 s | <2 s |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    a(f"| {lu['n']} | {lu['min']} | {lu['p50']} | {lu['p90']} | {lu['p95']} | {lu['max']} | {lu['mean']} | "
      f"{lu['under_1000ms_pct']}% | {lu['under_1500ms_pct']}% | {lu['under_2000ms_pct']}% |\n")
    a(f"- generation speed (mean): {r['model_gen_tok_per_s_mean']} tok/s · retries: {r['retries']} · "
      f"lines with warnings: {len(r['lines_with_warnings'])}")
    pe = r["prompt_eval"]
    a(f"- prompt: {pe['prompt_tokens']} tokens; prompt eval {pe['prompt_eval_ms_first']} ms → {pe['prompt_eval_ms_second']} ms "
      f"(prefix reuse); generation {pe['gen_tokens']} tokens in {pe['gen_ms']} ms")
    gd = r.get("gpu_during_live") or {}
    a(f"- GPU during the run: VRAM {gd.get('vram_used_min_mib')}–{gd.get('vram_used_max_mib')} MiB, "
      f"utilisation mean {gd.get('util_mean_pct')}% / max {gd.get('util_max_pct')}%\n")
    def res_line(title, r):
        if not r:
            return
        g = lambda k, f="mean": (r.get(k) or {}).get(f)  # noqa: E731
        a(f"- {title}: CPU ort. %{g('cpu_pct')} (p95 %{g('cpu_pct', 'p95')}), RAM {g('ram_used_mib')} MiB, "
          f"VRAM {g('gpu_vram_used')} MiB (boş min {g('gpu_vram_free', 'min')}), GPU ort. %{g('gpu_util')}, "
          f"sıcaklık maks {g('gpu_temp', 'max')} °C, güç ort. {g('gpu_power')} W; "
          f"ollama runner CPU ort. %{g('ollama_runner_cpu_pct')}, RSS {g('ollama_runner_rss_mib')} MiB")
    a("## System resources\n")
    res_line("idle (other apps running)", r.get("resources_idle"))
    res_line("during live translation", r.get("resources_during_live"))
    a("")
    a("## Cache\n")
    a(f"- memory hit p50 {r['cache_hit_memory_ms']['p50']} ms · SQLite hit p50 {r['cache_hit_sqlite_ms']['p50']} ms")
    a(f"- repeated corpus lines served from cache during the live run: {r['repeated_lines_served_from_cache']}\n")
    b = r["batch"]
    a(f"## Batch ({b['items']} lines)\n")
    a("| mode | total ms | per line ms | model calls | errors |")
    a("|---|---|---|---|---|")
    for k in ("sequential", "json"):
        x = b[k]
        a(f"| {k} | {x['total_ms']} | {x['per_item_ms']} | {x['model_calls']} | {x['errors']} |")
    a("")
    c = r["concurrent_8"]
    a("## Concurrency / priority\n")
    a(f"- 8 concurrent distinct lines: total {c['total_ms']} ms, per-request p50 {c['latencies']['p50']} / max {c['latencies']['max']} ms")
    a(f"- live line while a 12-line prefetch batch runs: {r['live_during_prefetch_ms']} ms")
    a(f"- request right after a cancelled (stale) one: {r['request_after_cancel_ms']} ms · cancelled jobs: {r['stale_cancelled_count']}\n")
    if r.get("num_ctx_sweep"):
        a("## num_ctx sweep\n")
        a("| num_ctx | reload ms | model VRAM MiB | GPU used MiB | p50 ms |")
        a("|---|---|---|---|---|")
        for s in r["num_ctx_sweep"]:
            a(f"| {s['num_ctx']} | {s['reload_ms']} | {s['size_vram_mib']} | {s['gpu_used_mib']} | {s['latency']['p50']} |")
        a("")
    a("## Sample translations\n")
    for row in r["translations"][:40]:
        a(f"- `{row['wall_ms']} ms` {row['text']}  \n  → {row['translation']}")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--ctx-sweep", action="store_true")
    ap.add_argument("--lines", type=int, default=40)
    ap.add_argument("--idle-seconds", type=float, default=10)
    args = ap.parse_args()
    report = asyncio.run(run(args))
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    jp = RESULTS / f"benchmark_{stamp}.json"
    mp = RESULTS / f"benchmark_{stamp}.md"
    jp.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    mp.write_text(to_markdown(report))
    (RESULTS / "benchmark_latest.md").write_text(to_markdown(report))
    print(f"\nsaved {jp.relative_to(ROOT)} and {mp.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
