"""Academic Research Studio (V1.5): papers with page-level text, references,
extracts, research projects, literature notes and comparisons."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql

M = "research"


class Section(Base):
    name: Short
    kind: Short = "other"
    page: int = Field(ge=1)


class Paper(Base):
    title: Title
    authors: list[str] = Field(default_factory=list, max_length=60)
    year: int | None = Field(None, ge=1600, le=2100)
    venue: Short = ""
    doi: str = Field("", max_length=200)
    arxiv_id: str = Field("", max_length=40)
    url: str = Field("", max_length=500)  # stored as text; never fetched automatically
    abstract: Text = ""
    keywords: Tags = Field(default_factory=list)
    file_name: Short = ""
    sha256: str = Field("", max_length=64)
    page_count: int = Field(0, ge=0, le=5000)
    sections: list[Section] = Field(default_factory=list, max_length=200)
    status: Literal["to_read", "reading", "read"] = "to_read"
    metadata_source: Literal["pdf", "manual", "crossref", "arxiv", "openalex"] = "manual"
    retrieved_at: Short = ""
    notes: Note = ""


class Page(Base):
    title: Title  # "s. N"
    paper_id: int
    page: int = Field(ge=1, le=5000)
    text: str = Field("", max_length=20_000)


class Reference(Base):
    title: Title
    paper_id: int
    number: int | None = Field(None, ge=1)
    raw: str = Field("", max_length=1500)
    doi: str = Field("", max_length=200)
    year: int | None = Field(None, ge=1600, le=2100)
    page: int | None = Field(None, ge=1)


class Extract(Base):
    title: Title
    paper_id: int
    kind: Literal["formula", "table", "figure"]
    page: int = Field(ge=1)
    text: str = Field("", max_length=1000)


class SearchLog(Base):
    date: IsoDate
    database: Short  # e.g. Google Scholar, IEEE Xplore, local library
    query: Short
    results: int | None = Field(None, ge=0)
    note: Short = ""


class Project(Base):
    title: Title  # research topic
    question: Note = ""
    hypotheses: list[str] = Field(default_factory=list, max_length=20)
    status: Literal["idea", "active", "paused", "done"] = "active"
    paper_ids: list[int] = Field(default_factory=list, max_length=500)
    search_log: list[SearchLog] = Field(default_factory=list, max_length=200)
    notes: Note = ""


class RNote(Base):
    title: Title
    project_id: int | None = None
    paper_id: int | None = None
    kind: Literal["literature", "evidence", "open_problem", "contradiction", "experiment_plan", "gap_candidate", "summary"] = "literature"
    text: Text
    page: int | None = Field(None, ge=1)
    quote: str = Field("", max_length=1000)
    stance: Literal["supports", "contradicts", "neutral"] = "neutral"


class CompRow(Base):
    paper_id: int
    method: Short = ""
    data: Short = ""
    metrics: Short = ""
    results: Short = ""
    limitations: Short = ""
    pages: Short = ""  # "s. 4, s. 6"


class Comparison(Base):
    title: Title
    project_id: int
    rows: list[CompRow] = Field(default_factory=list, max_length=60)


ENTITIES = [
    EntitySpec(M, "paper", "rs_papers", Paper, label="Makale", search_fields=("abstract", "authors", "keywords", "venue", "doi"),
               list_columns=("authors", "year", "venue", "status", "metadata_source")),
    EntitySpec(M, "page", "rs_pages", Page, refs={"paper_id": "rs_papers"}, label="Sayfa", search_fields=("text",),
               order_by="json_extract(data,'$.page')", list_columns=("page",)),
    EntitySpec(M, "reference", "rs_references", Reference, refs={"paper_id": "rs_papers"}, label="Kaynakça girdisi",
               order_by="json_extract(data,'$.number')", list_columns=("number", "year", "doi")),
    EntitySpec(M, "extract", "rs_extracts", Extract, refs={"paper_id": "rs_papers"}, label="Formül/tablo/şekil",
               order_by="json_extract(data,'$.page')", list_columns=("kind", "page")),
    EntitySpec(M, "project", "rs_projects", Project, label="Araştırma konusu", search_fields=("question", "hypotheses", "notes"),
               list_columns=("status", "question")),
    EntitySpec(M, "note", "rs_notes", RNote, refs={"project_id": "rs_projects", "paper_id": "rs_papers"}, label="Araştırma notu",
               search_fields=("text", "quote"), list_columns=("kind", "page", "stance")),
    EntitySpec(M, "comparison", "rs_comparisons", Comparison, refs={"project_id": "rs_projects"}, label="Makale karşılaştırması",
               list_columns=()),
]
MIGRATIONS = [
    Migration(1, "research", up=entity_table_sql("rs_papers")
              + entity_table_sql("rs_pages", [("paper_id", "rs_papers", "CASCADE", True)])
              + entity_table_sql("rs_references", [("paper_id", "rs_papers", "CASCADE", True)])
              + entity_table_sql("rs_extracts", [("paper_id", "rs_papers", "CASCADE", True)])
              + entity_table_sql("rs_projects")
              + entity_table_sql("rs_notes", [("project_id", "rs_projects", "CASCADE", False), ("paper_id", "rs_papers", "SET NULL", False)])
              + entity_table_sql("rs_comparisons", [("project_id", "rs_projects", "CASCADE", True)]),
              down=drop_sql("rs_comparisons", "rs_notes", "rs_projects", "rs_extracts", "rs_references", "rs_pages", "rs_papers")),
]
