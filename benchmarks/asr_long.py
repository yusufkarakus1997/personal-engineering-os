#!/usr/bin/env python3
"""v0.4.1: long continuous Whisper run (stability + end-to-end latency).

All fixture excerpts are played back to back (1 s gap) in REAL TIME as 2 s
chunks, exactly like the extension sends them; Turkish translation (qwen3:8b,
live priority) runs concurrently. Measures, per cue:
  caption latency from segment END   = shown time − end of the spoken segment
  caption latency from segment START = shown time − start of the segment (what a
                                       listener waits for the first words)
  Turkish latency (both)             = + translation
and over time: latency drift (p95 per quarter), process RSS, CPU, VRAM, GPU
temperature, OOM/timeouts, plus WER / term recall of the whole stream.

  python benchmarks/asr_long.py --config A [--max-segment-s 8 --min-silence-ms 500] [--minutes 20]
Output: benchmarks/results/asr_long_<config>_<ts>.{json,md}
"""
from __future__ import annotations

import argparse
import asyncio
import json
import resource
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.asr import DEFAULT_PROMPT, SR, AsrEngine, AsrSession, silero_vad  # noqa: E402
from backend.cache import TranslationCache  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.glossary import Glossary  # noqa: E402
from backend.ollama_client import OllamaClient  # noqa: E402
from backend.translator import Translator  # noqa: E402
from benchmarks.asr_benchmark import CONFIGS, load_audio, load_items, term_recall, wer  # noqa: E402
from benchmarks.resources import ResourceSampler, pct  # noqa: E402

RESULTS = ROOT / "benchmarks" / "results"


def rss_mib() -> float:
    with open("/proc/self/status") as f:
        for ln in f:
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) / 1024
    return 0.0


def q3(v):
    return {"p50": pct(v, .5), "p95": pct(v, .95), "p99": pct(v, .99), "n": len(v)}


async def run(args) -> dict:
    items = load_items()
    cfg = CONFIGS[args.config]
    gap = np.zeros(SR, dtype=np.float32)
    parts, spans = [], []
    offset = 0.0
    for it in items:
        a = load_audio(it["wav"])
        parts += [a, gap]
        spans.append((offset, offset + len(a) / SR, it))
        offset += len(a) / SR + 1.0
    audio = np.concatenate(parts)
    if args.minutes:
        audio = audio[: int(args.minutes * 60 * SR)]
    total_s = len(audio) / SR
    # reference = only the cues that are inside the (possibly capped) audio
    per_file = []
    for start, end, it in spans:
        if start >= total_s:
            break
        cues = [c for c in it["cues"] if start + c["end"] <= total_s + 0.05]
        per_file.append({"id": it["id"], "start": start, "end": min(end, total_s),
                         "ref": " ".join(c["text"] for c in cues), "terms": it.get("terms", []), "hyp": []})

    tmp = Path(tempfile.mkdtemp(prefix="ult-asrl-"))
    s = Settings(db_path=tmp / "c", token_path=tmp / "t", library_path=tmp / "l", asr_model=cfg["model"],
                 asr_device=cfg["device"], asr_cpu_threads=args.threads, asr_max_segment_s=args.max_segment_s,
                 asr_min_silence_ms=args.min_silence_ms)
    client = OllamaClient(s)
    translator = Translator(s, client, TranslationCache(s.db_path, 0), Glossary(s.glossary_path))
    await translator.warmup()
    eng = AsrEngine(s)
    await eng.ensure(cfg["model"], cfg["device"])
    sess = AsrSession("long", max_segment_s=s.asr_max_segment_s, min_silence_ms=s.asr_min_silence_ms, vad=silero_vad)
    rows, pending, text = [], [], []
    rss0 = rss_mib()
    chunk = int(2.0 * SR)
    with ResourceSampler(1.0, {"llama": "llama-server", "bench": "asr_long.py"}) as res:
        t0 = time.perf_counter()

        async def tr(row):
            tq = time.perf_counter()
            await translator.translate(row["text"], priority="live")
            row["tr_s"] = time.perf_counter() - tq

        for i in range(0, len(audio), chunk):
            arrive = (i + chunk) / SR
            wait = arrive - (time.perf_counter() - t0)
            if wait > 0:
                await asyncio.sleep(wait)
            sess.append(audio[i:i + chunk], media_end=min(arrive, total_s), rate=1.0, paused=False)
            for reg, ms, me in sess.take_regions(final=i + chunk >= len(audio)):
                if len(reg) < int(0.25 * SR):
                    continue
                try:
                    out = await eng.transcribe(reg, DEFAULT_PROMPT)
                except asyncio.TimeoutError:
                    continue
                shown = time.perf_counter() - t0
                for sg in out:
                    t = sess.dedupe(sg["text"])
                    if not t:
                        continue
                    text.append(t)
                    for pf in per_file:  # attribute the cue to the excerpt it was spoken in
                        if pf["start"] - 0.5 <= ms < pf["end"] + 0.5:
                            pf["hyp"].append(t)
                            break
                    row = {"ms": ms, "me": me, "shown": shown, "text": t}
                    rows.append(row)
                    pending.append(asyncio.create_task(tr(row)))
        await asyncio.gather(*pending)
        wall = time.perf_counter() - t0
    await client.aclose()
    ref = " ".join(pf["ref"] for pf in per_file)
    hyp = " ".join(text)
    f = p = 0
    files = []
    for pf in per_file:
        h = " ".join(pf["hyp"])
        a, b = term_recall(pf["terms"], pf["ref"], h)
        f, p = f + a, p + b
        files.append({"id": pf["id"], "wer": round(wer(pf["ref"], h), 3), "terms": f"{a}/{b}",
                      "seconds": round(pf["end"] - pf["start"], 1)})
    end_lat = [(r["shown"] - r["me"]) * 1000 for r in rows]
    start_lat = [(r["shown"] - r["ms"]) * 1000 for r in rows]
    tr_end = [(r["shown"] - r["me"] + r.get("tr_s", 0)) * 1000 for r in rows]
    tr_start = [(r["shown"] - r["ms"] + r.get("tr_s", 0)) * 1000 for r in rows]
    quarters = []
    for k in range(4):
        lo, hi = total_s * k / 4, total_s * (k + 1) / 4
        sel = [(r["shown"] - r["me"] + r.get("tr_s", 0)) * 1000 for r in rows if lo <= r["me"] < hi]
        quarters.append({"from_min": round(lo / 60, 1), "p95_tr_end_ms": pct(sel, .95), "n": len(sel)})
    c = eng.status()["counters"]
    return {
        "timestamp": datetime.now().isoformat(timespec="seconds"), "config": args.config, **cfg,
        "device_used": eng.device, "compute_type": eng.compute_type, "admission": eng.admission_reason,
        "threads": args.threads, "max_segment_s": args.max_segment_s, "min_silence_ms": args.min_silence_ms,
        "audio_minutes": round(total_s / 60, 1), "wall_minutes": round(wall / 60, 1),
        "load_avg_start": float(Path("/proc/loadavg").read_text().split()[0]),
        "rtf": c["rtf"], "wer_stream": round(wer(ref, hyp), 3), "term_recall": f"{f}/{p}", "files": files,
        "caption_latency_from_end_ms": q3(end_lat), "caption_latency_from_start_ms": q3(start_lat),
        "turkish_latency_from_end_ms": q3(tr_end), "turkish_latency_from_start_ms": q3(tr_start),
        "drift_by_quarter": quarters, "oom": c["oom"], "timeouts": c["timeouts"], "cpu_fallbacks": c["cpu_fallbacks"],
        "process_rss_mib": {"start": round(rss0), "end": round(rss_mib()),
                            "peak": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)},
        "resources": {k: v for k, v in res.summary().items()
                      if k in ("cpu_pct", "ram_used_mib", "gpu_util", "gpu_vram_used", "gpu_temp", "bench_rss_mib",
                               "bench_cpu_pct", "llama_rss_mib")},
    }


