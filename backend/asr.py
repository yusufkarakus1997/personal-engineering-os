"""Local speech recognition (v0.3.0): faster-whisper on CPU or GPU.

Used only when the user explicitly starts "Whisper" for a tab whose video has
no accessible captions. Audio arrives as 16 kHz mono PCM chunks (captured by
the extension from the tab, never the microphone) and is segmented with VAD;
each finished speech region is transcribed and mapped to *video* time.

Resource rules
* Device "auto": GPU only if (free VRAM - model need) >= safety margin and the
  GPU is not hot; otherwise CPU INT8 with a configurable thread count.
* CUDA out-of-memory → model is unloaded and reloaded on CPU (counted).
* Models are loaded from models/whisper only (local_files_only): nothing is
  ever downloaded at runtime.
* faster-whisper is an optional dependency (requirements-asr.txt); without it
  the endpoints answer 503 asr_unavailable.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .gpu import gpu_info

log = logging.getLogger("ult.asr")

SR = 16000
# Approximate extra VRAM per model (measured: base.en int8 GPU ≈ +254 MiB).
GPU_NEED_MIB = {"tiny.en": 200, "base.en": 300, "small.en": 700, "medium.en": 1800}
# Technical vocabulary nudges Whisper towards the right spelling of terms.
DEFAULT_PROMPT = ("ROS 2, rclpy, rclcpp, colcon, node, topic, publisher, subscriber, launch file, URDF, Gazebo, RViz, "
                  "PID controller, transfer function, kinematics, inverse kinematics, Jacobian, SLAM, LiDAR, IMU, "
                  "odometry, Kalman filter, Python, C++, NumPy, OpenCV, neural network, reinforcement learning.")


class AsrUnavailable(Exception):
    code = "asr_unavailable"


def _import_fw():
    try:
        from faster_whisper import WhisperModel  # noqa: F401
        from faster_whisper.vad import VadOptions, get_speech_timestamps  # noqa: F401
        return True
    except Exception:  # noqa: BLE001 - optional dependency
        return False


def model_path(models_dir: Path, name: str) -> Path | None:
    snaps = sorted((models_dir / f"models--Systran--faster-whisper-{name}" / "snapshots").glob("*"))
    for s in snaps:
        if (s / "model.bin").exists():
            return s
    return None


def installed_models(models_dir: Path) -> list[str]:
    out = []
    for d in sorted(models_dir.glob("models--Systran--faster-whisper-*")):
        name = d.name.replace("models--Systran--faster-whisper-", "")
        if model_path(models_dir, name):
            out.append(name)
    return out


# --------------------------------------------------------------- admission
async def decide_device(requested: str, model: str, *, margin_mib: int, max_temp: int) -> tuple[str, str]:
    """GPU admission control. Returns (device, reason)."""
    if requested == "cpu":
        return "cpu", "requested cpu"
    g = await gpu_info()
    if not g:
        return "cpu", "no GPU information (nvidia-smi)"
    need = GPU_NEED_MIB.get(model, 1000)
    free = g["memory_free_mib"]
    if g.get("temperature_c", 0) >= max_temp:
        return "cpu", f"GPU hot ({g['temperature_c']} °C ≥ {max_temp})"
    if free - need < margin_mib:
        reason = f"not enough free VRAM ({free} MiB free, model needs ~{need} + margin {margin_mib})"
        if requested == "cuda":
            return "cpu", "requested cuda but " + reason
        return "cpu", reason
    return "cuda", f"{free} MiB free ≥ {need} + {margin_mib} margin"


# ------------------------------------------------------------------ engine
class AsrEngine:
    """One loaded Whisper model; transcriptions run one at a time in a thread."""

    def __init__(self, settings):
        self.s = settings
        self.available = _import_fw()
        self.model = None
        self.model_name: str | None = None
        self.device: str | None = None
        self.compute_type: str | None = None
        self.admission_reason = ""
        self.requested: str | None = None  # device asked for (may differ from the one admitted)
        self.lock = asyncio.Lock()
        self._tlock = threading.Lock()
        self.counters = {"loads": 0, "oom": 0, "cpu_fallbacks": 0, "timeouts": 0, "errors": 0,
                         "audio_s": 0.0, "compute_s": 0.0, "regions": 0}

    def status(self) -> dict:
        c = dict(self.counters)
        c["rtf"] = round(c["compute_s"] / c["audio_s"], 3) if c["audio_s"] else None
        return {"available": self.available, "installed_models": installed_models(Path(self.s.asr_models_dir)),
                "loaded": self.model_name, "device": self.device, "compute_type": self.compute_type,
                "admission": self.admission_reason, "cpu_threads": self.s.asr_cpu_threads, "counters": c}

    def _load_sync(self, name: str, device: str) -> None:
        from faster_whisper import WhisperModel
        path = model_path(Path(self.s.asr_models_dir), name)
        if path is None:
            raise AsrUnavailable(f"model {name} is not installed in {self.s.asr_models_dir}")
        ct = self.s.asr_compute_cpu if device == "cpu" else self.s.asr_compute_gpu
        self.model = WhisperModel(str(path), device=device, compute_type=ct, cpu_threads=self.s.asr_cpu_threads,
                                  num_workers=1, local_files_only=True)
        self.model_name, self.device, self.compute_type = name, device, ct
        self.counters["loads"] += 1
        log.info("whisper %s loaded on %s (%s, %d threads)", name, device, ct, self.s.asr_cpu_threads)

    async def ensure(self, name: str | None = None, device: str | None = None) -> None:
        if not self.available:
            raise AsrUnavailable("faster-whisper is not installed (./install.sh --asr)")
        name = name or self.s.asr_model
        req = device or self.s.asr_device
        async with self.lock:
            if self.model is not None and self.model_name == name and req in ("auto", self.device, self.requested):
                return  # same request again: keep the admitted device (no reload loop after a CPU fallback)
            dev, reason = await decide_device(req, name, margin_mib=self.s.asr_vram_margin_mib,
                                              max_temp=self.s.notes_max_gpu_temp)
            self.admission_reason = reason
            self.model = None
            await asyncio.to_thread(self._load_sync, name, dev)
            self.requested = req

    def _transcribe_sync(self, audio: np.ndarray, prompt: str | None) -> list[dict]:
        segs, _info = self.model.transcribe(
            audio, language="en", beam_size=self.s.asr_beam_size, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=prompt or None, without_timestamps=False)
        out = []
        for sg in segs:
            text = (sg.text or "").strip()
            if text and sg.no_speech_prob < 0.8:
                out.append({"start": float(sg.start), "end": float(sg.end), "text": text,
                            "avg_logprob": round(float(sg.avg_logprob), 3)})
        return out

    async def transcribe(self, audio: np.ndarray, prompt: str | None = None) -> list[dict]:
        """Transcribe one speech region (float32, 16 kHz). Handles OOM by falling back to CPU."""
        if self.model is None:  # keep whatever the session asked for; load defaults only if nothing is loaded
            await self.ensure()
        async with self.lock:
            t0 = time.perf_counter()
            try:
                out = await asyncio.wait_for(asyncio.to_thread(self._transcribe_sync, audio, prompt),
                                             timeout=self.s.asr_timeout_s)
            except asyncio.TimeoutError:
                self.counters["timeouts"] += 1
                raise
            except RuntimeError as e:
                if "out of memory" not in str(e).lower() or self.device != "cuda":
                    self.counters["errors"] += 1
                    raise
                self.counters["oom"] += 1
                self.counters["cpu_fallbacks"] += 1
                log.warning("whisper CUDA OOM: reloading %s on CPU", self.model_name)
                self.model = None
                await asyncio.to_thread(self._load_sync, self.model_name, "cpu")
                self.admission_reason = "fell back to CPU after CUDA out-of-memory"
                out = await asyncio.to_thread(self._transcribe_sync, audio, prompt)
            self.counters["compute_s"] += time.perf_counter() - t0
            self.counters["audio_s"] += len(audio) / SR
            self.counters["regions"] += 1
            return out


# ---------------------------------------------------------------- sessions
def energy_vad(audio: np.ndarray, *, min_silence_ms: int, threshold: float = 0.01) -> list[tuple[int, int]]:
    """Fallback VAD (tests / no ONNX): 30 ms frames above an RMS threshold."""
    frame = int(0.03 * SR)
    n = len(audio) // frame
    if n == 0:
        return []
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    speech = rms > threshold
    regions, start, gap = [], None, 0
    min_gap = max(1, int(min_silence_ms / 30))
    for i, sp in enumerate(speech):
        if sp:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= min_gap:
                regions.append((start * frame, (i - gap + 1) * frame))
                start, gap = None, 0
    if start is not None:
        regions.append((start * frame, n * frame))
    return regions


def silero_vad(audio: np.ndarray, *, min_silence_ms: int) -> list[tuple[int, int]]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=min_silence_ms, speech_pad_ms=150))
    return [(t["start"], t["end"]) for t in ts]


@dataclass
class AsrSession:
    id: str
    max_segment_s: float
    min_silence_ms: int
    vad: object = None
    buf: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.float32))
    buf_media_start: float | None = None
    rate: float = 1.0
    last_media_end: float | None = None
    last_text: str = ""
    created: float = field(default_factory=time.time)
    stats: dict = field(default_factory=lambda: {"chunks": 0, "seeks": 0, "regions": 0, "cues": 0, "audio_s": 0.0})

    def append(self, pcm: np.ndarray, media_end: float, rate: float, paused: bool) -> bool:
        """Add audio. Returns True when a seek/discontinuity reset the buffer."""
        self.stats["chunks"] += 1
        dur = len(pcm) / SR
        self.stats["audio_s"] += dur
        reset = False
        if self.last_media_end is not None and not paused:
            expected = self.last_media_end + dur * self.rate
            if abs(media_end - expected) > max(1.5, 0.5 * dur):
                reset = True  # seek or lesson change: old audio must not map to the new position
                self.stats["seeks"] += 1
                self.buf = np.zeros(0, dtype=np.float32)
        self.rate = rate if rate > 0 else 1.0
        self.last_media_end = media_end
        if paused:
            return reset  # paused video: silence, nothing to transcribe
        self.buf = np.concatenate([self.buf, pcm])
        self.buf_media_start = media_end - len(self.buf) / SR * self.rate
        return reset

    def take_regions(self, *, final: bool = False) -> list[tuple[np.ndarray, float, float]]:
        """Speech regions that are finished (followed by silence) or too long.
        Returns [(audio, media_start, media_end)] and drops them from the buffer."""
        if not len(self.buf):
            return []
        regions = (self.vad or energy_vad)(self.buf, min_silence_ms=self.min_silence_ms)
        out, cut = [], 0
        tail_silence = int(self.min_silence_ms / 1000 * SR)
        max_len = int(self.max_segment_s * SR)
        for a, b in regions:
            finished = b + tail_silence <= len(self.buf)
            if not (finished or (b - a) >= max_len or final):
                break
            # Very long speech without a pause: cut it into max_segment pieces now
            # (keep the unfinished remainder for the next chunk).
            while a < b:
                end = b if (finished or final) and b - a <= max_len else a + max_len
                if end > b or (not (finished or final) and end == b):
                    break
                ms = self.buf_media_start + a / SR * self.rate
                me = self.buf_media_start + end / SR * self.rate
                out.append((self.buf[a:end].copy(), ms, me))
                cut = end
                a = end
            if not (finished or final):
                break
        if cut:
            self.buf = self.buf[cut:]
            self.buf_media_start += cut / SR * self.rate
        elif not regions and len(self.buf) > 10 * SR:
            keep = SR  # long silence: keep the last second only
            self.buf_media_start += (len(self.buf) - keep) / SR * self.rate
            self.buf = self.buf[-keep:]
        self.stats["regions"] += len(out)
        return out

    def dedupe(self, text: str) -> str:
        """Drop a repeated prefix that overlaps the previous cue (boundary echo)."""
        prev = self.last_text.lower().split()
        words = text.split()
        for k in range(min(len(prev), len(words), 6), 0, -1):
            if [w.lower() for w in words[:k]] == prev[-k:]:
                words = words[k:]
                break
        out = " ".join(words)
        if out:
            self.last_text = out
        return out


class AsrService:
    def __init__(self, settings):
        self.s = settings
        self.engine = AsrEngine(settings)
        self.sessions: dict[str, AsrSession] = {}

    LOW_LATENCY = (4.0, 300)  # max segment s, min silence ms (benchmarks/asr_long.py)

    def create_session(self, latency: str = "balanced") -> AsrSession:
        vad = silero_vad if self.engine.available else energy_vad
        sid = uuid.uuid4().hex[:16]
        seg, sil = self.LOW_LATENCY if latency == "low" else (self.s.asr_max_segment_s, self.s.asr_min_silence_ms)
        sess = AsrSession(sid, seg, sil, vad=vad)
        self.sessions[sid] = sess
        # forget sessions idle > 1 h
        for k, v in list(self.sessions.items()):
            if time.time() - v.created > 3600 and k != sid:
                del self.sessions[k]
        return sess

    async def process(self, sess: AsrSession, pcm16: bytes, *, media_end: float, rate: float, paused: bool,
                      final: bool = False) -> dict:
        pcm = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        reset = sess.append(pcm, media_end, rate, paused)
        cues = []
        for audio, ms, me in sess.take_regions(final=final):
            if len(audio) < int(0.25 * SR):
                continue
            prompt = DEFAULT_PROMPT if self.s.asr_prompt is None else (self.s.asr_prompt or None)
            segs = await self.engine.transcribe(audio, prompt)
            span = len(audio) / SR
            for sg in segs:
                text = sess.dedupe(sg["text"])
                if not text:
                    continue
                st = ms + min(sg["start"], span) * sess.rate
                en = ms + min(sg["end"], span) * sess.rate
                cues.append({"start": round(st, 2), "end": round(max(en, st + 0.5), 2), "text": text})
        sess.stats["cues"] += len(cues)
        return {"cues": cues, "seek_reset": reset, "buffered_s": round(len(sess.buf) / SR, 2)}
