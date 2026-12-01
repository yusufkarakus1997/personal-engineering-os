"""Shared Pydantic building blocks and the entity-table SQL helper for module migrations.

``entity_table_sql`` output for released migrations must never change: the
golden checksum test (tests/backend/eos/test_migration_golden.py) pins it."""
from __future__ import annotations

import datetime as dt
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _iso_date(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    dt.date.fromisoformat(v)
    return v


def _iso_datetime(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    dt.datetime.fromisoformat(v)
    return v


Title = Annotated[str, Field(min_length=1, max_length=200)]
Short = Annotated[str, Field(max_length=200)]
Text = Annotated[str, Field(max_length=20_000)]
Note = Annotated[str, Field(max_length=4000)]
IsoDate = Annotated[str | None, AfterValidator(_iso_date)]
IsoDateTime = Annotated[str | None, AfterValidator(_iso_datetime)]
Tags = Annotated[list[Annotated[str, Field(max_length=80)]], Field(max_length=50)]


def entity_table_sql(table: str, refs: list[tuple[str, str, str, bool]] = ()) -> list[str]:
    """CREATE TABLE (+ indexes) in the entity-engine layout.
    refs: (column, referenced_table, 'CASCADE'|'SET NULL', not_null)."""
    cols = ["id INTEGER PRIMARY KEY"]
    for col, rt, on_delete, not_null in refs:
        cols.append(f"{col} INTEGER{' NOT NULL' if not_null else ''} REFERENCES {rt}(id) ON DELETE {on_delete}")
    cols += ["title TEXT NOT NULL", "data TEXT NOT NULL CHECK(json_valid(data))",
             "provenance TEXT NOT NULL DEFAULT 'user'", "created_at REAL NOT NULL", "updated_at REAL NOT NULL"]
    out = [f"CREATE TABLE {table} ({', '.join(cols)})"]
    out += [f"CREATE INDEX {table}_{col} ON {table}({col})" for col, *_ in refs]
    return out


def drop_sql(*tables: str) -> list[str]:
    return [f"DROP TABLE IF EXISTS {t}" for t in tables]
