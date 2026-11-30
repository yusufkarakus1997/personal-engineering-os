"""v0.3.0 speech recognition: segmentation, time mapping, admission, API."""
import base64

import numpy as np
import pytest

from backend import asr as asrmod
from backend.asr import SR, AsrSession, decide_device, energy_vad

pytestmark = pytest.mark.anyio


def tone(seconds, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def silence(seconds):
    return np.zeros(int(seconds * SR), dtype=np.float32)


def pcm16(a: np.ndarray) -> bytes:
    return (np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes()


def session(**kw):
    return AsrSession("t", max_segment_s=kw.get("max_segment_s", 8.0), min_silence_ms=kw.get("min_silence_ms", 500),
                      vad=energy_vad)


def test_energy_vad_finds_speech_regions():
    a = np.concatenate([silence(1), tone(2), silence(1), tone(1), silence(1)])
    regions = energy_vad(a, min_silence_ms=300)
    assert len(regions) == 2
    assert abs(regions[0][0] / SR - 1.0) < 0.05 and abs(regions[0][1] / SR - 3.0) < 0.05


def test_regions_are_released_only_after_trailing_silence_and_mapped_to_video_time():
    s = session()
    s.append(np.concatenate([silence(0.5), tone(1.5)]), media_end=12.0, rate=1.0, paused=False)
    assert s.take_regions() == []  # speech still going on
    s.append(silence(1.0), media_end=13.0, rate=1.0, paused=False)
    regions = s.take_regions()
    assert len(regions) == 1
    audio, ms, me = regions[0]
    assert abs(ms - 10.5) < 0.05 and abs(me - 12.0) < 0.05  # buffer started at 10.0 video time
    assert abs(len(audio) / SR - 1.5) < 0.05


def test_long_speech_is_cut_at_max_segment():
    s = session(max_segment_s=3.0)
    s.append(tone(7.0), media_end=7.0, rate=1.0, paused=False)
    regions = s.take_regions()
    assert len(regions) == 2 and all(abs(len(a) / SR - 3.0) < 0.05 for a, _, _ in regions)
    assert abs(len(s.buf) / SR - 1.0) < 0.05  # the unfinished second stays buffered
    s.append(silence(1.0), media_end=8.0, rate=1.0, paused=False)
    (last,) = s.take_regions()
    assert abs(len(last[0]) / SR - 1.0) < 0.05 and abs(last[1] - 6.0) < 0.05


def test_playback_rate_scales_video_time():
    s = session()
    s.append(np.concatenate([tone(1.0), silence(1.0)]), media_end=20.0, rate=2.0, paused=False)
    (audio, ms, me), = s.take_regions()
    assert abs(ms - 16.0) < 0.1 and abs(me - 18.0) < 0.1  # 2 s of audio covered 4 s of video


def test_seek_resets_buffer_and_paused_audio_is_ignored():
    s = session()
    s.append(tone(1.0), media_end=5.0, rate=1.0, paused=False)
    assert s.append(tone(1.0), media_end=40.0, rate=1.0, paused=False) is True  # jumped 34 s
    assert abs(s.buf_media_start - 39.0) < 0.01 and abs(len(s.buf) / SR - 1.0) < 0.01
    s.append(silence(1.0), media_end=40.0, rate=1.0, paused=True)
    assert abs(len(s.buf) / SR - 1.0) < 0.01 and s.stats["seeks"] == 1


def test_long_silence_is_trimmed():
    s = session()
    s.append(silence(12.0), media_end=12.0, rate=1.0, paused=False)
    assert s.take_regions() == [] and len(s.buf) == SR


def test_dedupe_boundary_echo():
    s = session()
    assert s.dedupe("we create a node") == "we create a node"
    assert s.dedupe("a node and then we run it") == "and then we run it"
    assert s.dedupe("completely new sentence") == "completely new sentence"


async def test_gpu_admission(monkeypatch):
    async def gi(free, temp=60):
        return {"memory_free_mib": free, "temperature_c": temp}

    async def fake(free, temp=60):
        return await gi(free, temp)

    monkeypatch.setattr(asrmod, "gpu_info", lambda: fake(1700))
    assert (await decide_device("auto", "base.en", margin_mib=1024, max_temp=85))[0] == "cuda"
    assert (await decide_device("auto", "small.en", margin_mib=1024, max_temp=85))[0] == "cpu"  # 1700-700 < 1024
    assert (await decide_device("cpu", "base.en", margin_mib=0, max_temp=85))[0] == "cpu"
    monkeypatch.setattr(asrmod, "gpu_info", lambda: fake(5000, temp=90))
    dev, reason = await decide_device("cuda", "base.en", margin_mib=1024, max_temp=85)
    assert dev == "cpu" and "hot" in reason


class FakeEngine:
    available = True

    def __init__(self):
        self.model_name, self.device, self.compute_type, self.admission_reason = "base.en", "cpu", "int8", "test"
        self.calls = 0

    async def ensure(self, name=None, device=None):
        return None

    async def transcribe(self, audio, prompt=None):
        self.calls += 1
        return [{"start": 0.0, "end": len(audio) / SR, "text": f"segment {self.calls}", "avg_logprob": -0.2}]

    def status(self):
        return {"available": True, "loaded": self.model_name}


async def test_asr_api_flow(api):
    svc = api.app.state.asr
    svc.engine = FakeEngine()
    r = (await api.post("/api/asr/sessions", json={"model": "base.en"})).json()
    sid = r["session_id"]
    svc.sessions[sid].vad = energy_vad
    audio = np.concatenate([silence(0.5), tone(1.5), silence(1.0)])
    body = {"seq": 0, "pcm16_b64": base64.b64encode(pcm16(audio)).decode(), "media_time_end": 33.0}
    out = (await api.post(f"/api/asr/sessions/{sid}/chunk", json=body)).json()
    (cue,) = out["cues"]
    assert cue["text"] == "segment 1"
    assert abs(cue["start"] - 30.5) < 0.05 and abs(cue["end"] - 32.0) < 0.05  # 30 ms VAD frames
    st = (await api.get("/api/asr/status")).json()
    assert st["sessions"][sid]["cues"] == 1
    assert (await api.delete(f"/api/asr/sessions/{sid}")).json()["stopped"]
    assert (await api.post(f"/api/asr/sessions/{sid}/chunk", json=body)).status_code == 404


async def test_asr_chunk_validation(api):
    svc = api.app.state.asr
    svc.engine = FakeEngine()
    sid = (await api.post("/api/asr/sessions", json={})).json()["session_id"]
    bad = {"seq": 0, "pcm16_b64": "not base64!!", "media_time_end": 1.0}
    assert (await api.post(f"/api/asr/sessions/{sid}/chunk", json=bad)).status_code == 422
    odd = {"seq": 0, "pcm16_b64": base64.b64encode(b"abc").decode(), "media_time_end": 1.0}
    assert (await api.post(f"/api/asr/sessions/{sid}/chunk", json=odd)).status_code == 422
    assert (await api.post("/api/asr/sessions", json={"model": "large-v3"})).status_code == 422
    big = {"seq": 0, "pcm16_b64": "A" * 1_200_000, "media_time_end": 1.0}
    assert (await api.post(f"/api/asr/sessions/{sid}/chunk", json=big)).status_code == 413


async def test_asr_unavailable_without_faster_whisper(api):
    svc = api.app.state.asr
    svc.engine.available = False
    r = await api.post("/api/asr/sessions", json={})
    assert r.status_code == 503 and r.json()["error"]["code"] == "asr_unavailable"


async def test_engine_keeps_session_model_and_admitted_device(monkeypatch, tmp_path):
    """transcribe() must not reload the default model, and a CPU admission/fallback
    for a 'cuda' request must not cause a reload on every call."""
    from backend.config import Settings
    eng = asrmod.AsrEngine(Settings(db_path=tmp_path / "c", token_path=tmp_path / "t", library_path=tmp_path / "l"))
    eng.available = True
    loads = []

    def fake_load(name, device):
        loads.append((name, device))
        eng.model, eng.model_name, eng.device, eng.compute_type = object(), name, device, "int8"

    async def fake_decide(req, model, **kw):
        return "cpu", "not enough free VRAM"

    monkeypatch.setattr(eng, "_load_sync", fake_load)
    monkeypatch.setattr(eng, "_transcribe_sync", lambda audio, prompt: [])
    monkeypatch.setattr(asrmod, "decide_device", fake_decide)
    await eng.ensure("small.en", "cuda")
    await eng.ensure("small.en", "cuda")
    await eng.transcribe(silence(0.5))
    assert loads == [("small.en", "cpu")]
    await eng.ensure("base.en", "cpu")
    assert loads[-1] == ("base.en", "cpu") and len(loads) == 2


async def test_low_latency_sessions_use_short_segments(api):
    svc = api.app.state.asr
    svc.engine = FakeEngine()
    a = (await api.post("/api/asr/sessions", json={})).json()["session_id"]
    b = (await api.post("/api/asr/sessions", json={"latency": "low"})).json()["session_id"]
    assert (svc.sessions[a].max_segment_s, svc.sessions[a].min_silence_ms) == (8.0, 500)
    assert (svc.sessions[b].max_segment_s, svc.sessions[b].min_silence_ms) == (4.0, 300)
    assert (await api.post("/api/asr/sessions", json={"latency": "instant"})).status_code == 422


async def test_cuda_out_of_memory_falls_back_to_cpu(monkeypatch, tmp_path):
    """A CUDA OOM during transcription reloads the model on the CPU and retries once."""
    from backend.config import Settings
    eng = asrmod.AsrEngine(Settings(db_path=tmp_path / "c", token_path=tmp_path / "t", library_path=tmp_path / "l"))
    eng.available = True
    loads = []

    def fake_load(name, device):
        loads.append(device)
        eng.model, eng.model_name, eng.device, eng.compute_type = object(), name, device, "x"

    def fake_transcribe(audio, prompt):
        if eng.device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        return [{"start": 0.0, "end": 1.0, "text": "ok", "avg_logprob": -0.1}]

    async def gpu_ok(req, model, **kw):
        return "cuda", "enough VRAM"

    monkeypatch.setattr(eng, "_load_sync", fake_load)
    monkeypatch.setattr(eng, "_transcribe_sync", fake_transcribe)
    monkeypatch.setattr(asrmod, "decide_device", gpu_ok)
    await eng.ensure("base.en", "auto")
    out = await eng.transcribe(silence(1.0))
    assert out[0]["text"] == "ok" and loads == ["cuda", "cpu"] and eng.device == "cpu"
    assert eng.counters["oom"] == 1 and eng.counters["cpu_fallbacks"] == 1 and "out-of-memory" in eng.admission_reason
    await eng.transcribe(silence(1.0))  # stays on CPU, no reload loop
    assert loads == ["cuda", "cpu"]
