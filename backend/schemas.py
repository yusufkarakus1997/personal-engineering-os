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
