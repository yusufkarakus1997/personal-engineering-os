"""Daily tasks (V2.0). work_by separates the user's own work from work done by AI."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Title, drop_sql, entity_table_sql

M = "today"


class Task(Base):
    title: Title
    date: IsoDate
    status: Literal["planned", "started", "done", "postponed", "blocked"] = "planned"
    category: Short = "user"
    module: Short = ""
    ref: Short = ""
    link: str = Field("", max_length=200, pattern=r"^(#/[\w/\-]*)?$")
    minutes_planned: int = Field(30, ge=0, le=1440)
    minutes_actual: int | None = Field(None, ge=0, le=1440)
    priority: float | None = Field(None, ge=0, le=100)
    reason: Note = ""
    source: Literal["user", "suggestion"] = "user"
    suggestion_key: Short = ""
    work_by: Literal["user", "ai"] = "user"
    blocked_reason: Short = ""
    notes: Note = ""


ENTITIES = [EntitySpec(M, "task", "td_tasks", Task, label="Görev", order_by="json_extract(data,'$.date') DESC, id",
                       search_fields=("reason", "notes"), list_columns=("date", "status", "minutes_planned", "minutes_actual", "work_by"))]
MIGRATIONS = [Migration(1, "today", up=entity_table_sql("td_tasks"), down=drop_sql("td_tasks"))]
