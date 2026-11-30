#!/usr/bin/env python3
"""v0.3.0: Whisper configurations on real speech (A/B/C), all measured.

Configs (run with --configs A B C):
  A  qwen3:8b on GPU (Ollama) + Whisper base.en  CPU INT8
  B  qwen3:8b on GPU (Ollama) + Whisper small.en CPU INT8
  C  qwen3:8b on GPU (Ollama) + Whisper base.en  GPU int8_float16 (if admission allows)

Per test file (tests/audio/manifest.json + tests/audio/fixtures/):
  * offline: real-time factor (RTF), word error rate (WER), technical-term recall
  * streaming simulation in REAL time pacing: 2 s chunks arrive when they would
    be captured; processing happens in arrival order. Measured:
      - time to first caption (from playback start)
      - caption latency  = emission time - end of the spoken segment
      - Turkish latency  = caption latency + qwen3 translation (live priority)
  * resources during the config: CPU, RAM, GPU util, VRAM, temperature
  * OOM / timeout counters

Output: benchmarks/results/asr_<ts>.{json,md}
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import tempfile
import time
import wave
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
from benchmarks.resources import ResourceSampler, pct  # noqa: E402

AUDIO = ROOT / "tests" / "audio"
RESULTS = ROOT / "benchmarks" / "results"
CONFIGS = {
    "A": {"model": "base.en", "device": "cpu"},
    "B": {"model": "small.en", "device": "cpu"},
    "C": {"model": "base.en", "device": "cuda"},
}


def load_audio(path: Path) -> np.ndarray:
    """16 kHz mono PCM16 WAV written by tools/fetch_test_audio.py."""
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def load_items(only=None) -> list[dict]:
    manifest = json.loads((AUDIO / "manifest.json").read_text())
    items = []
    for x in manifest["items"]:
        wav, meta = AUDIO / "fixtures" / f"{x['id']}.wav", AUDIO / "fixtures" / f"{x['id']}.json"
        if wav.exists() and meta.exists() and (not only or x["id"] in only):
            items.append({**x, **json.loads(meta.read_text()), "wav": wav})
    return items


_NUM = {"0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five", "6": "six",
        "7": "seven", "8": "eight", "9": "nine", "10": "ten"}


def norm_words(text: str) -> list[str]:
    t = text.lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return [_NUM.get(w, w) for w in t.split() if w not in ("'",)]


def wer(ref: str, hyp: str) -> float:
    r, h = norm_words(ref), norm_words(hyp)
    if not r:
        return 0.0 if not h else 1.0
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)] / len(r)


def term_recall(terms: list[str], ref: str, hyp: str) -> tuple[int, int]:
    """(terms found in hypothesis, terms present in reference) — case-insensitive phrases."""
    rn, hn = " ".join(norm_words(ref)), " ".join(norm_words(hyp))
    present = [t for t in terms if " ".join(norm_words(t)) in rn]
    found = [t for t in present if " ".join(norm_words(t)) in hn]
    return len(found), len(present)


async def run_config(name: str, cfg: dict, items: list[dict], args, translator: Translator) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="ult-asr-"))
    s = Settings(db_path=tmp / "c", token_path=tmp / "t", library_path=tmp / "l", asr_model=cfg["model"],
                 asr_device=cfg["device"], asr_cpu_threads=args.threads)
    eng = AsrEngine(s)
    t_load = time.perf_counter()
    await eng.ensure(cfg["model"], cfg["device"])
    load_s = time.perf_counter() - t_load
    rep = {"config": name, **cfg, "device_used": eng.device, "compute_type": eng.compute_type,
           "admission": eng.admission_reason, "load_s": round(load_s, 2), "threads": args.threads, "files": []}
    prompt = None if args.no_prompt else DEFAULT_PROMPT
    rep["prompt"] = "technical" if prompt else "none"
    cap_lat, tr_lat, firsts = [], [], []
    with ResourceSampler(0.5, {"llama": "llama-server", "bench": "asr_benchmark.py"}) as res:
        for it in items:
            audio = load_audio(it["wav"])
            dur = len(audio) / SR
            # ---- offline (whole excerpt, VAD regions like the live path)
            t0 = time.perf_counter()
            segs = await eng.transcribe(audio, prompt)
            off_s = time.perf_counter() - t0
            hyp_off = " ".join(x["text"] for x in segs)
            # ---- streaming, REAL-TIME pacing (first --stream-s seconds): 2 s chunks are
            # handed over when they would have been captured; Turkish translation runs
            # concurrently on Ollama (as in the extension), so ASR is not blocked by it.
            sess = AsrSession("bench", max_segment_s=s.asr_max_segment_s, min_silence_ms=s.asr_min_silence_ms,
                              vad=silero_vad)
            chunk = int(2.0 * SR)
            stream_audio = audio[: int(min(dur, args.stream_s) * SR)]
            t_start = time.perf_counter()
            stream_text, first, pending = [], None, []

            async def translate_timed(text: str, lat_s: float) -> None:
                tq = time.perf_counter()
                await translator.translate(text, priority="live")
                tr_lat.append((lat_s + time.perf_counter() - tq) * 1000)

            for i in range(0, len(stream_audio), chunk):
                arrive = (i + chunk) / SR  # audio time at which this chunk is available
                wait = arrive - (time.perf_counter() - t_start)
                if wait > 0:
                    await asyncio.sleep(wait)
                sess.append(stream_audio[i:i + chunk], media_end=min(arrive, len(stream_audio) / SR), rate=1.0, paused=False)
                final = i + chunk >= len(stream_audio)
                for reg, ms, me in sess.take_regions(final=final):
                    if len(reg) < int(0.25 * SR):
                        continue  # same rule as AsrService.process
                    out = await eng.transcribe(reg, prompt)
                    emitted = time.perf_counter() - t_start
                    for sg in out:
                        text = sess.dedupe(sg["text"])
                        if not text:
                            continue
                        stream_text.append(text)
                        lat = emitted - me
                        cap_lat.append(lat * 1000)
                        if first is None:
                            first = emitted
                        pending.append(asyncio.create_task(translate_timed(text, lat)))
            await asyncio.gather(*pending)
            if first is not None:
                firsts.append(first)
            ref = it["reference"]
            ref_stream = " ".join(c["text"] for c in it["cues"] if c["end"] <= len(stream_audio) / SR + 0.05)
            hyp_stream = " ".join(stream_text)
            f_off, p_off = term_recall(it.get("terms", []), ref, hyp_off)
            f_st, p_st = term_recall(it.get("terms", []), ref_stream, hyp_stream)
            rep["files"].append({
                "id": it["id"], "topic": it["topic"], "seconds": round(dur, 1),
                "rtf_offline": round(off_s / dur, 3),
                "wer_offline": round(wer(ref, hyp_off), 3), "wer_stream": round(wer(ref_stream, hyp_stream), 3),
                "stream_s": round(len(stream_audio) / SR, 1),
                "terms_offline": f"{f_off}/{p_off}", "terms_stream": f"{f_st}/{p_st}",
                "first_caption_s": round(first, 2) if first is not None else None,
                "hyp_offline_head": hyp_off[:220],
            })
            print(f"  [{name}] {it['id']}: RTF {rep['files'][-1]['rtf_offline']} WER {rep['files'][-1]['wer_offline']} "
                  f"terms {f_off}/{p_off} first {rep['files'][-1]['first_caption_s']} s", flush=True)
    c = eng.status()["counters"]
    rep["caption_latency_ms"] = {"p50": pct(cap_lat, .5), "p95": pct(cap_lat, .95), "p99": pct(cap_lat, .99), "n": len(cap_lat)}
    rep["turkish_latency_ms"] = {"p50": pct(tr_lat, .5), "p95": pct(tr_lat, .95), "p99": pct(tr_lat, .99), "n": len(tr_lat)}
    rep["first_caption_s"] = {"p50": pct(firsts, .5), "max": max(firsts) if firsts else None}
    all_audio = sum(f["seconds"] for f in rep["files"])
    rep["rtf_mean"] = round(sum(f["rtf_offline"] * f["seconds"] for f in rep["files"]) / all_audio, 3)
    rep["wer_mean"] = round(sum(f["wer_offline"] * f["seconds"] for f in rep["files"]) / all_audio, 3)
    st_audio = sum(f["stream_s"] for f in rep["files"])
    rep["wer_stream_mean"] = round(sum(f["wer_stream"] * f["stream_s"] for f in rep["files"]) / st_audio, 3)
    terms = [f["terms_offline"].split("/") for f in rep["files"]]
    found, present = sum(int(a) for a, _ in terms), sum(int(b) for _, b in terms)
    rep["term_recall"] = f"{found}/{present}" + (f" ({100 * found / present:.0f}%)" if present else "")
    rep["oom"], rep["timeouts"], rep["cpu_fallbacks"] = c["oom"], c["timeouts"], c["cpu_fallbacks"]
    rep["resources"] = {k: v for k, v in res.summary().items()
                        if k in ("cpu_pct", "ram_used_mib", "gpu_util", "gpu_vram_used", "gpu_vram_free", "gpu_temp", "bench_rss_mib")}
    return rep


async def main_async(args) -> dict:
    items = load_items(args.only)
    if not items:
        raise SystemExit("no fixtures: run python tools/fetch_test_audio.py first")
    tmp = Path(tempfile.mkdtemp(prefix="ult-asrtr-"))
    s = Settings(db_path=tmp / "c", token_path=tmp / "t", library_path=tmp / "l")
    client = OllamaClient(s)
    translator = Translator(s, client, TranslationCache(s.db_path, 0), Glossary(s.glossary_path))
    print("warm-up:", await translator.warmup(), flush=True)
    report = {"timestamp": datetime.now().isoformat(timespec="seconds"),
              "load_avg": float(Path("/proc/loadavg").read_text().split()[0]),
              "files": [x["id"] for x in items], "configs": []}
    for name in args.configs:
        print(f"config {name}: {CONFIGS[name]}", flush=True)
        report["configs"].append(await run_config(name, CONFIGS[name], items, args, translator))
    await client.aclose()
    return report


def to_md(r: dict) -> str:
    L = [f"# Whisper benchmark — {r['timestamp']}\n",
         f"- files: {', '.join(r['files'])} · load average at start {r['load_avg']}\n",
         "| config | model | device | RTF | WER offline | WER live (stream) | term recall | first caption | caption latency p50/p95/p99 ms | Turkish latency p50/p95/p99 ms | CPU % | VRAM max MiB | GPU °C max | OOM | timeouts |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in r["configs"]:
        cl, tl, res = c["caption_latency_ms"], c["turkish_latency_ms"], c["resources"]
        L.append(f"| {c['config']} | {c['model']} | {c['device_used']} ({c['compute_type']}) | {c['rtf_mean']} | {c['wer_mean']} | {c['wer_stream_mean']} | "
                 f"{c['term_recall']} | {c['first_caption_s']['p50']} s | {cl['p50']}/{cl['p95']}/{cl['p99']} | "
                 f"{tl['p50']}/{tl['p95']}/{tl['p99']} | {res.get('cpu_pct', {}).get('mean')} | "
                 f"{res.get('gpu_vram_used', {}).get('max')} | {res.get('gpu_temp', {}).get('max')} | {c['oom']} | {c['timeouts']} |")
    L.append("\n## Per file\n")
    for c in r["configs"]:
        L.append(f"### {c['config']} ({c['model']}, {c['device_used']}) — admission: {c['admission']}\n")
        L.append("| file | topic | s | RTF | WER offline | WER stream (first s) | terms offline | terms stream | first caption s |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for f in c["files"]:
            L.append(f"| {f['id']} | {f['topic']} | {f['seconds']} | {f['rtf_offline']} | {f['wer_offline']} | {f['wer_stream']} ({f['stream_s']}) | "
                     f"{f['terms_offline']} | {f['terms_stream']} | {f['first_caption_s']} |")
        L.append("")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=["A", "B", "C"])
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--no-prompt", action="store_true", help="no technical vocabulary prompt")
    ap.add_argument("--stream-s", type=float, default=75.0, help="seconds per file streamed in real time")
    args = ap.parse_args()
    r = asyncio.run(main_async(args))
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (RESULTS / f"asr_{stamp}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2))
    (RESULTS / f"asr_{stamp}.md").write_text(to_md(r))
    print(to_md(r))


if __name__ == "__main__":
    main()
