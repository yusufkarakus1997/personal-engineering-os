"""Module registry and the shared context handed to every module.

Modules are listed explicitly in ``backend/modules/__init__.py`` (no directory
scanning, no dynamic imports from user input)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import APIRouter

from .db import Migration
from .entities import EntitySpec


@dataclass
class ModuleSpec:
    name: str  # url segment: /api/os/<name>/...
    title: str  # Turkish
    version: str  # release that introduced/last changed the module
    migrations: list[Migration] = field(default_factory=list)
    entities: list[EntitySpec] = field(default_factory=list)
    router: Callable[["OsContext"], APIRouter] | None = None
    startup: Callable[["OsContext"], Any] | None = None  # sync or async; called after migrations
    shutdown: Callable[["OsContext"], Any] | None = None
    description: str = ""


@dataclass
class OsContext:
    settings: Any
    db: Any
    entities: Any
    audit: Any
    events: Any
    notifications: Any
    search: Any
    config: Any
    sandbox: Any = None
    llm: Any = None
    resources: Any = None
    app_state: Any = None  # FastAPI app.state (V1 services: library, study, knowledge, translator)
    modules: dict[str, ModuleSpec] = field(default_factory=dict)
    services: dict[str, Any] = field(default_factory=dict)  # per-module service objects

    @property
    def library(self):
        return getattr(self.app_state, "library", None)
