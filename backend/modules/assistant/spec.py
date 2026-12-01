"""Assistant sessions (V2.0): one context per session (no cross-context history)."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, Title, drop_sql, entity_table_sql

M = "assistant"


class Session(Base):
    title: Title
    context: Literal["education", "university", "math", "robotics", "research", "project", "hardware", "career"]
    messages: list[dict] = Field(default_factory=list, max_length=60)


ENTITIES = [EntitySpec(M, "session", "as_sessions", Session, label="Asistan oturumu", list_columns=("context",))]
MIGRATIONS = [Migration(1, "assistant", up=entity_table_sql("as_sessions"), down=drop_sql("as_sessions"))]
