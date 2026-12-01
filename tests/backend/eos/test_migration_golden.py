"""Released migrations must never change (a changed migration would refuse to start on
the user's existing database). New schema changes = new migration versions.
To release a new migration, add its checksum to migration_checksums.json."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from backend.core.db import OsDb
from backend.core.platform import CORE_MIGRATIONS
from backend.core.bootstrap import migration_plan
from backend.modules.catalog import MODULES

GOLDEN = json.loads((Path(__file__).parent / "migration_checksums.json").read_text())


def test_released_migrations_are_frozen():
    current = {"core": {str(m.version): m.checksum for m in CORE_MIGRATIONS}}
    for mod in MODULES:
        current[mod.name] = {str(m.version): m.checksum for m in mod.migrations}
    for module, versions in GOLDEN.items():
        assert module in current, f"module {module} disappeared"
        for v, checksum in versions.items():
            assert current[module].get(v) == checksum, f"{module} migration {v} changed after release"
    for module, versions in current.items():
        unreleased = set(versions) - set(GOLDEN.get(module, {}))
        assert not unreleased, f"add {module} {sorted(unreleased)} to migration_checksums.json when releasing"


def test_every_module_migrates_rolls_back_and_migrates_again(tmp_path):
    db = OsDb(tmp_path / "os.sqlite3")
    plan = migration_plan(MODULES)
    db.migrate(plan)
    for mod in MODULES:
        tables_before = {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
        assert db.versions()[mod.name] == len(mod.migrations)
        db.rollback(mod.name, mod.migrations, 0)
        assert mod.name not in db.versions()
        for e in mod.entities:
            assert db.scalar("SELECT COUNT(*) FROM sqlite_master WHERE name=?", (e.table,)) == 0
        db.migrate(plan)
        tables_after = {r["name"] for r in db.q("SELECT name FROM sqlite_master WHERE type='table'")}
        assert tables_after == tables_before
    assert db.integrity()["ok"]


def test_entity_specs_match_migrated_tables(tmp_path):
    db = OsDb(tmp_path / "os.sqlite3")
    db.migrate(migration_plan(MODULES))
    for mod in MODULES:
        for e in mod.entities:
            cols = {r["name"] for r in db.q(f"PRAGMA table_info({e.table})")}
            assert {"id", "title", "data", "provenance", "created_at", "updated_at"} <= cols, e.table
            assert set(e.refs) <= cols, f"{e.table} lacks ref columns {set(e.refs) - cols}"
            fks = {r["from"]: r["table"] for r in db.q(f"PRAGMA foreign_key_list({e.table})")}
            assert fks == e.refs, f"{e.table}: foreign keys {fks} != spec refs {e.refs}"


def test_v1_library_is_not_touched(tmp_path):
    """The OS database is a separate file; V1 data stays byte-identical."""
    lib = tmp_path / "library.sqlite3"
    con = sqlite3.connect(lib)
    con.execute("CREATE TABLE t (x)")
    con.commit()
    con.close()
    before = lib.read_bytes()
    db = OsDb(tmp_path / "engineering_os.sqlite3")
    db.migrate(migration_plan(MODULES))
    db.close()
    assert lib.read_bytes() == before
