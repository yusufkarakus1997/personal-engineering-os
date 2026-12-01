"""Engineering OS core: migrations/rollback/backup, entity engine, search, audit, units."""
from __future__ import annotations

import math
import sqlite3

import pytest
from hypothesis import given, settings as hsettings, strategies as st
from pydantic import BaseModel, Field

from backend.core.db import Migration, MigrationError, OsDb
from backend.core.entities import Entities, EntityError, EntitySpec
from backend.core.platform import CORE_MIGRATIONS, Audit, EventBus, Notifications, SearchIndex, fts_terms, scrub
from backend.core.units import DimensionError, Q, parse_unit

T_MIGS = [
    Migration(1, "init", up=[
        "CREATE TABLE t_proj (id INTEGER PRIMARY KEY, title TEXT NOT NULL, data TEXT NOT NULL CHECK(json_valid(data)), "
        "provenance TEXT NOT NULL DEFAULT 'user', created_at REAL NOT NULL, updated_at REAL NOT NULL)",
        "CREATE TABLE t_task (id INTEGER PRIMARY KEY, proj_id INTEGER NOT NULL REFERENCES t_proj(id) ON DELETE CASCADE, "
        "title TEXT NOT NULL, data TEXT NOT NULL CHECK(json_valid(data)), provenance TEXT NOT NULL DEFAULT 'user', "
        "created_at REAL NOT NULL, updated_at REAL NOT NULL)",
    ], down=["DROP TABLE t_task", "DROP TABLE t_proj"]),
    Migration(2, "index", up=["CREATE INDEX t_task_proj ON t_task(proj_id)"], down=["DROP INDEX t_task_proj"]),
]


