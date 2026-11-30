"""Two-level translation cache: in-process LRU in front of SQLite.

Key = sha256(prompt_version | model | glossary-term signature | normalised text).
Context lines are deliberately *not* part of the key: the same subtitle line
recurring in a lecture is served from cache even if its neighbours differ.
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path


def make_key(*, prompt_version: str, model: str, glossary_sig: str, text: str,
             profile: str = "balanced") -> str:
    # "balanced" keeps the v0.1 key format so existing cached translations stay valid.
    prof = "" if profile == "balanced" else f"\x1fprofile={profile}"
    raw = f"{prompt_version}\x1f{model}\x1f{glossary_sig}{prof}\x1f{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class CacheHit:
    translation: str
    layer: str  # "memory" | "sqlite"


class TranslationCache:
    def __init__(self, db_path: Path, memory_size: int = 5000, max_entries: int = 0):
        self.db_path = db_path
        self.memory_size = memory_size
        self.max_entries = max_entries  # 0 = unlimited
        self.pruned = 0
        self._puts_since_prune = 0
        self._mem: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()
        self.hits_memory = 0
        self.hits_sqlite = 0
        self.misses = 0
        self.stores = 0
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(db_path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS translations (
                   key TEXT PRIMARY KEY,
                   source TEXT NOT NULL,
                   translation TEXT NOT NULL,
                   model TEXT NOT NULL,
                   prompt_version TEXT NOT NULL,
                   created_at REAL NOT NULL,
                   last_hit_at REAL,
                   hits INTEGER NOT NULL DEFAULT 0
               )"""
        )

    # SQLite calls are sub-millisecond with WAL + synchronous=NORMAL, so they
    # run inline; the lock makes the shared connection safe across threads.
    def get(self, key: str, *, record_miss: bool = True) -> CacheHit | None:
        with self._lock:
            if key in self._mem:
                self._mem.move_to_end(key)
                self.hits_memory += 1
                return CacheHit(self._mem[key], "memory")
            row = self._db.execute(
                "SELECT translation FROM translations WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                if record_miss:
                    self.misses += 1
                return None
            self._db.execute(
                "UPDATE translations SET hits = hits + 1, last_hit_at = ? WHERE key = ?",
                (time.time(), key),
            )
            self._remember(key, row[0])
            self.hits_sqlite += 1
            return CacheHit(row[0], "sqlite")

    def put(self, key: str, *, source: str, translation: str, model: str, prompt_version: str) -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO translations (key, source, translation, model, prompt_version, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET translation = excluded.translation,
                                                  created_at = excluded.created_at""",
                (key, source, translation, model, prompt_version, time.time()),
            )
            self._remember(key, translation)
            self.stores += 1
            self._puts_since_prune += 1
        if self.max_entries and self._puts_since_prune >= 500:
            self.prune()

    def prune(self) -> int:
        """Keep at most max_entries rows: drop the least recently used ones."""
        if not self.max_entries:
            return 0
        with self._lock:
            self._puts_since_prune = 0
            n = self._db.execute("SELECT COUNT(*) FROM translations").fetchone()[0]
            extra = n - self.max_entries
            if extra <= 0:
                return 0
            self._db.execute(
                """DELETE FROM translations WHERE key IN (
                       SELECT key FROM translations
                       ORDER BY COALESCE(last_hit_at, created_at) ASC LIMIT ?)""",
                (extra,),
            )
            self.pruned += extra
            return extra

    def put_memory_only(self, key: str, translation: str) -> None:
        with self._lock:
            self._remember(key, translation)

    def _remember(self, key: str, value: str) -> None:
        if self.memory_size <= 0:
            return
        self._mem[key] = value
        self._mem.move_to_end(key)
        while len(self._mem) > self.memory_size:
            self._mem.popitem(last=False)

    def clear(self) -> int:
        with self._lock:
            n = self._db.execute("SELECT COUNT(*) FROM translations").fetchone()[0]
            self._db.execute("DELETE FROM translations")
            self._mem.clear()
            self.hits_memory = self.hits_sqlite = self.misses = self.stores = 0
        with self._lock:
            self._db.execute("VACUUM")
        return n

    def stats(self) -> dict:
        with self._lock:
            entries = self._db.execute("SELECT COUNT(*) FROM translations").fetchone()[0]
        lookups = self.hits_memory + self.hits_sqlite + self.misses
        hits = self.hits_memory + self.hits_sqlite
        size = self.db_path.stat().st_size if self.db_path.exists() else 0
        return {
            "entries": entries,
            "memory_entries": len(self._mem),
            "memory_capacity": self.memory_size,
            "hits_memory": self.hits_memory,
            "hits_sqlite": self.hits_sqlite,
            "misses": self.misses,
            "stores": self.stores,
            "lookups": lookups,
            "hit_rate": round(hits / lookups, 4) if lookups else None,
            "db_bytes": size,
            "max_entries": self.max_entries,
            "pruned": self.pruned,
        }

    def close(self) -> None:
        with self._lock:
            self._db.close()
