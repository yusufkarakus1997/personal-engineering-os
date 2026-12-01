"""Personal Knowledge Graph (V1.4): concepts and typed relations with provenance.

Relation status: proposed (from a model or a starter pack, NOT verified) →
confirmed / rejected by the user. Provenance tells where it came from:
source (both concepts co-occur in a cited course passage), model (qwen3 guess),
user, imported (starter pack)."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Title, drop_sql, entity_table_sql

M = "graph"
REL_TYPES = ("prerequisite_of", "related_to", "derived_from", "implements", "used_in", "alternative_to", "depends_on",
             "contradicts", "example_of")
REL_TR = {"prerequisite_of": "ön koşuludur", "related_to": "ilişkilidir", "derived_from": "türetilir", "implements": "uygular",
          "used_in": "kullanılır", "alternative_to": "alternatifidir", "depends_on": "bağımlıdır", "contradicts": "çelişir",
          "example_of": "örneğidir"}


class Evidence(Base):
    kind: Literal["lesson", "document", "note", "problem", "project", "paper", "other"] = "lesson"
    ref_id: int | None = None
    title: Short = ""
    t: float | None = Field(None, ge=0)  # seconds into the lesson
    page: int | None = Field(None, ge=1)
    quote: str = Field("", max_length=600)
    label: Short = ""  # e.g. SOURCE_EXTRACTED from V1 notes


class Concept(Base):
    title: Title  # main (Turkish or the common) name
    name_en: Short = ""
    aliases: Tags = Field(default_factory=list)
    description_tr: Note = ""
    domain: Short = ""  # e.g. matematik, robotik, kontrol
    formulas: list[str] = Field(default_factory=list, max_length=20)
    algorithms: list[str] = Field(default_factory=list, max_length=20)
    projects: Tags = Field(default_factory=list)  # related project names (V1.7 links by name)
    evidence: list[Evidence] = Field(default_factory=list, max_length=50)
    mastery: Literal["unknown", "learning", "known"] = "unknown"
    last_review: IsoDate = None


class Relation(Base):
    title: Title  # "A → B" (generated)
    source_id: int
    target_id: int
    type: Literal[REL_TYPES]  # type: ignore[valid-type]
    status: Literal["proposed", "confirmed", "rejected"] = "proposed"
    reason: Note = ""
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)
    confidence: float | None = Field(None, ge=0, le=1)

    @model_validator(mode="after")
    def _no_self_loop(self):
        if self.source_id == self.target_id:
            raise ValueError("a concept cannot relate to itself")
        return self


ENTITIES = [
    EntitySpec(M, "concept", "kg_concepts", Concept, label="Kavram", search_fields=("name_en", "aliases", "description_tr", "domain"),
               order_by="title COLLATE NOCASE", list_columns=("name_en", "domain", "mastery")),
    EntitySpec(M, "relation", "kg_relations", Relation, refs={"source_id": "kg_concepts", "target_id": "kg_concepts"},
               label="İlişki", search_fields=("reason",), list_columns=("type", "status", "confidence")),
]
MIGRATIONS = [
    Migration(1, "graph", up=entity_table_sql("kg_concepts") + [
        "CREATE UNIQUE INDEX kg_concepts_title ON kg_concepts(lower(title))",
    ] + entity_table_sql("kg_relations", [("source_id", "kg_concepts", "CASCADE", True), ("target_id", "kg_concepts", "CASCADE", True)]) + [
        "CREATE UNIQUE INDEX kg_relations_unique ON kg_relations(source_id, target_id, json_extract(data, '$.type'))",
    ], down=drop_sql("kg_relations", "kg_concepts")),
]
