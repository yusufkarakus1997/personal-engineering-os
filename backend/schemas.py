"""Request / response models (pydantic v2). Unknown fields are rejected."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_TEXT = 1000
MAX_CONTEXT_ITEM = 400


class _Strict(BaseModel):
    model_config = {"extra": "forbid"}


class TranslateRequest(_Strict):
    text: str = Field(max_length=MAX_TEXT, description="English subtitle text (may be empty)")
    context: list[str] = Field(default_factory=list, max_length=10)
    use_glossary: bool = True
    priority: Literal["live", "prefetch", "background"] = "live"
    profile: Literal["fast", "balanced", "quality"] = "balanced"
    following: list[str] = Field(default_factory=list, max_length=5)
    request_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_.:-]*$")

    @field_validator("context", "following")
    @classmethod
    def _ctx(cls, v: list[str]) -> list[str]:
        for item in v:
            if len(item) > MAX_CONTEXT_ITEM:
                raise ValueError(f"context items must be at most {MAX_CONTEXT_ITEM} characters")
        return v


class TranslateResponse(BaseModel):
    source: str
    translation: str
    language: str = "en"
    profile: str = "balanced"
    cached: bool
    cache_layer: str | None = None
    skipped: bool = False
    glossary_terms: list[str] = []
    latency_ms: float
    model_ms: float | None = None
    attempts: int = 0
    warnings: list[str] = []
    model: str
    request_id: str | None = None


class BatchItem(_Strict):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:-]+$")
    text: str = Field(max_length=MAX_TEXT)


class BatchRequest(_Strict):
    items: list[BatchItem] = Field(min_length=1, max_length=48)
    context: list[str] = Field(default_factory=list, max_length=10)
    use_glossary: bool = True
    priority: Literal["live", "prefetch", "background"] = "prefetch"
    mode: Literal["sequential", "json"] = "sequential"
    profile: Literal["fast", "balanced", "quality"] = "balanced"

    @field_validator("items")
    @classmethod
    def _unique(cls, v: list[BatchItem]) -> list[BatchItem]:
        ids = [i.id for i in v]
        if len(ids) != len(set(ids)):
            raise ValueError("item ids must be unique")
        return v

    @field_validator("context")
    @classmethod
    def _ctx(cls, v: list[str]) -> list[str]:
        for item in v:
            if len(item) > MAX_CONTEXT_ITEM:
                raise ValueError(f"context items must be at most {MAX_CONTEXT_ITEM} characters")
        return v


class BatchResult(BaseModel):
    id: str
    source: str
    translation: str | None
    cached: bool
    error: str | None = None


class BatchResponse(BaseModel):
    results: list[BatchResult]
    latency_ms: float
    model_calls: int
    model: str


# ------------------------------------------------------------ v0.4 library
class SessionSegment(_Strict):
    start: float = Field(ge=0, le=86400)
    end: float | None = Field(default=None, ge=0, le=86400)
    en: str = Field(min_length=1, max_length=MAX_TEXT)
    tr: str | None = Field(default=None, max_length=2000)


class SessionUpload(_Strict):
    platform: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_.-]+$")
    course_slug: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:@-]+$")
    course_title: str | None = Field(default=None, max_length=300)
    lesson_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")
    lesson_title: str | None = Field(default=None, max_length=300)
    url_path: str | None = Field(default=None, max_length=500, pattern=r"^/[^\s<>\"']*$")
    duration_s: float | None = Field(default=None, ge=0, le=86400)
    watch_seconds: float = Field(default=0, ge=0, le=3600)
    playing: bool = False
    segments: list[SessionSegment] = Field(default_factory=list, max_length=400)


class UserNoteIn(_Strict):
    t: float = Field(ge=0, le=86400)
    text: str = Field(min_length=1, max_length=2000)


class NotesStart(_Strict):
    force: bool = False
    regenerate: bool = False  # v0.4.1: notes for the same transcript exist → only rebuild when asked


class KnowledgeAsk(_Strict):
    """v0.6.0: a question answered only from the user's own lessons/documents."""
    question: str = Field(..., min_length=2, max_length=500)
    include_general: bool = False  # also the model's general knowledge, shown separately


class DocumentIn(_Strict):
    """v0.6.0: a user document for the knowledge base (untrusted content)."""
    title: str = Field(..., min_length=1, max_length=200)
    kind: Literal["markdown", "text", "code", "pdf"]
    text: str | None = Field(default=None, max_length=400_000)
    pdf_b64: str | None = Field(default=None, max_length=4_000_000)


class ReviewIn(_Strict):
    """v0.7.0: FSRS rating 1 Again, 2 Hard, 3 Good, 4 Easy."""
    rating: int = Field(..., ge=1, le=4)


class QuizAnswerIn(_Strict):
    item: int = Field(..., ge=0, le=20)
    choice: int | None = Field(default=None, ge=0, le=3)  # multiple choice
    self_correct: bool | None = None  # open / code questions are self-graded


class SelfAssessmentIn(_Strict):
    rating: int = Field(..., ge=1, le=5)


class Activity(_Strict):
    """v0.4.1: the viewer's playback state (lets notes run during a pause)."""
    state: Literal["playing", "paused", "ended"]


class AutoNotes(_Strict):
    """v0.4.1: lesson ended / left → generate notes when the GPU is free."""
    platform: str = Field(..., min_length=1, max_length=40, pattern=r"^[a-z0-9_-]+$")
    course_slug: str = Field(..., min_length=1, max_length=200)
    lesson_id: str = Field(..., min_length=1, max_length=64)


# --------------------------------------------------------------- v0.3 ASR
class AsrStart(_Strict):
    model: Literal["base.en", "small.en"] | None = None
    device: Literal["auto", "cpu", "cuda"] | None = None
    # v0.4.1: "balanced" = settings (≤8 s segments, 500 ms pause); "low" = ≤4 s / 300 ms
    # (measured: Turkish p95 from the first word 11.2 s → 6.8 s, stream WER 0.091 → 0.131)
    latency: Literal["balanced", "low"] = "balanced"


class AsrChunk(_Strict):
    seq: int = Field(ge=0)
    pcm16_b64: str = Field(max_length=1_000_000)  # 16 kHz mono int16, ≤ ~23 s per chunk
    media_time_end: float = Field(ge=0, le=86400)
    playback_rate: float = Field(1.0, gt=0, le=4)
    paused: bool = False
    final: bool = False
