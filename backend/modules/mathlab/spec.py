"""Mathematics and Engineering Lab (V1.2): saved problems and solution attempts.

Attempts record HOW a problem was solved (independently / with hints / after
seeing the AI or system solution) so that V1.6 mentor and V1.9 career evidence
can separate independent success from assisted work."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, Note, Short, Tags, Title, drop_sql, entity_table_sql

M = "mathlab"
OPS = ("simplify", "diff", "integrate", "limit", "series", "solve", "ode", "ode_check", "linalg", "laplace", "ilaplace",
       "fourier", "multivar", "equivalent", "steps", "stats", "numeric", "control", "eng")


class Problem(Base):
    title: Title
    op: Literal[OPS] = "simplify"  # type: ignore[valid-type]
    topic: Short = ""  # e.g. "Diferansiyel denklemler"
    statement: Note = ""  # problem text as the user wrote it
    request: dict = Field(default_factory=dict)  # the exact request sent to /compute
    answer_text: Short = ""  # verified result (computed) summary
    verification: Literal["verified", "partially_verified", "unverified", "failed", ""] = ""
    tags: Tags = Field(default_factory=list)
    source: Short = ""  # course / lesson / book reference


class Attempt(Base):
    title: Title
    problem_id: int | None = None
    mode: Literal["independent", "hints", "after_solution"] = "independent"
    steps: list[str] = Field(default_factory=list, max_length=30)
    answer: Short = ""
    correct: bool | None = None
    first_wrong_step: int | None = None
    duration_min: float | None = Field(None, ge=0, le=1440)
    notes: Note = ""


ENTITIES = [
    EntitySpec(M, "problem", "math_problems", Problem, label="Problem", search_fields=("statement", "topic", "answer_text", "tags"),
               list_columns=("op", "topic", "answer_text", "verification")),
    EntitySpec(M, "attempt", "math_attempts", Attempt, refs={"problem_id": "math_problems"}, label="Çözüm denemesi",
               list_columns=("mode", "correct", "first_wrong_step", "duration_min")),
]
MIGRATIONS = [
    Migration(1, "mathlab", up=entity_table_sql("math_problems") +
              entity_table_sql("math_attempts", [("problem_id", "math_problems", "SET NULL", False)]),
              down=drop_sql("math_attempts", "math_problems")),
]
