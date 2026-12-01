"""Robotics lab (V1.3): entity schemas and migrations."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql

M = "robotics"
HARNESS_NAMES = ("odometry", "pid", "pure_pursuit", "astar", "ekf", "ik_2link")


class Exercise(Base):
    """A user- or model-drafted exercise (built-in exercises live in exercises.py)."""
    title: Title
    topic: Short = ""
    level: Literal["başlangıç", "orta", "ileri"] = "orta"
    learning_goal: Note = ""
    prerequisites: Tags = Field(default_factory=list)
    math_basis: Note = ""
    requirements: Note = ""
    starter_code: Text = ""
    test_scenario: Note = ""
    acceptance: list[str] = Field(default_factory=list, max_length=20)
    harness: Literal["odometry", "pid", "pure_pursuit", "astar", "ekf", "ik_2link"] | None = None  # automatic scoring
    source_lesson_id: int | None = None  # V1 library lesson (soft reference)
    notes: Note = ""


class Run(Base):
    title: Title
    kind: Literal["sim", "exercise", "ros_build", "ros_run", "gazebo"]
    task: Short = ""  # sim task name or exercise key
    exercise_id: int | None = None
    params: dict = Field(default_factory=dict)
    metrics: dict = Field(default_factory=dict)
    passed: bool | None = None
    score: float | None = Field(None, ge=0, le=100)
    code: Text = ""  # the user's submitted code (local only)
    ai_assisted: bool = False  # user-declared: did an AI write/help with this code?
    wall_ms: float | None = None


ENTITIES = [
    EntitySpec(M, "exercise", "rob_exercises", Exercise, label="Alıştırma", search_fields=("topic", "learning_goal", "math_basis"),
               list_columns=("topic", "level", "harness", "source_lesson_id")),
    EntitySpec(M, "run", "rob_runs", Run, refs={"exercise_id": "rob_exercises"}, label="Çalıştırma",
               list_columns=("kind", "task", "passed", "score", "ai_assisted")),
]

_TABLES = [("rob_exercises", []), ("rob_runs", [("exercise_id", "rob_exercises", "SET NULL", False)])]

MIGRATIONS = [
    Migration(1, "robotics", up=[s for t, refs in _TABLES for s in entity_table_sql(t, refs)],
              down=drop_sql(*[t for t, _ in reversed(_TABLES)])),
]