def to_md(r: dict) -> str:
    g = lambda d: f"{d['p50']} / {d['p95']} / {d['p99']}"  # noqa: E731
    res = r["resources"]
    return "\n".join([
        f"# Whisper uzun çalışma — {r['config']} ({r['model']}, {r['device_used']} {r['compute_type']}) — {r['timestamp']}\n",
        f"- {r['audio_minutes']} dk ses, gerçek zamanlı ({r['wall_minutes']} dk duvar saati) · bölüt ≤{r['max_segment_s']} s · "
        f"sessizlik {r['min_silence_ms']} ms · {r['threads']} iş parçacığı · load avg başlangıç {r['load_avg_start']}",
        f"- RTF **{r['rtf']}** · WER (akış) **{r['wer_stream']}** · terim {r['term_recall']} · OOM {r['oom']} · zaman aşımı {r['timeouts']}\n",
        "| gecikme (ms) p50 / p95 / p99 | bölüt sonundan | bölüt başından |", "|---|---|---|",
        f"| İngilizce altyazı | {g(r['caption_latency_from_end_ms'])} | {g(r['caption_latency_from_start_ms'])} |",
        f"| Türkçe altyazı (uçtan uca) | {g(r['turkish_latency_from_end_ms'])} | {g(r['turkish_latency_from_start_ms'])} |",
        f"\n- zamana göre p95 (TR, bölüt sonundan): {r['drift_by_quarter']}",
        f"- dosya başına WER: {[(x['id'], x['wer'], x['terms']) for x in r['files']]}",
        f"- süreç RSS MiB: {r['process_rss_mib']} · CPU % ort/maks {res.get('cpu_pct', {}).get('mean')}/{res.get('cpu_pct', {}).get('max')} · "
        f"VRAM maks {res.get('gpu_vram_used', {}).get('max')} MiB · GPU °C maks {res.get('gpu_temp', {}).get('max')} · "
        f"llama-server RSS {res.get('llama_rss_mib', {}).get('max')} MiB",
    ]) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="A", choices=list(CONFIGS))
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--max-segment-s", type=float, default=8.0)
    ap.add_argument("--min-silence-ms", type=int, default=500)
    ap.add_argument("--minutes", type=float, default=0, help="cap the audio (0 = all fixtures, ~20 min)")
    args = ap.parse_args()
    r = asyncio.run(run(args))
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = f"{args.config}_seg{args.max_segment_s:g}_sil{args.min_silence_ms}"
    (RESULTS / f"asr_long_{tag}_{stamp}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2))
    (RESULTS / f"asr_long_{tag}_{stamp}.md").write_text(to_md(r))
    print(to_md(r))


if __name__ == "__main__":
    main()
