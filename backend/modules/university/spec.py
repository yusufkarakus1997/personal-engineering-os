"""University module (V1.1): entity schemas and migrations.

Nothing about a specific university is hard-coded: grading tables, pass rules,
credit limits, maximum study duration and graduation requirements are records
the user enters, each with an optional source document. A rule without a
source is shown as "kaynağı yok" and never as a fact."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql

M = "university"
SEASONS = ("fall", "spring", "summer")


class Program(Base):
    title: Title  # program name
    university: Short = ""
    faculty: Short = ""
    department: Short = ""
    degree: Literal["associate", "bachelor", "master", "phd", "other"] = "bachelor"
    start_year: int | None = Field(None, ge=1950, le=2100)
    start_season: Literal["fall", "spring"] = "fall"
    normal_terms: int = Field(8, ge=1, le=24)
    max_years: float | None = Field(None, ge=0.5, le=20)  # "azami öğrenim süresi" (user/regulation)
    max_years_source: Short = ""  # where the limit comes from (article, document)
    total_ects_required: float | None = Field(None, ge=0, le=1000)
    total_credits_required: float | None = Field(None, ge=0, le=1000)
    min_cgpa: float | None = Field(None, ge=0, le=100)
    gpa_weight: Literal["ects", "credits"] = "ects"
    default_credit_limit: float = Field(30, ge=1, le=120)  # ECTS (or credits) per regular term
    summer_credit_limit: float = Field(15, ge=0, le=60)
    notes: Note = ""


class Term(Base):
    title: Title
    program_id: int
    year: int = Field(ge=1950, le=2100)  # academic year start (2025 for 2025-2026)
    season: Literal["fall", "spring", "summer"]
    start_date: IsoDate = None
    end_date: IsoDate = None
    credit_limit: float | None = Field(None, ge=0, le=120)
    status: Literal["planned", "active", "completed"] = "planned"


class Slot(Base):
    day: Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class Course(Base):
    title: Title  # course name
    program_id: int
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9ÇĞİÖŞÜçğıöşü \-]+$")
    ects: float = Field(0, ge=0, le=60)
    credits: float = Field(0, ge=0, le=30)
    category: Literal["compulsory", "elective", "technical_elective", "non_technical_elective", "language",
                      "internship", "project", "other"] = "compulsory"
    elective_group: Short = ""
    suggested_term: int | None = Field(None, ge=1, le=24)
    offered_in: list[Literal["fall", "spring", "summer"]] = Field(default_factory=lambda: ["fall", "spring"])
    prerequisites: list[str] = Field(default_factory=list, max_length=20)  # course codes
    corequisites: list[str] = Field(default_factory=list, max_length=20)
    slots: list[Slot] = Field(default_factory=list, max_length=20)
    grading_scheme_id: int | None = None
    source: Short = ""  # catalog page / syllabus reference
    description: Note = ""


class Component(Base):
    name: Short
    weight: float = Field(gt=0, le=100)  # percent
    score: float | None = Field(None, ge=0, le=100)


class Attempt(Base):
    title: Title  # e.g. "MAT101 2025 Güz"
    course_id: int
    term_id: int | None = None
    status: Literal["planned", "enrolled", "passed", "failed", "withdrawn", "exempt", "transfer", "incomplete"] = "enrolled"
    letter: str | None = Field(None, max_length=4)
    score: float | None = Field(None, ge=0, le=100)
    components: list[Component] = Field(default_factory=list, max_length=20)
    counts_in_gpa: bool = True
    verified: bool = False  # user confirmed (imported rows start unverified)
    source: Short = ""
    notes: Note = ""


class LetterRow(Base):
    letter: str = Field(min_length=1, max_length=4)
    min_score: float = Field(ge=0, le=100)
    points: float = Field(ge=0, le=10)
    passing: bool = True
    conditional: bool = False  # e.g. DC/DD: pass only if the term/CGPA condition holds


class GradingScheme(Base):
    title: Title
    program_id: int
    letters: list[LetterRow] = Field(min_length=1, max_length=30)
    pass_score: float | None = Field(None, ge=0, le=100)  # course score needed to pass (if defined)
    final_min_score: float | None = Field(None, ge=0, le=100)  # e.g. final exam must be >= 50
    conditional_min_gpa: float | None = Field(None, ge=0, le=10)  # conditional letters pass if GPA >= this
    conditional_basis: Literal["term", "cumulative"] = "cumulative"
    repeat_policy: Literal["last", "best"] = "last"
    rounding: int = Field(2, ge=0, le=4)
    source: Short = ""  # regulation article / document
    notes: Note = ""

    @model_validator(mode="after")
    def _unique_letters(self):
        letters = [r.letter for r in self.letters]
        if len(set(letters)) != len(letters):
            raise ValueError("letters must be unique")
        return self


class Rule(Base):
    title: Title
    program_id: int
    rule_type: Literal["graduation", "prerequisite", "credit_limit", "max_duration", "exam", "exemption", "transfer",
                       "grading", "attendance", "other"] = "other"
    text: Text
    source_document: Short = ""  # name of the official document
    source_ref: Short = ""  # article / page
    source_date: IsoDate = None


class Requirement(Base):
    title: Title
    program_id: int
    kind: Literal["required_courses", "elective_group", "total_ects", "total_credits", "min_cgpa", "category_ects"]
    codes: list[str] = Field(default_factory=list, max_length=200)
    group: Short = ""
    category: Short = ""
    min_ects: float | None = Field(None, ge=0, le=1000)
    min_credits: float | None = Field(None, ge=0, le=1000)
    min_count: int | None = Field(None, ge=0, le=200)
    min_value: float | None = Field(None, ge=0, le=100)
    source: Short = ""


class Exam(Base):
    title: Title
    course_id: int
    kind: Literal["midterm", "final", "makeup", "quiz", "project", "homework", "lab", "other"] = "midterm"
    date: IsoDate = None
    time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weight: float | None = Field(None, ge=0, le=100)
    topics: Tags = Field(default_factory=list)
    location: Short = ""
    score: float | None = Field(None, ge=0, le=100)


class Topic(Base):
    title: Title
    course_id: int
    status: Literal["not_started", "learning", "review", "confident"] = "not_started"
    weight: float = Field(1, ge=0, le=100)
    lesson_ids: list[int] = Field(default_factory=list, max_length=50)  # V1 library lessons (soft refs)
    notes: Note = ""


class StudySession(Base):
    title: Title
    course_id: int
    exam_id: int | None = None
    date: IsoDate
    minutes: int = Field(ge=1, le=1440)
    topics: Tags = Field(default_factory=list)
    mode: Literal["self", "ai_assisted", "group", "class"] = "self"
    notes: Note = ""


class UniDocument(Base):
    title: Title
    program_id: int | None = None
    kind: Literal["regulation", "catalog", "transcript", "syllabus", "other"] = "regulation"
    text: Text = ""
    reference: Short = ""  # file name / URL as text (never fetched)
    date: IsoDate = None


class Scenario(Base):
    title: Title
    program_id: int
    kind: Literal["exemption", "transfer", "summer", "what_if", "load"] = "what_if"
    assumptions: Note = ""
    params: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)


ENTITIES = [
    EntitySpec(M, "program", "uni_programs", Program, label="Program", search_fields=("university", "department", "notes"),
               list_columns=("university", "department", "degree", "total_ects_required")),
    EntitySpec(M, "term", "uni_terms", Term, refs={"program_id": "uni_programs"}, label="Dönem",
               order_by="json_extract(data,'$.year'), CASE json_extract(data,'$.season') WHEN 'fall' THEN 0 WHEN 'spring' THEN 1 ELSE 2 END",
               list_columns=("year", "season", "status", "credit_limit")),
    EntitySpec(M, "course", "uni_courses", Course, refs={"program_id": "uni_programs"}, label="Ders",
               search_fields=("code", "description", "category"), order_by="json_extract(data,'$.code')",
               list_columns=("code", "ects", "credits", "category", "suggested_term", "prerequisites")),
    EntitySpec(M, "attempt", "uni_attempts", Attempt, refs={"course_id": "uni_courses", "term_id": "uni_terms"},
               label="Ders kaydı / not", list_columns=("status", "letter", "score", "verified")),
    EntitySpec(M, "grading", "uni_grading_schemes", GradingScheme, refs={"program_id": "uni_programs"},
               label="Not sistemi", list_columns=("pass_score", "final_min_score", "repeat_policy", "source")),
    EntitySpec(M, "rule", "uni_rules", Rule, refs={"program_id": "uni_programs"}, label="Yönetmelik kuralı",
               search_fields=("text", "source_document"), list_columns=("rule_type", "source_document", "source_ref")),
    EntitySpec(M, "requirement", "uni_requirements", Requirement, refs={"program_id": "uni_programs"},
               label="Mezuniyet koşulu", list_columns=("kind", "min_ects", "min_count", "min_value", "source")),
    EntitySpec(M, "exam", "uni_exams", Exam, refs={"course_id": "uni_courses"}, label="Sınav",
               order_by="json_extract(data,'$.date')", search_fields=("topics",),
               list_columns=("kind", "date", "time", "weight", "score")),
    EntitySpec(M, "topic", "uni_topics", Topic, refs={"course_id": "uni_courses"}, label="Konu",
               search_fields=("notes",), list_columns=("status", "weight")),
    EntitySpec(M, "study", "uni_study_sessions", StudySession, refs={"course_id": "uni_courses"}, label="Çalışma kaydı",
               order_by="json_extract(data,'$.date') DESC", list_columns=("date", "minutes", "mode")),
    EntitySpec(M, "document", "uni_documents", UniDocument, refs={"program_id": "uni_programs"}, label="Belge",
               search_fields=("text", "reference"), list_columns=("kind", "reference", "date")),
    EntitySpec(M, "scenario", "uni_scenarios", Scenario, refs={"program_id": "uni_programs"}, label="Senaryo",
               list_columns=("kind", "assumptions")),
]

_TABLES = [
    ("uni_programs", []),
    ("uni_terms", [("program_id", "uni_programs", "CASCADE", True)]),
    ("uni_grading_schemes", [("program_id", "uni_programs", "CASCADE", True)]),
    ("uni_courses", [("program_id", "uni_programs", "CASCADE", True)]),
    ("uni_attempts", [("course_id", "uni_courses", "CASCADE", True), ("term_id", "uni_terms", "SET NULL", False)]),
    ("uni_rules", [("program_id", "uni_programs", "CASCADE", True)]),
    ("uni_requirements", [("program_id", "uni_programs", "CASCADE", True)]),
    ("uni_exams", [("course_id", "uni_courses", "CASCADE", True)]),
    ("uni_topics", [("course_id", "uni_courses", "CASCADE", True)]),
    ("uni_study_sessions", [("course_id", "uni_courses", "CASCADE", True)]),
    ("uni_documents", [("program_id", "uni_programs", "CASCADE", False)]),
    ("uni_scenarios", [("program_id", "uni_programs", "CASCADE", True)]),
]

MIGRATIONS = [
    Migration(1, "university", up=[s for t, refs in _TABLES for s in entity_table_sql(t, refs)],
              down=drop_sql(*[t for t, _ in reversed(_TABLES)])),
]