class Proj(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field("", max_length=2000)


class Task(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=1, max_length=200)
    proj_id: int
    hours: float = Field(0, ge=0, le=1000)
    tags: list[str] = Field(default_factory=list, max_length=20)


def make(tmp_path):
    db = OsDb(tmp_path / "os.sqlite3")
    db.migrate({"core": CORE_MIGRATIONS, "t": T_MIGS})
    audit, events, search = Audit(db), EventBus(db), SearchIndex(db)
    ent = Entities(db, audit, events, search)
    ent.register(EntitySpec("t", "proj", "t_proj", Proj, search_fields=("goal",)))
    ent.register(EntitySpec("t", "task", "t_task", Task, refs={"proj_id": "t_proj"}, search_fields=("tags",)))
    return db, ent, audit, events, search


# ----------------------------------------------------------------- migrations
def test_migrations_versioned_idempotent_and_checksummed(tmp_path):
    db, *_ = make(tmp_path)
    assert db.versions() == {"core": 1, "t": 2}
    assert db.migrate({"core": CORE_MIGRATIONS, "t": T_MIGS}) == []  # idempotent
    changed = [T_MIGS[0], Migration(2, "index", up=["CREATE INDEX x ON t_task(title)"])]
    with pytest.raises(MigrationError, match="changed after it was applied"):
        db.migrate({"t": changed})
    with pytest.raises(MigrationError, match="without gaps"):
        db.migrate({"u": [Migration(2, "x", up=["SELECT 1"])]})
    assert db.integrity()["ok"]


def test_pre_migration_backup_and_rollback(tmp_path):
    db = OsDb(tmp_path / "os.sqlite3")
    db.migrate({"core": CORE_MIGRATIONS, "t": T_MIGS[:1]})
    db.execute("INSERT INTO t_proj (title, data, created_at, updated_at) VALUES ('p', '{}', 0, 0)")
    applied = db.migrate({"core": CORE_MIGRATIONS, "t": T_MIGS})
    assert applied == ["t:2"]
    assert db.last_backup is not None and db.last_backup.exists()
    # the backup holds the pre-migration state (v1, with the row)
    b = sqlite3.connect(db.last_backup)
    assert b.execute("SELECT MAX(version) FROM module_migrations WHERE module='t'").fetchone()[0] == 1
    assert b.execute("SELECT COUNT(*) FROM t_proj").fetchone()[0] == 1
    b.close()
    assert db.rollback("t", T_MIGS, 1) == [2]
    assert db.versions()["t"] == 1
    assert db.scalar("SELECT COUNT(*) FROM sqlite_master WHERE name='t_task_proj'") == 0
    assert db.rollback("t", T_MIGS, 0) == [1]
    assert "t" not in db.versions()
    assert db.scalar("SELECT COUNT(*) FROM sqlite_master WHERE name='t_proj'") == 0
    # forward again works after rollback
    assert db.migrate({"t": T_MIGS}) == ["t:1", "t:2"]


def test_rollback_without_down_refuses(tmp_path):
    db = OsDb(tmp_path / "os.sqlite3")
    migs = [Migration(1, "x", up=["CREATE TABLE z (a)"])]
    db.migrate({"z": migs})
    with pytest.raises(MigrationError, match="no down SQL"):
        db.rollback("z", migs, 0)


# ------------------------------------------------------------------- entities
def test_entity_crud_refs_cascade_search_and_audit(tmp_path):
    db, ent, audit, events, search = make(tmp_path)
    p = ent.create("t", "proj", {"title": "Farmerbot", "goal": "autonomous weeding"}, actor="studio")
    assert p["provenance"] == "user" and p["goal"] == "autonomous weeding"
    t = ent.create("t", "task", {"title": "EKF tuning", "proj_id": p["id"], "hours": 3, "tags": ["kalman"]})
    with pytest.raises(EntityError) as e:
        ent.create("t", "task", {"title": "orphan", "proj_id": 999})
    assert e.value.code == "invalid_reference"
    with pytest.raises(EntityError) as e:
        ent.create("t", "task", {"title": "bad", "proj_id": p["id"], "hours": -1})
    assert e.value.code == "invalid_entity"
    with pytest.raises(EntityError):
        ent.create("t", "proj", {"title": "x", "unknown_field": 1})  # extra fields rejected
    upd = ent.update("t", "task", t["id"], {"hours": 5})
    assert upd["hours"] == 5 and upd["tags"] == ["kalman"]
    assert [h["title"] for h in search.search("kalman")] == ["EKF tuning"]
    assert search.search("weeding")[0]["kind"] == "proj"
    assert ent.list("t", "task", filters={"proj_id": p["id"]})[0]["id"] == t["id"]
    ent.delete("t", "proj", p["id"], actor="token")
    assert ent.list("t", "task") == []  # ON DELETE CASCADE
    assert search.search("kalman") == []  # child index rows removed too
    actions = [(a["action"], a["kind"], a["actor"]) for a in audit.recent()]
    assert ("create", "proj", "studio") in actions and ("delete", "proj", "token") in actions
    assert any(e["topic"] == "t.task.created" for e in events.recent())
    assert db.integrity()["ok"]


def test_export_import_roundtrip_remaps_ids_and_is_atomic(tmp_path):
    db, ent, *_ = make(tmp_path)
    p = ent.create("t", "proj", {"title": "A"})
    ent.create("t", "task", {"title": "a1", "proj_id": p["id"], "tags": ["x"]})
    ent.create("t", "task", {"title": "a2", "proj_id": p["id"]})
    doc = ent.export("t", 2)
    assert doc["format"] == "ult-os-export/1" and len(doc["entities"]["task"]) == 2
    res = ent.import_("t", doc)
    assert res["imported"] == {"proj": 1, "task": 2}
    projs = ent.list("t", "proj")
    assert len(projs) == 2
    new = [x for x in projs if x["id"] != p["id"]][0]
    assert new["provenance"] == "user"  # kept from the file
    assert sorted(x["title"] for x in ent.list("t", "task", filters={"proj_id": new["id"]})) == ["a1", "a2"]
    # one invalid record -> nothing written
    bad = ent.export("t", 2)
    bad["entities"]["task"].append({"id": 99, "title": "bad", "proj_id": p["id"], "hours": "lots"})
    before = ent.count("t", "task")
    with pytest.raises(EntityError):
        ent.import_("t", bad)
    assert ent.count("t", "task") == before
    # a reference to a record that is not in the file is rejected
    dangling = {"format": "ult-os-export/1", "module": "t", "entities": {"task": [{"id": 1, "title": "d", "proj_id": 4242}]}}
    with pytest.raises(EntityError, match="missing from the file"):
        ent.import_("t", dangling)
    with pytest.raises(EntityError):
        ent.import_("t", {"format": "something-else", "module": "t"})


# ------------------------------------------------------------- notifications
def test_notifications_and_scrub(tmp_path):
    db, *_ = make(tmp_path)
    n = Notifications(db)
    n.add("core", "hello", link="#/today")
    n.add("core", "evil", link="javascript:alert(1)")
    items = n.list()
    assert {i["title"]: i["link"] for i in items} == {"hello": "#/today", "evil": None}
    assert n.unread() == 2 and n.mark_read() == 2 and n.unread() == 0
    assert "abc123" not in scrub("token=abc123 failed")


def test_fts_terms_is_injection_safe(tmp_path):
    db, ent, _, _, search = make(tmp_path)
    ent.create("t", "proj", {"title": "Kalman filtresi", "goal": "durum kestirimi"})
    for q in ['" OR 1=1 --', "NEAR(", "kalman AND", "*", "'; DROP TABLE t_proj; --", "çğış"]:
        search.search(q)  # must never raise
    assert fts_terms('a"b') == '"a" OR "b"'  # quotes split tokens; never reach FTS syntax
    assert search.search("kestirim")[0]["title"] == "Kalman filtresi"  # prefix match


# ---------------------------------------------------------------------- units
def test_units_conversions_and_mismatches():
    assert Q.of(2.5, "Ah").to("mAh") == pytest.approx(2500)
    assert Q.of(36, "km/h").to("m/s") == pytest.approx(10)
    assert (Q.of(12, "V") * Q.of(2, "A")).to("W") == pytest.approx(24)
    assert (Q.of(24, "W") * Q.of(2, "h")).to("Wh") == pytest.approx(48)
    assert Q.of(3000, "rpm").to("rad/s") == pytest.approx(314.159, rel=1e-4)
    assert Q.of(1, "MB/s").to("Mbit/s") == pytest.approx(8)
    with pytest.raises(DimensionError):
        Q.of(1, "W") + Q.of(1, "Wh")
    with pytest.raises(DimensionError):
        Q.of(100, "TRY") + Q.of(5, "USD")
    with pytest.raises(DimensionError):
        Q.of(1, "N*m").to("J/s")
    with pytest.raises(DimensionError):
        parse_unit("furlong")
    with pytest.raises(DimensionError):
        Q.of(float("nan"), "m")
    assert (Q.of(100, "TRY") / Q.of(4, "1")).to("TRY") == 25
    assert float(Q.of(50, "%")) == 0.5


@hsettings(max_examples=200, deadline=None)
@given(st.floats(-1e9, 1e9, allow_nan=False), st.floats(-1e9, 1e9, allow_nan=False),
       st.sampled_from(["m", "km", "mm", "in", "ft"]))
def test_units_addition_is_unit_independent(a, b, unit):
    s = Q.of(a, unit) + Q.of(b, unit)
    assert s.to(unit) == pytest.approx(a + b, rel=1e-9, abs=1e-6)
    assert s.to("m") == pytest.approx(Q.of(a, unit).to("m") + Q.of(b, unit).to("m"), rel=1e-9, abs=1e-6)


@hsettings(max_examples=100, deadline=None)
@given(st.floats(1e-6, 1e6), st.floats(1e-6, 1e6))
def test_units_power_energy_time_consistency(p_w, t_h):
    e = Q.of(p_w, "W") * Q.of(t_h, "h")
    assert e.to("Wh") == pytest.approx(p_w * t_h, rel=1e-9)
    assert (e / Q.of(t_h, "h")).to("W") == pytest.approx(p_w, rel=1e-9)
    assert math.isclose(e.to("J"), p_w * t_h * 3600, rel_tol=1e-9)
