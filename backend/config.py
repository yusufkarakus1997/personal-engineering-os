"""Runtime configuration.

Every setting can be overridden with an environment variable named
``ULT_<FIELD_NAME_IN_UPPERCASE>`` (e.g. ``ULT_NUM_CTX=8192``). ``start.sh`` also
reads an optional ``.env`` file in the project root.

Safety invariants enforced here (not just documented):
* the API only binds to a loopback address;
* Ollama must be on a loopback address unless ``ULT_ALLOW_REMOTE_OLLAMA=1``
  is set explicitly, so subtitles never leave the machine by accident.
"""
from __future__ import annotations

import ipaddress
import os
import secrets
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

# Stable ID of the unpacked extension. It is derived from the public "key" in
# extension/manifest.json, so it is identical on every machine that loads it.
EXTENSION_ID = "ihpcmmiloihbbhbkokieeilgidibnmfh"

LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}


def _is_loopback(host: str) -> bool:
    host = host.strip("[]")
    if host in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseModel):
    model_config = {"extra": "forbid"}

    # --- HTTP server -------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = Field(17841, ge=1024, le=65535)
    allowed_origins: list[str] = Field(
        default_factory=lambda: [f"chrome-extension://{EXTENSION_ID}"]
    )
    # Host headers accepted (DNS-rebinding protection). Filled from host/port
    # when left empty.
    allowed_hosts: list[str] = Field(default_factory=list)
    max_body_bytes: int = Field(64 * 1024, ge=1024)
    max_glossary_body_bytes: int = Field(1024 * 1024, ge=1024)

    # --- Ollama / model ------------------------------------------------------
    ollama_url: str = "http://127.0.0.1:11434"
    allow_remote_ollama: bool = False
    model: str = "qwen3:8b"
    num_ctx: int = Field(4096, ge=1024, le=40960)
    temperature: float = Field(0.1, ge=0.0, le=1.5)
    top_p: float = Field(0.9, gt=0.0, le=1.0)
    top_k: int = Field(20, ge=1, le=200)
    seed: int = 42
    num_predict_max: int = Field(512, ge=32, le=4096)
    keep_alive: str = "30m"
    connect_timeout_s: float = Field(3.0, gt=0)
    request_timeout_s: float = Field(30.0, gt=0)
    # Total time budget for one model call including retries.
    request_deadline_s: float = Field(60.0, gt=0)
    max_retries: int = Field(2, ge=0, le=6)
    retry_base_delay_s: float = Field(0.4, ge=0)
    max_concurrency: int = Field(1, ge=1, le=8)
    warmup_on_start: bool = True

    # --- Translation -------------------------------------------------------
    max_text_chars: int = Field(1000, ge=50, le=10000)
    max_context_items: int = Field(6, ge=0, le=20)
    max_context_chars: int = Field(400, ge=20, le=4000)
    max_batch_items: int = Field(48, ge=1, le=200)
    batch_chunk_size: int = Field(8, ge=1, le=40)
    max_glossary_terms_in_prompt: int = Field(24, ge=0, le=200)

    # --- Storage -----------------------------------------------------------
    db_path: Path = DATA_DIR / "cache.sqlite3"
    glossary_path: Path = DATA_DIR / "glossary.json"
    token_path: Path = DATA_DIR / "api_token"
    memory_cache_size: int = Field(5000, ge=0, le=1_000_000)
    cache_max_entries: int = Field(200_000, ge=0, le=50_000_000)  # 0 = unlimited
    library_path: Path = DATA_DIR / "library.sqlite3"
    max_session_body_bytes: int = Field(512 * 1024, ge=1024)
    notes_idle_s: float = Field(20.0, ge=0)  # live translation must be idle this long
    notes_max_gpu_temp: int = Field(85, ge=50, le=100)
    notes_poll_s: float = Field(1.0, gt=0, le=30)  # how often a waiting job re-checks
    notes_retries: int = Field(3, ge=0, le=10)  # model errors per call before the job fails (checkpoint kept)
    notes_retry_base_s: float = Field(5.0, ge=0)  # backoff 5 s, 15 s, 45 s
    auto_notes_min_segments: int = Field(8, ge=1)  # lesson-end auto notes need at least this much transcript
    chrome_path: str | None = None  # for PDF export (default: google-chrome on PATH)

    # --- Speech recognition (v0.3.0, optional) ----------------------------
    asr_model: str = Field("base.en", pattern=r"^[a-z0-9.\-]+$")
    asr_device: str = Field("auto", pattern=r"^(auto|cpu|cuda)$")
    asr_cpu_threads: int = Field(4, ge=1, le=64)  # keep CPU free for other workloads
    asr_compute_cpu: str = "int8"
    asr_compute_gpu: str = "int8_float16"
    asr_models_dir: Path = PROJECT_ROOT / "models" / "whisper"
    asr_vram_margin_mib: int = Field(1024, ge=0, le=8192)
    asr_max_segment_s: float = Field(8.0, ge=2.0, le=30.0)
    asr_min_silence_ms: int = Field(500, ge=100, le=3000)
    asr_beam_size: int = Field(1, ge=1, le=5)
    asr_timeout_s: float = Field(60.0, gt=0)
    asr_prompt: str | None = None  # None = built-in technical vocabulary prompt, "" = none
    max_asr_body_bytes: int = Field(1024 * 1024, ge=1024)
    max_document_body_bytes: int = Field(4 * 1024 * 1024 + 65536, ge=1024)  # v0.6: documents (PDF as base64)
    # --- Engineering OS (v1.1+) ---------------------------------------------
    os_db_path: Path | None = None  # None = next to library_path: engineering_os.sqlite3
    compute_slots: int = Field(1, ge=1, le=4)  # parallel sandboxed computations (CPU)
    compute_mem_mib: int = Field(2048, ge=256, le=16384)  # address-space limit per compute worker
    compute_timeout_s: float = Field(20.0, gt=0, le=600)
    max_import_body_bytes: int = Field(8 * 1024 * 1024, ge=1024)  # module imports, transcripts, papers
    os_network_adapters: bool = True
    # v2.0.1 scheduling of OS model calls around live captions (see backend/core/llm.py)
    llm_aging_preemptions: int = Field(3, ge=1, le=100)  # preemptions before a job gets protected slices
    llm_aging_s: float = Field(8.0, ge=0, le=600)  # or seconds since the job started
    llm_protected_tokens: int = Field(24, ge=0, le=400)  # max tokens of a protected (non-preemptible) slice; 0 = never
    llm_max_total_s: float = Field(300.0, ge=10, le=3600)
    allow_unisolated_user_code: bool = False  # v2.0.1: never run user code without verified kernel isolation unless set  # master switch; adapters are still OFF until enabled in the Studio
    ros_setup: Path = Path("/opt/ros/jazzy/setup.bash")
    sim_workspace: Path = PROJECT_ROOT / "sim_ws"  # isolated ROS 2 workspace (never a robot workspace)
    log_file: Path | None = None  # rotating log (start.sh sets logs/backend.log)
    log_max_bytes: int = Field(5 * 1024 * 1024, ge=64 * 1024)
    log_backups: int = Field(3, ge=1, le=20)

    @field_validator("host")
    @classmethod
    def _host_must_be_loopback(cls, v: str) -> str:
        if not _is_loopback(v):
            raise ValueError(f"host must be a loopback address, got {v!r}")
        return v

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        parsed = urlparse(self.ollama_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError(f"invalid ollama_url {self.ollama_url!r}")
        if not self.allow_remote_ollama and not _is_loopback(parsed.hostname):
            raise ValueError(
                "ollama_url is not a loopback address; set ULT_ALLOW_REMOTE_OLLAMA=1 "
                "if you really want subtitles to leave this machine"
            )
        if not self.allowed_hosts:
            self.allowed_hosts = [
                f"127.0.0.1:{self.port}",
                f"localhost:{self.port}",
                f"[::1]:{self.port}",
            ]
        return self


def _coerce_env(name: str, raw: str, field) -> object:
    ann = field.annotation
    if ann is bool:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if ann == list[str]:
        return [x.strip() for x in raw.split(",") if x.strip()]
    return raw  # pydantic handles int/float/Path/str coercion


def load_settings(**overrides) -> Settings:
    values: dict = {}
    for name, field in Settings.model_fields.items():
        env = os.environ.get(f"ULT_{name.upper()}")
        if env is not None:
            values[name] = _coerce_env(name, env, field)
    extra_origins = os.environ.get("ULT_EXTRA_ORIGINS")
    values.update(overrides)
    settings = Settings(**values)
    if extra_origins:
        settings.allowed_origins.extend(
            o.strip() for o in extra_origins.split(",") if o.strip()
        )
    return settings


def load_or_create_token(path: Path) -> str:
    """Return the local API token, creating it (mode 0600) on first run."""
    if path.exists():
        token = path.read_text().strip()
        if len(token) >= 24:
            return token
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(token + "\n")
    return token
