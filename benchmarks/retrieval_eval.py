#!/usr/bin/env python3
"""v0.6.x: retrieval quality of the knowledge engine (FTS5/BM25), measured.

The 9 MIT OCW fixture transcripts (tools/fetch_test_audio.py) are loaded as
lessons into a temporary library. For every query in
tests/knowledge_eval/queries.json the relevant lines are the reference captions
of that fixture containing one of its phrases. A hit is relevant when it is from
that lesson and within ±10 s of a relevant line.

Modes:
  raw       BM25 on the query as typed
  keywords  BM25 on the query + English keywords from qwen3 (the /ask path for
            non-English questions; needs the local Ollama)
Metrics: Precision@5, Recall@5 (relevant 10-s buckets covered), MRR, by language.
Output: benchmarks/results/retrieval_<ts>.{json,md}
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.cache import TranslationCache  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.glossary import Glossary  # noqa: E402
from backend.knowledge import Knowledge  # noqa: E402
from backend.library import Library  # noqa: E402
from backend.ollama_client import OllamaClient  # noqa: E402
from backend.textutil import detect_language  # noqa: E402
from backend.translator import Translator  # noqa: E402

FIX = ROOT / "tests" / "audio" / "fixtures"
TOL = 10.0


def load(lib: Library) -> dict:
    ids = {}
    for f in sorted(FIX.glob("*.json")):
        d = json.loads(f.read_text())
        lid = lib.upsert_lesson(platform="local", course_slug="mit-ocw", course_title="MIT OCW fixtures",
                                lesson_external_id=d["id"], lesson_title=d["title"], url_path=None, duration_s=d["duration_s"])
        lib.add_segments(lid, [{"start": c["start"], "end": c["end"], "en": c["text"], "tr": None} for c in d["cues"]])
        ids[d["id"]] = {"lesson": lid, "cues": d["cues"]}
    return ids


def metrics(hits: list[dict], q: dict, fx: dict) -> dict:
    target = fx[q["fixture"]]
    rel_times = [c["start"] for c in target["cues"] if any(p in c["text"].lower() for p in q["phrases"])]
    buckets = {int(t // TOL) for t in rel_times}
    top = hits[:5]
    rel = [h.get("lesson_id") == target["lesson"] and any(abs(h["t"] - t) <= TOL for t in rel_times) for h in top]
    covered = {b for h in top if h.get("lesson_id") == target["lesson"] for b in buckets
               if any(abs(h["t"] - t) <= TOL for t in rel_times if int(t // TOL) == b)}
    first = next((i + 1 for i, r in enumerate(rel) if r), None)
    return {"p5": sum(rel) / 5, "r5": len(covered) / len(buckets) if buckets else 0.0, "rr": 1 / first if first else 0.0,
            "lesson_hit5": any(h.get("lesson_id") == target["lesson"] for h in top)}


async def main() -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="ult-ret-"))
    s = Settings(db_path=tmp / "c", token_path=tmp / "t", library_path=tmp / "l.sqlite3")
    lib = Library(s.library_path)
    fx = load(lib)
    client = OllamaClient(s)
    tr = Translator(s, client, TranslationCache(s.db_path, 0), Glossary(s.glossary_path))
    k = Knowledge(lib, client, tr)
    qs = json.loads((ROOT / "tests" / "knowledge_eval" / "queries.json").read_text())["queries"]
    rows = []
    for q in qs:
        raw = metrics(k.search(q["q"], 10), q, fx)
        kw = ""
        if k.needs_keywords(q["q"]):  # same rule as /api/knowledge/ask
            kw = await k.keywords(q["q"])
        kwm = metrics(k.search(q["q"], 10, extra_terms=kw), q, fx)
        rows.append({"q": q["q"], "lang": q["lang"], "fixture": q["fixture"], "keywords": kw, "raw": raw, "keywords_mode": kwm})
        print(f"{q['lang']:4} raw MRR {raw['rr']:.2f} kw MRR {kwm['rr']:.2f} | {q['q']} → {kw}", flush=True)
    await client.aclose()

    def agg(sel, mode):
        xs = [r[mode] for r in rows if sel(r)]
        n = len(xs) or 1
        return {"n": len(xs), "P@5": round(sum(x["p5"] for x in xs) / n, 3), "R@5": round(sum(x["r5"] for x in xs) / n, 3),
                "MRR": round(sum(x["rr"] for x in xs) / n, 3), "lesson@5": round(sum(x["lesson_hit5"] for x in xs) / n, 3)}
    groups = {"all": lambda r: True, "en": lambda r: r["lang"] == "en", "tr": lambda r: r["lang"] == "tr",
              "term/code": lambda r: r["lang"] in ("term", "code")}
    return {"timestamp": datetime.now().isoformat(timespec="seconds"), "lessons": len(fx), "queries": len(rows),
            "summary": {g: {"raw": agg(f, "raw"), "keywords": agg(f, "keywords_mode")} for g, f in groups.items()},
            "rows": rows}


def to_md(r: dict) -> str:
    L = [f"# Retrieval değerlendirmesi — {r['timestamp']}\n",
         f"- {r['lessons']} ders (MIT OCW kesitleri, yalnızca İngilizce transkript), {r['queries']} sorgu; ilgili = doğru ders ve ilgili satıra ±10 s.\n",
         "| grup | mod | n | P@5 | R@5 | MRR | doğru ders ilk 5'te |", "|---|---|---|---|---|---|---|"]
    for g, m in r["summary"].items():
        for mode in ("raw", "keywords"):
            x = m[mode]
            L.append(f"| {g} | {mode} | {x['n']} | {x['P@5']} | {x['R@5']} | {x['MRR']} | {x['lesson@5']} |")
    L += ["", "| dil | sorgu | anahtar kelimeler (qwen3) | MRR raw | MRR keywords |", "|---|---|---|---|---|"]
    for x in r["rows"]:
        L.append(f"| {x['lang']} | {x['q']} | {x['keywords']} | {x['raw']['rr']:.2f} | {x['keywords_mode']['rr']:.2f} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    res = asyncio.run(main())
    out = ROOT / "benchmarks" / "results"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (out / f"retrieval_{stamp}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    (out / f"retrieval_{stamp}.md").write_text(to_md(res))
    print(to_md(res))
