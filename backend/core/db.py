"""Engineering OS database: data/engineering_os.sqlite3 (separate from the V1 library).

Per-module versioned migrations with up/down SQL, checksums, automatic
pre-migration backups and rollback. Foreign keys are enforced.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("ult.os.db")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    up: list[str]
    down: list[str] = field(default_factory=list)

    @property
    def checksum(self) -> str:
        return hashlib.sha256(("\n;\n".join(self.up)).encode()).hexdigest()[:16]


class MigrationError(RuntimeError):
    pass


CORE_MODULE = "core"


class OsDb:
    """Thread-safe SQLite wrapper. All writes go through ``tx()``."""

    def __init__(self, path: Path, backup_dir: Path | None = None, keep_backups: int = 10):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir = backup_dir or self.path.parent / "os_backups"
        self.keep_backups = keep_backups
        self.lock = threading.RLock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("""CREATE TABLE IF NOT EXISTS module_migrations (
            module TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, checksum TEXT NOT NULL,
            applied_at REAL NOT NULL, PRIMARY KEY (module, version))""")
        self.last_backup: Path | None = None

    # ------------------------------------------------------------- basics
    def close(self) -> None:
        with self.lock:
            self._db.close()

    @contextmanager
    def tx(self):
        with self.lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            else:
                self._db.execute("COMMIT")

    def q(self, sql: str, args: tuple | list = ()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self._db.execute(sql, args).fetchall()]

    def q1(self, sql: str, args: tuple | list = ()) -> dict | None:
        with self.lock:
            r = self._db.execute(sql, args).fetchone()
            return dict(r) if r else None

    def scalar(self, sql: str, args: tuple | list = ()):
        with self.lock:
            r = self._db.execute(sql, args).fetchone()
            return r[0] if r else None

    def execute(self, sql: str, args: tuple | list = ()) -> sqlite3.Cursor:
        """Single autocommitted statement (use tx() for multi-statement writes)."""
        with self.lock:
            return self._db.execute(sql, args)

    # ---------------------------------------------------------- migrations
    def versions(self) -> dict[str, int]:
        rows = self.q("SELECT module, MAX(version) AS v FROM module_migrations GROUP BY module")
        return {r["module"]: r["v"] for r in rows}

    def applied(self, module: str) -> list[dict]:
        return self.q("SELECT version, name, checksum, applied_at FROM module_migrations WHERE module=? ORDER BY version",
                      (module,))

    def _has_user_tables(self) -> bool:
        n = self.scalar("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                        "AND name <> 'module_migrations'")
        return bool(n)

    def pending(self, plan: dict[str, list[Migration]]) -> list[tuple[str, Migration]]:
        current = self.versions()
        out = []
        for module, migs in plan.items():
            self._check_sequence(module, migs)
            done = {r["version"]: r for r in self.applied(module)}
            for m in migs:
                rec = done.get(m.version)
                if rec is not None:
                    if rec["checksum"] != m.checksum:
                        raise MigrationError(
                            f"{module} migration {m.version} ({m.name}) changed after it was applied "
                            f"(checksum {rec['checksum']} != {m.checksum}); write a new migration instead")
                    continue
                if m.version <= current.get(module, 0):
                    raise MigrationError(f"{module} migration {m.version} is older than the applied version")
                out.append((module, m))
        return out

    @staticmethod
    def _check_sequence(module: str, migs: list[Migration]) -> None:
        versions = [m.version for m in migs]
        if versions != list(range(1, len(migs) + 1)):
            raise MigrationError(f"{module}: migration versions must be 1..n without gaps, got {versions}")

    def migrate(self, plan: dict[str, list[Migration]]) -> list[str]:
        """Apply every pending migration (each in its own transaction). Returns 'module:version' list."""
        todo = self.pending(plan)
        if not todo:
            return []
        if self._has_user_tables():
            self.backup(f"pre-migrate-{'-'.join(f'{mod}{m.version}' for mod, m in todo)[:80]}")
        done = []
        for module, m in todo:
            with self.tx() as db:
                for stmt in m.up:
                    db.execute(stmt)
                db.execute("INSERT INTO module_migrations VALUES (?,?,?,?,?)",
                           (module, m.version, m.name, m.checksum, time.time()))
            done.append(f"{module}:{m.version}")
            log.info("os db: applied %s migration %d (%s)", module, m.version, m.name)
        return done

    def rollback(self, module: str, migs: list[Migration], to_version: int) -> list[int]:
        """Undo migrations of ``module`` newer than ``to_version`` (down SQL, newest first)."""
        current = self.versions().get(module, 0)
        if to_version < 0 or to_version >= current:
            return []
        by_v = {m.version: m for m in migs}
        self.backup(f"pre-rollback-{module}-to{to_version}")
        undone = []
        for v in range(current, to_version, -1):
            m = by_v.get(v)
            if m is None or not m.down:
                raise MigrationError(f"{module} migration {v} has no down SQL; restore a backup instead")
            with self.tx() as db:
                db.execute("PRAGMA defer_foreign_keys=ON")
                for stmt in m.down:
                    db.execute(stmt)
                db.execute("DELETE FROM module_migrations WHERE module=? AND version=?", (module, v))
            undone.append(v)
        return undone

    # --------------------------------------------------------- integrity
    def integrity(self) -> dict:
        with self.lock:
            quick = self._db.execute("PRAGMA quick_check").fetchone()[0]
            fk = self._db.execute("PRAGMA foreign_key_check").fetchall()
        return {"quick_check": quick, "foreign_key_violations": len(fk), "ok": quick == "ok" and not fk}

    # ------------------------------------------------------------ backups
    def backup(self, label: str = "manual") -> Path:
        """Consistent copy with the SQLite backup API (safe while the app runs)."""
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in label)[:90]
        out = self.backup_dir / f"{self.path.stem}.{time.strftime('%Y%m%d_%H%M%S')}.{safe}.sqlite3"
        n = 1
        while out.exists():
            out = out.with_name(out.name.replace(".sqlite3", f".{n}.sqlite3"))
            n += 1
        with self.lock:
            dst = sqlite3.connect(str(out))
            try:
                self._db.backup(dst)
            finally:
                dst.close()
        out.chmod(0o600)
        self.last_backup = out
        self._prune_backups()
        return out

    def _prune_backups(self) -> None:
        files = sorted(self.backup_dir.glob(f"{self.path.stem}.*.sqlite3"), key=lambda p: p.stat().st_mtime)
        for p in files[:-self.keep_backups]:
            p.unlink(missing_ok=True)

    def backups(self) -> list[dict]:
        if not self.backup_dir.exists():
            return []
        files = sorted(self.backup_dir.glob(f"{self.path.stem}.*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"name": p.name, "bytes": p.stat().st_size, "mtime": p.stat().st_mtime} for p in files]

    def size_bytes(self) -> int:
        return self.path.stat().st_size if self.path.exists() else 0
