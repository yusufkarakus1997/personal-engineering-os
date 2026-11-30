#!/usr/bin/env python3
"""Human-labelled reference set for lecture-note accuracy (v0.4.1).

The pipeline's own labels (including Qwen3's entailment check) are NOT ground
truth. Ground truth comes from a person who reads each generated item next to
the transcript and decides whether the transcript supports it.

Workflow
  1. generate  run the notes pipeline on a transcript and write a labelling file
       python tools/notes_eval.py generate --fixture control_feedback --out tests/notes_eval/datasets/control.json
       python tools/notes_eval.py generate --lesson-id 12 --out ...        (a lesson from data/library.sqlite3)
  2. label     interactive, BLIND (the pipeline's label is hidden while you judge)
       python tools/notes_eval.py label tests/notes_eval/datasets/control.json
  3. score     metrics over one or more labelled files
       python tools/notes_eval.py score tests/notes_eval/datasets/*.json

File format: tests/notes_eval/README.md (format "ult-notes-eval/1").

Metrics (positive = the pipeline shows the item as verified lesson content,
i.e. SOURCE_EXTRACTED or SOURCE_PARAPHRASED; truth = human "supported"):
  precision, recall, F1
  false_verification_rate  verified items the human did NOT mark supported
                           ÷ all items the human did not mark supported        (priority error)
  unsupported_claim_rate   human partial/unsupported ÷ all judged items (raw model output)
  shown_unsupported_rate   human partial/unsupported ÷ verified items (what the user sees; = 1 − precision)
  timestamp_accuracy       verified items whose time is within ±tolerance of a human-marked
                           supporting time ÷ verified items that have a human time
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FORMAT = "ult-notes-eval/1"
VERIFIED = ("SOURCE_EXTRACTED", "SOURCE_PARAPHRASED")
HUMAN = {"s": "supported", "p": "partial", "u": "unsupported", "k": "ai_ok"}
CLAIM_CATS = ("objectives", "key_points", "concepts", "formulas", "algorithms", "prerequisites", "terms", "code")


# ------------------------------------------------------------------ build
def items_from_content(content: dict) -> list[dict]:
    """Flatten generated notes into judgeable items (every label, every section)."""
    from backend.notes import claim_text
    out = []

    def add(cat, text, t, label, reason=None, evidence=None):
        out.append({"id": len(out), "category": cat, "text": text, "t": t, "pipeline_label": label,
                    "pipeline_reason": reason, "evidence": (evidence or {}).get("text"), "human": None, "human_t": None})
    for cat in CLAIM_CATS:
        for x in content.get(cat, []) or []:
            if isinstance(x, str):
                add(cat, x, None, None)
                continue
            text = x.get("en") if cat == "terms" else x.get("code") if cat == "code" else claim_text(cat, x)
            add(cat, text, x.get("t"), x.get("label"), x.get("reason"), x.get("evidence"))
    for x in content.get("unverified", []) or []:
        add(x.get("category"), x.get("text"), x.get("t"), "UNVERIFIED", x.get("reason"), x.get("evidence"))
    for x in content.get("ai_explanations", []) or []:
        add("ai_explanation", x.get("text"), None, "AI_EXPLANATION")
    if content.get("summary"):
        add("summary", content["summary"], None, content.get("summary_label"))
    return out


def dataset(source: dict, transcript: list[dict], content: dict, stats: dict | None) -> dict:
    return {"format": FORMAT, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "source": source,
            "pipeline": {"stats": stats}, "transcript": [{"t": s["start"], "en": s["en"]} for s in transcript],
            "items": items_from_content(content), "labeller": None}


async def _generate(segments: list[dict], title: str) -> tuple[dict, dict]:
    import httpx

    from backend.config import Settings
    from backend.main import create_app
    tmp = Path(tempfile.mkdtemp(prefix="ult-neval-"))
    token = "notes-eval-token-0123456789abcdef"
    s = Settings(db_path=tmp / "c.sqlite3", token_path=tmp / "t", library_path=tmp / "l.sqlite3",
                 warmup_on_start=False, notes_idle_s=0)
    app = create_app(s, token=token)
    async with app.router.lifespan_context(app):
        api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:17841",
                                headers={"X-ULT-Token": token}, timeout=900)
        lid = (await api.post("/api/library/session", json={
            "platform": "web", "course_slug": "notes-eval", "lesson_id": "1", "lesson_title": title[:300],
            "segments": segments})).json()["lesson"]
        nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={"force": True})).json()["notes_id"]
        while True:
            n = (await api.get(f"/api/library/notes/{nid}")).json()
            if n["status"] in ("done", "failed", "cancelled"):
                break
            await asyncio.sleep(1)
        await api.aclose()
    if n["status"] != "done":
        raise SystemExit(f"notes job {n['status']}: {n.get('error')}")
    return n["content"], n["stats"]


def cmd_generate(a) -> None:
    if a.fixture:
        meta = json.loads((ROOT / "tests/audio/fixtures" / f"{a.fixture}.json").read_text())
        segs = [{"start": round(c["start"], 2), "end": round(c["end"], 2), "en": c["text"][:1000]} for c in meta["cues"]]
        source = {"kind": "fixture", "id": meta["id"], "title": meta["title"], "license": meta["license"],
                  "attribution": meta["attribution"]}
    else:
        from backend.config import load_settings
        from backend.library import Library
        lesson = Library(load_settings().library_path).lesson(a.lesson_id)
        if not lesson:
            raise SystemExit("lesson not found")
        segs = [{"start": s["start"], "end": s["end"], "en": s["en"]} for s in lesson["segments"]]
        source = {"kind": "library", "lesson_id": a.lesson_id, "title": lesson.get("title")}
    t0 = time.perf_counter()
    content, stats = asyncio.run(_generate(segs, source.get("title") or "lecture"))
    ds = dataset(source, segs, content, stats)
    ds["pipeline"]["seconds"] = round(time.perf_counter() - t0, 1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(ds, ensure_ascii=False, indent=1))
    print(f"{len(ds['items'])} items → {a.out}; label them with: python tools/notes_eval.py label {a.out}")


# ------------------------------------------------------------------ label
def cmd_label(a) -> None:
    path = Path(a.file)
    ds = json.loads(path.read_text())
    assert ds.get("format") == FORMAT, "not a notes-eval file"
    if not ds.get("labeller"):
        ds["labeller"] = input("Your name/initials (stored in the file): ").strip() or "anonymous"
    tr = ds["transcript"]
    for it in ds["items"]:
        if it["human"] and not a.relabel:
            continue
        print("\n" + "=" * 78)
        print(f"[{it['id']}] {it['category']}  (time given: {it['t']})")
        print(f"CLAIM: {it['text']}")
        if it["t"] is not None:
            near = [x for x in tr if abs(x["t"] - it["t"]) <= 12]
            for x in near:
                print(f"   {x['t']:8.1f}  {x['en']}")
        print("s=supported  p=partial  u=unsupported  k=not in transcript but correct background  "
              "f=find text  ?=skip  q=quit")
        while True:
            ans = input("> ").strip().lower()
            if ans == "q":
                path.write_text(json.dumps(ds, ensure_ascii=False, indent=1))
                return
            if ans == "?":
                break
            if ans.startswith("f "):
                q = ans[2:]
                for x in tr:
                    if q in x["en"].lower():
                        print(f"   {x['t']:8.1f}  {x['en']}")
                continue
            if ans in HUMAN:
                it["human"] = HUMAN[ans]
                if it["human"] in ("supported", "partial"):
                    tt = input("supporting time in seconds (Enter = the time given): ").strip()
                    it["human_t"] = float(tt) if tt else it["t"]
                path.write_text(json.dumps(ds, ensure_ascii=False, indent=1))
                break
    path.write_text(json.dumps(ds, ensure_ascii=False, indent=1))
    print("all items labelled")


# ------------------------------------------------------------------ score
def score(datasets: list[dict], ts_tol: float = 5.0) -> dict:
    tp = fp = fn = tn = 0
    neg = unsupported = judged = 0
    ts_ok = ts_n = 0
    per_label: dict = {}
    for ds in datasets:
        assert ds.get("format") == FORMAT, "not a notes-eval file"
        for it in ds["items"]:
            h = it.get("human")
            if h is None or it["category"] in ("ai_explanation",):
                continue
            judged += 1
            truth = h == "supported"
            pred = it.get("pipeline_label") in VERIFIED
            per_label.setdefault(it.get("pipeline_label") or "none", {}).setdefault(h, 0)
            per_label[it.get("pipeline_label") or "none"][h] += 1
            if not truth:
                neg += 1  # partial, unsupported, or correct-but-not-in-transcript
            if h in ("partial", "unsupported"):
                unsupported += 1
            tp += pred and truth
            fp += pred and not truth
            fn += (not pred) and truth
            tn += (not pred) and not truth
            if pred and it.get("human_t") is not None and it.get("t") is not None:
                ts_n += 1
                ts_ok += abs(float(it["human_t"]) - float(it["t"])) <= ts_tol
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    f1 = 2 * prec * rec / (prec + rec) if prec and rec else None
    r = lambda x: round(x, 3) if x is not None else None  # noqa: E731
    false_ver = [it for ds in datasets for it in ds["items"]
                 if it.get("pipeline_label") in VERIFIED and it.get("human") in ("partial", "unsupported", "ai_ok")]
    return {"files": len(datasets), "judged": judged, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": r(prec), "recall": r(rec), "f1": r(f1),
            "false_verification_rate": r(fp / neg) if neg else None,
            "unsupported_claim_rate": r(unsupported / judged) if judged else None,
            "shown_unsupported_rate": r(fp / (tp + fp)) if tp + fp else None,
            "timestamp_accuracy": r(ts_ok / ts_n) if ts_n else None, "timestamp_tolerance_s": ts_tol,
            "by_pipeline_label": per_label,
            "false_verifications": [{"text": it["text"], "label": it["pipeline_label"], "human": it["human"]}
                                    for it in false_ver][:20]}


def cmd_score(a) -> None:
    sets = [json.loads(Path(f).read_text()) for f in a.files]
    res = score(sets, a.tolerance)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    src = g.add_mutually_exclusive_group(required=True)
    src.add_argument("--fixture")
    src.add_argument("--lesson-id", type=int)
    g.add_argument("--out", required=True)
    lab = sub.add_parser("label")
    lab.add_argument("file")
    lab.add_argument("--relabel", action="store_true")
    sc = sub.add_parser("score")
    sc.add_argument("files", nargs="+")
    sc.add_argument("--tolerance", type=float, default=5.0)
    a = ap.parse_args()
    {"generate": cmd_generate, "label": cmd_label, "score": cmd_score}[a.cmd](a)


if __name__ == "__main__":
    main()
