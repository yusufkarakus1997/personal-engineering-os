#!/usr/bin/env python3
"""Download the open-licensed speech excerpts listed in tests/audio/manifest.json.

For every item:
  * the caption file (human-made, published with the lecture) is downloaded
    (https, archive.org / ocw.mit.edu only, <= 2 MB) and its SHA-256 checked
    against the manifest;
  * the excerpt is snapped to whole caption cues, so the reference transcript
    has no cut words at either edge;
  * ffmpeg reads ONLY that byte range of the video and writes 16 kHz mono
    PCM WAV: tests/audio/fixtures/<id>.wav;
  * tests/audio/fixtures/<id>.json gets the reference text, the cues (relative
    times), license/attribution and the SHA-256 of the WAV.

tests/audio/fixtures/ is gitignored: neither audio nor transcripts are committed.
Downloaded files are treated as untrusted data (parsed as text only).

Usage: python tools/fetch_test_audio.py [--only ID ...] [--force] [--update-checksums]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
AUDIO = ROOT / "tests" / "audio"
FIX = AUDIO / "fixtures"
ALLOWED_HOSTS = ("archive.org", "ocw.mit.edu")
MAX_CAPTION_BYTES = 2 * 1024 * 1024
UA = "ult-test-fixture-fetch/1.0"


def _host_ok(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and any(u.hostname == h or (u.hostname or "").endswith("." + h) for h in ALLOWED_HOSTS)


def fetch_text(url: str) -> bytes:
    if not _host_ok(url):
        raise ValueError(f"refusing to fetch {url}: only https archive.org / ocw.mit.edu")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310 - host allow-listed above
        if not _host_ok(r.geturl()):
            raise ValueError(f"redirected outside the allow-list: {r.geturl()}")
        data = r.read(MAX_CAPTION_BYTES + 1)
    if len(data) > MAX_CAPTION_BYTES:
        raise ValueError(f"caption file too large: {url}")
    return data


_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def _secs(m: re.Match) -> float:
    h = int(m.group(1) or 0)
    return h * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")) / 1000


def clean_caption(text: str) -> str:
    t = re.sub(r"<[^>]{0,200}>", " ", text)           # VTT/HTML tags
    t = re.sub(r"\[[^\]]{0,80}\]|\([A-Z ]{3,40}\)", " ", t)  # [INAUDIBLE], [LAUGHTER], (APPLAUSE)
    t = re.sub(r"(^|\s)(>>|-)\s*", " ", t)
    t = re.sub(r"\b[A-Z][A-Z .'-]{1,40}:\s", " ", t)  # speaker labels: "PROFESSOR:", "ANA BELL:"
    return re.sub(r"\s+", " ", t).strip()


def parse_captions(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->", 1)
                ma, mb = _TIME.search(a), _TIME.search(b)
                if not (ma and mb):
                    break
                body = clean_caption(" ".join(lines[i + 1:]))
                if body:
                    cues.append({"start": _secs(ma), "end": _secs(mb), "text": body})
                break
    cues.sort(key=lambda c: c["start"])
    return cues


def excerpt(cues: list[dict], start: float, duration: float) -> tuple[float, float, list[dict]]:
    """Whole cues inside [start, start+duration] (±0.05 s)."""
    end = start + duration
    inside = [c for c in cues if c["start"] >= start - 0.05 and c["end"] <= end + 0.05]
    if not inside:
        raise ValueError("no caption cue inside the excerpt window")
    s, e = inside[0]["start"], inside[-1]["end"]
    rel = [{"start": round(c["start"] - s, 3), "end": round(c["end"] - s, 3), "text": c["text"]} for c in inside]
    return s, e, rel


def cut_audio(url: str, start: float, duration: float, out: Path) -> None:
    if not _host_ok(url):
        raise ValueError(f"refusing media URL {url}")
    tmp = out.with_suffix(".part.wav")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-protocol_whitelist", "https,tls,tcp,http,crypto",
           "-user_agent", UA, "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", url,
           "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-map_metadata", "-1", "-fflags", "+bitexact",
           "-flags:a", "+bitexact", str(tmp)]
    subprocess.run(cmd, check=True, timeout=600)
    tmp.replace(out)


def sha256(path_or_bytes) -> str:
    h = hashlib.sha256()
    if isinstance(path_or_bytes, (bytes, bytearray)):
        h.update(path_or_bytes)
    else:
        with open(path_or_bytes, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--force", action="store_true", help="download again even if the fixture exists")
    ap.add_argument("--update-checksums", action="store_true", help="store caption SHA-256 values in the manifest")
    args = ap.parse_args()
    mpath = AUDIO / "manifest.json"
    manifest = json.loads(mpath.read_text())
    FIX.mkdir(parents=True, exist_ok=True)
    changed, failures = False, 0
    for it in manifest["items"]:
        if args.only and it["id"] not in args.only:
            continue
        wav, meta = FIX / f"{it['id']}.wav", FIX / f"{it['id']}.json"
        if wav.exists() and meta.exists() and not args.force:
            print(f"= {it['id']}: present")
            continue
        try:
            raw = fetch_text(it["captions_url"])
            digest = sha256(raw)
            if it.get("captions_sha256") and it["captions_sha256"] != digest:
                raise ValueError("caption file changed upstream (SHA-256 mismatch); check the excerpt and "
                                 "re-run with --update-checksums")
            if args.update_checksums and it.get("captions_sha256") != digest:
                it["captions_sha256"] = digest
                changed = True
            cues = parse_captions(raw)
            s, e, rel = excerpt(cues, it["start"], it["duration"])
            cut_audio(it["media_url"], s, e - s, wav)
            meta.write_text(json.dumps({
                "id": it["id"], "topic": it["topic"], "title": it["title"], "speaker": it["speaker"],
                "license": it["license"], "attribution": it["attribution"], "source": it["media_url"],
                "excerpt_start_s": round(s, 3), "duration_s": round(e - s, 3),
                "reference": " ".join(c["text"] for c in rel), "cues": rel,
                "audio_sha256": sha256(wav), "captions_sha256": digest,
            }, ensure_ascii=False, indent=1))
            print(f"+ {it['id']}: {e - s:.1f} s, {len(rel)} cues")
        except Exception as ex:  # noqa: BLE001 - report and continue with the next item
            failures += 1
            print(f"! {it['id']}: {ex}", file=sys.stderr)
    if changed:
        mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        print("manifest checksums updated")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
