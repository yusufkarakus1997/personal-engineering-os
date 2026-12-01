"""Engineering project management (V1.7). Every record belongs to a project
(ON DELETE CASCADE). repo_path is stored as text only: project files are never
scanned or modified by this module."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql

M = "projects"
P = ("project_id", "pm_projects", "CASCADE", True)


class Project(Base):
    title: Title
    kind: Literal["robot", "product", "research", "software", "hardware", "other"] = "robot"
    status: Literal["idea", "active", "paused", "done", "cancelled"] = "active"
    description: Note = ""
    goals: list[str] = Field(default_factory=list, max_length=30)
    start_date: IsoDate = None
    target_date: IsoDate = None
    repo_path: Short = ""  # text only; never scanned automatically
    tags: Tags = Field(default_factory=list)


class Requirement(Base):
    title: Title  # e.g. "REQ-001 Eğimde çalışma"
    project_id: int
    code: str = Field("", max_length=30)
    text: Note = ""
    type: Literal["functional", "performance", "safety", "interface", "environmental", "other"] = "functional"
    priority: Literal["must", "should", "could"] = "must"
    verification: Literal["test", "analysis", "inspection", "demonstration"] = "test"
    status: Literal["draft", "approved", "implemented", "verified"] = "draft"


class Architecture(Base):
    title: Title
    project_id: int
    description: Note = ""
    components: list[str] = Field(default_factory=list, max_length=60)
    interfaces: list[str] = Field(default_factory=list, max_length=60)
    diagram: Text = ""  # plain-text / mermaid-like source shown as text


class BomLine(Base):
    title: Title
    project_id: int
    item_id: int | None = None  # hardware inventory item (soft reference)
    qty: float = Field(1, gt=0, le=100000)
    unit_cost: float | None = Field(None, ge=0, le=1e9)
    currency: Literal["TRY", "USD", "EUR", "GBP"] = "TRY"
    supplier: Short = ""
    status: Literal["have", "to_buy", "ordered", "received"] = "to_buy"


class Milestone(Base):
    title: Title
    project_id: int
    due: IsoDate = None
    status: Literal["planned", "in_progress", "done", "slipped"] = "planned"
    deliverables: list[str] = Field(default_factory=list, max_length=30)


class TestPlan(Base):
    title: Title
    project_id: int
    requirement_codes: list[str] = Field(default_factory=list, max_length=30)
    procedure: Note = ""
    expected: Note = ""
    environment: Literal["simulation", "bench", "field", "other"] = "simulation"


class TestResult(Base):
    title: Title
    project_id: int
    test_title: Short = ""  # which test plan (by title)
    date: IsoDate = None
    result: Literal["pass", "fail", "partial", "blocked"] = "pass"
    measured: Note = ""
    environment: Literal["simulation", "bench", "field", "other"] = "simulation"
    evidence: Short = ""  # log/file reference as text


class Risk(Base):
    title: Title
    project_id: int
    description: Note = ""
    likelihood: int = Field(3, ge=1, le=5)
    impact: int = Field(3, ge=1, le=5)
    mitigation: Note = ""
    owner: Short = ""
    status: Literal["open", "mitigating", "closed", "accepted"] = "open"


class Fmea(Base):
    title: Title  # item / function
    project_id: int
    failure_mode: Short
    effect: Short = ""
    cause: Short = ""
    severity: int = Field(5, ge=1, le=10)
    occurrence: int = Field(5, ge=1, le=10)
    detection: int = Field(5, ge=1, le=10)
    actions: Note = ""
    status: Literal["open", "done"] = "open"


class Decision(Base):
    title: Title
    project_id: int
    date: IsoDate = None
    context: Note = ""
    decision: Note = ""
    alternatives: Note = ""
    consequences: Note = ""
    status: Literal["proposed", "accepted", "superseded", "rejected"] = "proposed"


class Debt(Base):
    title: Title
    project_id: int
    description: Note = ""
    impact: Literal["low", "medium", "high"] = "medium"
    effort: Literal["small", "medium", "large"] = "medium"
    status: Literal["open", "planned", "done"] = "open"


class Progress(Base):
    title: Title  # e.g. "2026-W49"
    project_id: int
    week: str = Field(pattern=r"^\d{4}-W\d{2}$")
    done: Note = ""
    next: Note = ""
    blockers: Note = ""
    hours_self: float = Field(0, ge=0, le=168)
    hours_ai_assisted: float = Field(0, ge=0, le=168)


class Release(Base):
    title: Title  # version
    project_id: int
    date: IsoDate = None
    notes: Note = ""
    status: Literal["planned", "released", "rolled_back"] = "planned"


KINDS = [  # (kind, table, model, label, list_columns, order)
    ("requirement", "pm_requirements", Requirement, "Gereksinim", ("code", "type", "priority", "status"), "json_extract(data,'$.code')"),
    ("architecture", "pm_architecture", Architecture, "Mimari", ("components",), "id"),
    ("bom", "pm_bom", BomLine, "BOM satırı", ("qty", "unit_cost", "currency", "status"), "id"),
    ("milestone", "pm_milestones", Milestone, "Kilometre taşı", ("due", "status"), "json_extract(data,'$.due')"),
    ("test", "pm_tests", TestPlan, "Test planı", ("requirement_codes", "environment"), "id"),
    ("result", "pm_test_results", TestResult, "Test sonucu", ("test_title", "date", "result", "environment"), "json_extract(data,'$.date') DESC"),
    ("risk", "pm_risks", Risk, "Risk", ("likelihood", "impact", "status"), "id"),
    ("fmea", "pm_fmea", Fmea, "FMEA", ("failure_mode", "severity", "occurrence", "detection"), "id"),
    ("decision", "pm_decisions", Decision, "Karar kaydı", ("date", "status"), "json_extract(data,'$.date') DESC"),
    ("debt", "pm_debt", Debt, "Teknik borç", ("impact", "effort", "status"), "id"),
    ("progress", "pm_progress", Progress, "Haftalık ilerleme", ("week", "hours_self", "hours_ai_assisted"), "json_extract(data,'$.week') DESC"),
    ("release", "pm_releases", Release, "Sürüm", ("date", "status"), "json_extract(data,'$.date') DESC"),
]
ENTITIES = [EntitySpec(M, "project", "pm_projects", Project, label="Proje", search_fields=("description", "goals", "tags"),
                       list_columns=("kind", "status", "target_date"))]
ENTITIES += [EntitySpec(M, k, t, mdl, refs={"project_id": "pm_projects"}, label=lab, list_columns=cols, order_by=order,
                        search_fields=tuple(f for f in ("text", "description", "decision", "failure_mode", "done") if f in mdl.model_fields))
             for k, t, mdl, lab, cols, order in KINDS]
MIGRATIONS = [Migration(1, "projects", up=entity_table_sql("pm_projects") + [s for _, t, *_ in KINDS for s in entity_table_sql(t, [P])],
                        down=drop_sql(*[t for _, t, *_ in reversed(KINDS)], "pm_projects"))]
