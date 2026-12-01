"""V1.2 math lab benchmark: the hand-referenced problem set through the real sandbox.

Measures, per problem: solved (no error), matches the hand-written reference,
verification label, wall time. Writes benchmarks/results/math_eval_<ts>.json.
Usage: env -u PYTHONPATH .venv/bin/python benchmarks/math_eval.py"""
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.core.sandbox import Sandbox, SandboxError  # noqa: E402
from backend.modules.mathlab.evalcheck import check  # noqa: E402
from backend.modules.mathlab.router import ComputeIn, build_args  # noqa: E402


async def main():
    probs = json.loads((ROOT / "backend/modules/mathlab/problems.json").read_text())["problems"]
    sb = Sandbox(slots=1, mem_mib=2048, default_timeout=60)
    rows = []
    t_start = time.perf_counter()
    try:
        await sb.run("math.simplify", build_args(ComputeIn(op="simplify", expr="x"))[1])  # warm-up (imports)
        for p in probs:
            task, args = build_args(ComputeIn(**p["req"]))
            t0 = time.perf_counter()
            try:
                res = await sb.run(f"math.{task}", args, timeout=60)
                ok, got = check(p, res)
                rows.append({"id": p["id"], "topic": p["topic"], "solved": True, "match": ok, "got": got[:200],
                             "verification": res.get("verification", {}).get("overall"), "ms": round((time.perf_counter() - t0) * 1000)})
            except SandboxError as e:
                rows.append({"id": p["id"], "topic": p["topic"], "solved": False, "match": False, "error": f"{e.code}: {e}",
                             "verification": None, "ms": round((time.perf_counter() - t0) * 1000)})
    finally:
        await sb.close()
    n = len(rows)
    ms = [r["ms"] for r in rows]
    summary = {"problems": n, "solved": sum(r["solved"] for r in rows), "match_reference": sum(r["match"] for r in rows),
               "verified": sum(r["verification"] == "verified" for r in rows),
               "ms_median": statistics.median(ms), "ms_p95": sorted(ms)[int(0.95 * (n - 1))], "ms_max": max(ms),
               "total_s": round(time.perf_counter() - t_start, 1)}
    by_topic = {}
    for r in rows:
        t = by_topic.setdefault(r["topic"], [0, 0, 0])
        t[0] += 1
        t[1] += r["match"]
        t[2] += r["verification"] == "verified"
    out = {"summary": summary, "by_topic": {k: {"n": v[0], "match": v[1], "verified": v[2]} for k, v in by_topic.items()}, "rows": rows,
           "note": "Referanslar elle yazıldı (backend/modules/mathlab/problems.json); eşleşme bağımsız karşılaştırmadır."}
    (ROOT / "benchmarks/results").mkdir(exist_ok=True)
    path = ROOT / f"benchmarks/results/math_eval_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(summary, ensure_ascii=False))
    print("→", path.relative_to(ROOT))


if __name__ == "__main__":
    asyncio.run(main())
