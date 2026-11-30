#!/usr/bin/env python3
"""v0.2.0: compare the Fast / Balanced / Quality translation profiles on the
real local qwen3:8b. Every number is measured.

Each profile translates the same 40-line corpus from an empty cache, the way
the extension would call it: up to 6 preceding lines as context and, when the
list is known, the next 3 lines as "following" (the backend trims both per
profile). Writes benchmarks/results/profiles_<ts>.{json,md}.
"""
from __future__ import annotations

import argparse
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

TOKEN = "profiles-benchmark-token-0123456789abc"
RESULTS = ROOT / "benchmarks" / "results"
# Fragments whose meaning depends on the next line: where Quality should help.
FRAGMENT_IDX = [1, 2, 7, 8, 32]


def load_avg() -> float:
    return float(Path("/proc/loadavg").read_text().split()[0])


async def run(args) -> dict:
    lines = json.loads((ROOT / "benchmarks" / "corpus_robotics.json").read_text())["lines"][: args.lines]
    report = {"timestamp": datetime.now().isoformat(timespec="seconds"), "lines": len(lines),
              "load_avg_start": load_avg(), "profiles": {}}
    tmp = Path(tempfile.mkdtemp(prefix="ult-prof-"))
    app = create_app(Settings(db_path=tmp / "c.sqlite3", token_path=tmp / "t", library_path=tmp / "l.sqlite3",
                              warmup_on_start=False), token=TOKEN)
    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841",
                                headers={"X-ULT-Token": TOKEN}, timeout=180)
        await api.post("/api/warmup", json={})
        await api.delete("/api/cache")
        # Interleaved: every line is translated by all profiles in a rotating
        # order, so changes in background load hit every profile equally.
        # Profiles have separate cache keys, so they never serve each other.
        rows_by = {p: [] for p in args.profiles}
        with ResourceSampler(0.5, {"ollama_runner": "llama-server"}) as res:
            for i, line in enumerate(lines):
                order = args.profiles[i % len(args.profiles):] + args.profiles[: i % len(args.profiles)]
                for prof in order:
                    body = {"text": line, "context": lines[max(0, i - 6):i], "following": lines[i + 1:i + 4],
                            "profile": prof}
                    t0 = time.perf_counter()
                    r = (await api.post("/api/translate", json=body)).json()
                    wall = (time.perf_counter() - t0) * 1000
                    rows_by[prof].append({"i": i, "en": line, "tr": r["translation"], "ms": round(wall, 1),
                                          "cached": r["cached"], "attempts": r["attempts"], "warnings": r["warnings"],
                                          "load": load_avg()})
        report["resources"] = {k: v for k, v in res.summary().items()
                               if k in ("cpu_pct", "gpu_util", "gpu_vram_used", "gpu_temp", "ollama_runner_cpu_pct")}
        for prof in args.profiles:
            rows = rows_by[prof]
            lat = [x["ms"] for x in rows if not x["cached"]]
            report["profiles"][prof] = {
                "n": len(lat), "p50": pct(lat, 0.5), "p90": pct(lat, 0.9), "p95": pct(lat, 0.95),
                "p99": pct(lat, 0.99), "mean": round(statistics.fmean(lat), 1), "max": round(max(lat), 1),
                "under_1s_pct": round(100 * sum(x < 1000 for x in lat) / len(lat), 1),
                "retries": sum(1 for x in rows if x["attempts"] > 1),
                "warnings": sum(1 for x in rows if x["warnings"]),
                "rows": rows,
            }
            print(f"{prof:9s} p50 {report['profiles'][prof]['p50']} ms  p95 {report['profiles'][prof]['p95']} ms", flush=True)
        await api.aclose()
    report["load_avg_end"] = load_avg()
    return report


def to_md(r: dict) -> str:
    L = [f"# Translation profiles — {r['timestamp']}\n",
         f"- corpus {r['lines']} lines · load average {r['load_avg_start']} → {r['load_avg_end']} "
         "(other workloads were running on this machine)\n",
         "Profiles were measured **interleaved** (each line through every profile, rotating order).\n",
         "| profile | p50 ms | p90 | p95 | p99 | mean | <1 s | retries |",
         "|---|---|---|---|---|---|---|---|"]
    for name, p in r["profiles"].items():
        L.append(f"| {name} | {p['p50']} | {p['p90']} | {p['p95']} | {p['p99']} | {p['mean']} | {p['under_1s_pct']}% | "
                 f"{p['retries']} |")
    res = r.get("resources", {})
    L.append(f"\nDuring the run: CPU mean {res.get('cpu_pct', {}).get('mean')}%, GPU util mean "
             f"{res.get('gpu_util', {}).get('mean')}%, VRAM {res.get('gpu_vram_used', {}).get('max')} MiB max, "
             f"GPU temp max {res.get('gpu_temp', {}).get('max')} °C.")
    L.append("\n## Fragments (meaning continues on the next line)\n")
    for i in FRAGMENT_IDX:
        if i >= r["lines"]:
            continue
        first = next(iter(r["profiles"].values()))["rows"][i]["en"]
        L.append(f"**EN:** {first}")
        for name, p in r["profiles"].items():
            L.append(f"- {name}: {p['rows'][i]['tr']}")
        L.append("")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lines", type=int, default=40)
    ap.add_argument("--profiles", nargs="+", default=["fast", "balanced", "quality"])
    args = ap.parse_args()
    report = asyncio.run(run(args))
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (RESULTS / f"profiles_{stamp}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (RESULTS / f"profiles_{stamp}.md").write_text(to_md(report))
    print(to_md(report))


if __name__ == "__main__":
    main()
