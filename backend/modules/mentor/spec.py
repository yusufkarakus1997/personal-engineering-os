"""Engineering Mentor (V1.6): sessions (4 modes), evaluations, challenges, interviews, code reviews.
AI assistance (assistant messages, hints, revealed solutions) is recorded separately from
independent success. LLM evaluations are labelled as possibly wrong."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, Note, Short, Title, drop_sql, entity_table_sql

M = "mentor"
MODES = ("assistant", "mentor", "exam", "challenge")


class Msg(Base):
    role: Literal["user", "assistant", "system"]
    text: str = Field(max_length=6000)
    ts: float = 0
    provenance: Literal["user", "model", "computed"] = "user"


class Session(Base):
    title: Title
    mode: Literal[MODES] = "mentor"  # type: ignore[valid-type]
    topic: Short = ""
    context: Literal["general", "university", "math", "robotics", "research", "project", "hardware", "career"] = "general"
    rubric: Short = ""
    messages: list[Msg] = Field(default_factory=list, max_length=80)
    hints_used: int = Field(0, ge=0)
    assistant_messages: int = Field(0, ge=0)
    solution_shown: bool = False
    status: Literal["active", "submitted", "evaluated", "closed"] = "active"
    task: dict = Field(default_factory=dict)  # exam question / challenge (answer key kept server-side only)


class Score(Base):
    criterion: Short
    score: int = Field(ge=0, le=4)
    justification: str = Field("", max_length=600)


class Evaluation(Base):
    title: Title
    session_id: int | None = None
    rubric: Short
    evaluator: Literal["model", "deterministic", "self"] = "model"
    scores: list[Score] = Field(default_factory=list, max_length=12)
    total: float | None = Field(None, ge=0, le=100)
    correct: bool | None = None
    independent: bool | None = None  # solved without hints/solution
    ai_help: dict = Field(default_factory=dict)
    answer: Note = ""
    feedback: Note = ""


class Interview(Base):
    title: Title
    role: Short
    items: list[dict] = Field(default_factory=list, max_length=12)  # {q, answer, scores, total, feedback}
    total: float | None = Field(None, ge=0, le=100)
    status: Literal["active", "evaluated"] = "active"


class CodeReview(Base):
    title: Title
    path: Short
    metrics: dict = Field(default_factory=dict)
    findings_by_severity: dict = Field(default_factory=dict)
    top_findings: list[dict] = Field(default_factory=list, max_length=50)
    summary: Note = ""  # model summary (labelled)


ENTITIES = [
    EntitySpec(M, "session", "mn_sessions", Session, label="Mentor oturumu", list_columns=("mode", "topic", "status", "hints_used")),
    EntitySpec(M, "evaluation", "mn_evaluations", Evaluation, refs={"session_id": "mn_sessions"}, label="Değerlendirme",
               list_columns=("rubric", "evaluator", "total", "correct", "independent")),
    EntitySpec(M, "interview", "mn_interviews", Interview, label="Mülakat", list_columns=("role", "total", "status")),
    EntitySpec(M, "codereview", "mn_code_reviews", CodeReview, label="Kod analizi", list_columns=("path", "findings_by_severity")),
]
MIGRATIONS = [Migration(1, "mentor", up=entity_table_sql("mn_sessions")
                        + entity_table_sql("mn_evaluations", [("session_id", "mn_sessions", "SET NULL", False)])
                        + entity_table_sql("mn_interviews") + entity_table_sql("mn_code_reviews"),
                        down=drop_sql("mn_code_reviews", "mn_interviews", "mn_evaluations", "mn_sessions"))]
