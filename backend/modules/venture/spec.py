"""Engineering Entrepreneurship Lab (V1.8): problems, sources, market data points,
products (development), BOM lines, risks and saved financial models.

Every market/research number carries a status:
  verified   – the user attached a source (reference + date);
  assumption – the user's own estimate (default);
  model      – suggested by the local LLM, never verified.
"verified" without a source is rejected by validation."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from ...core.db import Migration
from ...core.entities import EntitySpec
from ...core.models import Base, IsoDate, Note, Short, Tags, Text, Title, drop_sql, entity_table_sql

M = "venture"
Cur = Literal["TRY", "USD", "EUR", "GBP"]
Status = Literal["verified", "assumption", "model"]


class Money(Base):
    amount: float | None = Field(None, ge=0, le=1e13)
    currency: Cur = "TRY"
    period: Literal["once", "month", "year", "unit", "event"] = "once"
    status: Status = "assumption"
    source_ref: Short = ""

    @model_validator(mode="after")
    def _verified_needs_source(self):
        if self.status == "verified" and not self.source_ref:
            raise ValueError("'verified' bir değer için kaynak (source_ref) gerekli")
        return self


class Criterion(Base):
    metric: Short
    target: Short = ""
    unit: Short = ""


class Problem(Base):
    title: Title
    sector: Short = ""
    statement: Text = ""
    customer: Short = ""
    current_solution: Note = ""
    cost_of_problem: Money | None = None
    frequency: Short = ""  # e.g. "her hasat dönemi", "günde 3 kez"
    operational_requirements: list[str] = Field(default_factory=list, max_length=40)
    technical_constraints: list[str] = Field(default_factory=list, max_length=40)
    safety_requirements: list[str] = Field(default_factory=list, max_length=40)
    success_criteria: list[Criterion] = Field(default_factory=list, max_length=30)
    status: Literal["idea", "investigating", "validated", "rejected"] = "idea"
    tags: Tags = Field(default_factory=list)


class Source(Base):
    title: Title
    problem_id: int | None = None
    ref: Short = ""  # URL or citation as text (never fetched)
    kind: Literal["interview", "report", "paper", "website", "statistics", "quote", "other"] = "other"
    date: IsoDate = None
    verification: Literal["verified", "unverified"] = "unverified"
    notes: Note = ""


class DataPoint(Base):
    title: Title  # metric name, e.g. "Hedef çiftlik sayısı (Konya)"
    problem_id: int | None = None
    source_id: int | None = None
    value: float | None = Field(None, ge=-1e15, le=1e15)
    unit: Short = ""  # "adet", "TRY/yıl", "%" …
    as_of: IsoDate = None
    status: Status = "assumption"
    source_ref: Short = ""
    notes: Note = ""

    @model_validator(mode="after")
    def _verified_needs_source(self):
        if self.status == "verified" and not (self.source_id or self.source_ref):
            raise ValueError("'verified' veri noktası için kaynak (source_id ya da source_ref) gerekli")
        return self


class Alternative(Base):
    name: Short
    pros: Short = ""
    cons: Short = ""
    cost_note: Short = ""


class Product(Base):
    title: Title
    problem_id: int | None = None
    fit_notes: Note = ""  # problem-solution fit
    feasibility: Literal["unknown", "low", "medium", "high"] = "unknown"
    feasibility_notes: Note = ""
    alternatives: list[Alternative] = Field(default_factory=list, max_length=20)
    prototype_hardware: list[str] = Field(default_factory=list, max_length=60)  # names / soft ids from the hardware inventory
    missing_hardware: list[str] = Field(default_factory=list, max_length=60)
    mvp_requirements: list[str] = Field(default_factory=list, max_length=60)
    simulation_plan: Note = ""
    field_validation_plan: Note = ""
    development_cost: Money | None = None
    maintenance_cost_year: Money | None = None
    status: Literal["concept", "prototype", "mvp", "pilot", "stopped"] = "concept"


class BomItem(Base):
    title: Title  # part name
    product_id: int
    qty: float = Field(1, ge=0, le=1e6)
    unit_cost: float = Field(0, ge=0, le=1e9)
    currency: Cur = "TRY"
    supplier: Short = ""
    status: Literal["owned", "to_buy"] = "to_buy"
    price_status: Status = "assumption"
    source_ref: Short = ""

    @model_validator(mode="after")
    def _verified_needs_source(self):
        if self.price_status == "verified" and not self.source_ref:
            raise ValueError("'verified' fiyat için kaynak (source_ref) gerekli")
        return self


class Risk(Base):
    title: Title
    product_id: int
    category: Literal["technical", "market", "financial", "safety", "regulatory", "operational"] = "technical"
    likelihood: int = Field(3, ge=1, le=5)
    impact: int = Field(3, ge=1, le=5)
    mitigation: Note = ""
    owner: Short = ""
    status: Literal["open", "mitigating", "closed"] = "open"


class FinModel(Base):
    title: Title
    product_id: int | None = None
    inputs: dict = Field(default_factory=dict)  # validated by the finance engine when run
    summary: dict = Field(default_factory=dict)  # last computed key results (provenance computed/scenario)
    notes: Note = ""


ENTITIES = [
    EntitySpec(M, "problem", "vc_problems", Problem, label="Problem", search_fields=("statement", "sector", "customer", "current_solution", "tags"),
               list_columns=("sector", "customer", "frequency", "status")),
    EntitySpec(M, "source", "vc_sources", Source, refs={"problem_id": "vc_problems"}, label="Kaynak", search_fields=("ref", "notes"),
               list_columns=("kind", "date", "verification", "ref")),
    EntitySpec(M, "datapoint", "vc_datapoints", DataPoint, refs={"problem_id": "vc_problems", "source_id": "vc_sources"},
               label="Pazar/araştırma verisi", search_fields=("notes", "source_ref"), list_columns=("value", "unit", "as_of", "status")),
    EntitySpec(M, "product", "vc_products", Product, refs={"problem_id": "vc_problems"}, label="Ürün",
               search_fields=("fit_notes", "mvp_requirements", "feasibility_notes"), list_columns=("feasibility", "status")),
    EntitySpec(M, "bom", "vc_bom", BomItem, refs={"product_id": "vc_products"}, label="BOM satırı",
               list_columns=("qty", "unit_cost", "currency", "status", "price_status")),
    EntitySpec(M, "risk", "vc_risks", Risk, refs={"product_id": "vc_products"}, label="Risk", search_fields=("mitigation",),
               list_columns=("category", "likelihood", "impact", "status")),
    EntitySpec(M, "model", "vc_models", FinModel, refs={"product_id": "vc_products"}, label="Finansal model", list_columns=()),
]
MIGRATIONS = [
    Migration(1, "venture", up=entity_table_sql("vc_problems")
              + entity_table_sql("vc_sources", [("problem_id", "vc_problems", "CASCADE", False)])
              + entity_table_sql("vc_datapoints", [("problem_id", "vc_problems", "CASCADE", False), ("source_id", "vc_sources", "SET NULL", False)])
              + entity_table_sql("vc_products", [("problem_id", "vc_problems", "SET NULL", False)])
              + entity_table_sql("vc_bom", [("product_id", "vc_products", "CASCADE", True)])
              + entity_table_sql("vc_risks", [("product_id", "vc_products", "CASCADE", True)])
              + entity_table_sql("vc_models", [("product_id", "vc_products", "SET NULL", False)]),
              down=drop_sql("vc_models", "vc_risks", "vc_bom", "vc_products", "vc_datapoints", "vc_sources", "vc_problems")),
]
