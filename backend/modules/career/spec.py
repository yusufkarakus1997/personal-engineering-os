"""Career & engineering portfolio (V1.9). CV content comes ONLY from the user's entries and
recorded evidence; nothing is invented. Profile/contact data stay local (never sent anywhere)."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql
from .competency import COMPETENCIES

M = "career"


class Profile(Base):
    title: Title  # full name
    headline: Short = ""
    location: Short = ""
    email: Short = ""  # local only
    links: list[str] = Field(default_factory=list, max_length=10)
    summary: Note = ""  # written by the user


class Experience(Base):
    title: Title  # position
    organization: Short = ""
    start: Short = ""
    end: Short = ""
    description: Note = ""


class Education(Base):
    title: Title  # program
    school: Short = ""
    start: Short = ""
    end: Short = ""
    notes: Short = ""


class SelfAssessment(Base):
    title: Title
    competency: Literal[tuple(COMPETENCIES)]  # type: ignore[valid-type]
    level: int = Field(ge=1, le=5)
    note: Short = ""


class PortfolioItem(Base):
    title: Title
    project_ref: Short = ""  # project title / id from the Project center
    problem: Note = ""
    technologies: Tags = Field(default_factory=list)
    architecture: Note = ""
    tests: Note = ""  # measured test results (user-entered or imported)
    benchmarks: Note = ""
    simulations: Note = ""
    images: list[str] = Field(default_factory=list, max_length=20)  # file names / references as text
    reports: list[str] = Field(default_factory=list, max_length=20)
    user_contribution: Text  # required: what YOU did
    ai_contribution: Note = "Yok"  # required to be stated (default "Yok")
    include_in_cv: bool = True


class JobPosting(Base):
    title: Title
    company: Short = ""
    text: Text
    date: IsoDate = None
    result: dict = Field(default_factory=dict)  # last comparison snapshot


ENTITIES = [
    EntitySpec(M, "profile", "cr_profile", Profile, label="Profil", list_columns=("headline", "location")),
    EntitySpec(M, "experience", "cr_experience", Experience, label="Deneyim", list_columns=("organization", "start", "end")),
    EntitySpec(M, "education", "cr_education", Education, label="Eğitim", list_columns=("school", "start", "end")),
    EntitySpec(M, "selfassessment", "cr_self", SelfAssessment, label="Öz değerlendirme", list_columns=("competency", "level")),
    EntitySpec(M, "portfolio", "cr_portfolio", PortfolioItem, label="Portföy öğesi", search_fields=("problem", "technologies", "user_contribution"),
               list_columns=("project_ref", "technologies", "include_in_cv")),
    EntitySpec(M, "posting", "cr_postings", JobPosting, label="İş ilanı", search_fields=("text", "company"), list_columns=("company", "date")),
]
MIGRATIONS = [Migration(1, "career", up=[s for t in ("cr_profile", "cr_experience", "cr_education", "cr_self", "cr_portfolio", "cr_postings")
                                         for s in entity_table_sql(t)],
                        down=drop_sql("cr_postings", "cr_portfolio", "cr_self", "cr_education", "cr_experience", "cr_profile"))]
