"""Shared platform services: audit log, error reports, event bus, notifications,
unified search index and key/value configuration. All live in the OS database
(module "core")."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections import defaultdict
from typing import Callable

from .db import Migration, OsDb

log = logging.getLogger("ult.os")

CORE_MIGRATIONS = [
    Migration(1, "platform", up=[
        """CREATE TABLE audit_log (id INTEGER PRIMARY KEY, ts REAL NOT NULL, actor TEXT NOT NULL, module TEXT NOT NULL,
            action TEXT NOT NULL, kind TEXT, entity_id INTEGER, summary TEXT NOT NULL DEFAULT '')""",
        "CREATE INDEX audit_ts ON audit_log(ts)",
        """CREATE TABLE error_reports (id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, path TEXT NOT NULL,
            exc_type TEXT NOT NULL, message TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 1,
            first_ts REAL NOT NULL, last_ts REAL NOT NULL, resolved INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE events (id INTEGER PRIMARY KEY, ts REAL NOT NULL, topic TEXT NOT NULL, module TEXT NOT NULL,
            payload TEXT NOT NULL CHECK(json_valid(payload)))""",
        "CREATE INDEX events_ts ON events(ts)",
        """CREATE TABLE notifications (id INTEGER PRIMARY KEY, ts REAL NOT NULL, level TEXT NOT NULL
            CHECK(level IN ('info','success','warning','error')), module TEXT NOT NULL, title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '', link TEXT, read_at REAL)""",
        """CREATE VIRTUAL TABLE search_fts USING fts5(module UNINDEXED, kind UNINDEXED, entity_id UNINDEXED,
            title, body, tokenize='unicode61 remove_diacritics 2')""",
        """CREATE TABLE os_config (module TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL CHECK(json_valid(value)),
            updated_at REAL NOT NULL, PRIMARY KEY (module, key))""",
    ], down=["DROP TABLE os_config", "DROP TABLE search_fts", "DROP TABLE notifications", "DROP TABLE events",
             "DROP TABLE error_reports", "DROP TABLE audit_log"]),
]

AUDIT_KEEP = 50_000
EVENTS_KEEP = 20_000
_SECRETISH = re.compile(r"(?i)(token|secret|password|api[_-]?key)\s*[=:]\s*\S+")


def scrub(text: str, limit: int = 300) -> str:
    """Short, secret-free text for logs/reports."""
    return _SECRETISH.sub(r"\1=***", str(text or ""))[:limit]


class Audit:
    def __init__(self, db: OsDb):
        self.db = db
        self._n = 0

    def record(self, actor: str, module: str, action: str, kind: str | None = None, entity_id: int | None = None,
               summary: str = "") -> None:
        self.db.execute("INSERT INTO audit_log (ts, actor, module, action, kind, entity_id, summary) VALUES (?,?,?,?,?,?,?)",
                        (time.time(), actor or "system", module, action, kind, entity_id, scrub(summary, 200)))
        self._n += 1
        if self._n % 500 == 0:
            self.db.execute("DELETE FROM audit_log WHERE id <= (SELECT MAX(id) FROM audit_log) - ?", (AUDIT_KEEP,))

    def recent(self, limit: int = 100, module: str | None = None) -> list[dict]:
        if module:
            return self.db.q("SELECT * FROM audit_log WHERE module=? ORDER BY id DESC LIMIT ?", (module, limit))
        return self.db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))

    def report_error(self, path: str, exc: BaseException) -> None:
        etype = type(exc).__name__
        msg = scrub(str(exc), 300)
        # group by route shape (numbers removed) + type + first line
        shape = re.sub(r"\d+", "N", path or "")[:200]
        fp = hashlib.sha256(f"{shape}|{etype}|{msg.splitlines()[0] if msg else ''}".encode()).hexdigest()[:20]
        now = time.time()
        try:
            self.db.execute(
                "INSERT INTO error_reports (fingerprint, path, exc_type, message, first_ts, last_ts) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(fingerprint) DO UPDATE SET count=count+1, last_ts=excluded.last_ts, resolved=0",
                (fp, shape, etype, msg, now, now))
        except Exception:  # pragma: no cover - never let error reporting raise
            log.exception("could not store error report")

    def errors(self, include_resolved: bool = False) -> list[dict]:
        where = "" if include_resolved else "WHERE resolved=0"
        return self.db.q(f"SELECT * FROM error_reports {where} ORDER BY last_ts DESC LIMIT 200")


class EventBus:
    """In-process publish/subscribe. Every event is also stored (bounded).
    Handlers run synchronously and must be quick; a failing handler is logged,
    never propagated to the publisher."""

    def __init__(self, db: OsDb):
        self.db = db
        self._subs: dict[str, list[Callable[[str, dict], None]]] = defaultdict(list)
        self._lock = threading.Lock()
        self._n = 0

    def subscribe(self, prefix: str, fn: Callable[[str, dict], None]) -> None:
        with self._lock:
            self._subs[prefix].append(fn)

    def publish(self, topic: str, payload: dict | None = None, *, module: str | None = None, store: bool = True) -> None:
        payload = payload or {}
        module = module or topic.split(".", 1)[0]
        if store:
            self.db.execute("INSERT INTO events (ts, topic, module, payload) VALUES (?,?,?,?)",
                            (time.time(), topic, module, json.dumps(payload, ensure_ascii=False, default=str)[:4000]))
            self._n += 1
            if self._n % 500 == 0:
                self.db.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (EVENTS_KEEP,))
        with self._lock:
            handlers = [fn for p, fns in self._subs.items() if topic.startswith(p) for fn in fns]
        for fn in handlers:
            try:
                fn(topic, payload)
            except Exception:
                log.exception("event handler failed for %s", topic)

    def recent(self, limit: int = 100, since: float | None = None, module: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE 1=1", []
        if since is not None:
            sql += " AND ts >= ?"
            args.append(since)
        if module:
            sql += " AND module = ?"
            args.append(module)
        rows = self.db.q(sql + " ORDER BY id DESC LIMIT ?", (*args, limit))
        for r in rows:
            r["payload"] = json.loads(r["payload"])
        return rows


class Notifications:
    def __init__(self, db: OsDb):
        self.db = db

    def add(self, module: str, title: str, body: str = "", level: str = "info", link: str | None = None) -> int:
        if link and not re.fullmatch(r"#/[\w/\-]{0,120}", link):
            link = None  # only in-app hash links
        cur = self.db.execute("INSERT INTO notifications (ts, level, module, title, body, link) VALUES (?,?,?,?,?,?)",
                              (time.time(), level, module, title[:200], body[:1000], link))
        return cur.lastrowid

    def list(self, unread_only: bool = False, limit: int = 100) -> list[dict]:
        where = "WHERE read_at IS NULL" if unread_only else ""
        return self.db.q(f"SELECT * FROM notifications {where} ORDER BY id DESC LIMIT ?", (limit,))

    def mark_read(self, ids: list[int] | None = None) -> int:
        now = time.time()
        if ids:
            marks = ",".join("?" * len(ids))
            return self.db.execute(f"UPDATE notifications SET read_at=? WHERE read_at IS NULL AND id IN ({marks})",
                                   (now, *ids)).rowcount
        return self.db.execute("UPDATE notifications SET read_at=? WHERE read_at IS NULL", (now,)).rowcount

    def unread(self) -> int:
        return self.db.scalar("SELECT COUNT(*) FROM notifications WHERE read_at IS NULL") or 0


def fts_terms(text: str, max_terms: int = 10) -> str:
    """Safe FTS5 MATCH string: quoted tokens OR-ed, prefix match for longer words."""
    words = re.findall(r"[\wçğıöşüÇĞİÖŞÜ]+", (text or "").lower())[:max_terms]
    parts = []
    for w in words:
        w = w.replace('"', "")
        if not w:
            continue
        parts.append(f'"{w}"*' if len(w) >= 3 else f'"{w}"')
    return " OR ".join(parts)


class SearchIndex:
    def __init__(self, db: OsDb):
        self.db = db

    def put(self, con, module: str, kind: str, entity_id: int, title: str, body: str) -> None:
        """Called inside the writer's transaction (``con``)."""
        con.execute("DELETE FROM search_fts WHERE module=? AND kind=? AND entity_id=?", (module, kind, entity_id))
        con.execute("INSERT INTO search_fts (module, kind, entity_id, title, body) VALUES (?,?,?,?,?)",
                    (module, kind, entity_id, title[:500], body[:20000]))

    def remove(self, con, module: str, kind: str, entity_id: int) -> None:
        con.execute("DELETE FROM search_fts WHERE module=? AND kind=? AND entity_id=?", (module, kind, entity_id))

    def search(self, q: str, limit: int = 20, modules: list[str] | None = None) -> list[dict]:
        match = fts_terms(q)
        if not match:
            return []
        sql = ("SELECT module, kind, entity_id, title, snippet(search_fts, 4, '[', ']', '…', 12) AS snippet, "
               "bm25(search_fts, 0, 0, 0, 3.0, 1.0) AS score FROM search_fts WHERE search_fts MATCH ?")
        args: list = [match]
        if modules:
            sql += f" AND module IN ({','.join('?' * len(modules))})"
            args += modules
        return self.db.q(sql + " ORDER BY score LIMIT ?", (*args, limit))


class Config:
    def __init__(self, db: OsDb):
        self.db = db

    def get(self, module: str, key: str, default=None):
        r = self.db.q1("SELECT value FROM os_config WHERE module=? AND key=?", (module, key))
        return json.loads(r["value"]) if r else default

    def set(self, module: str, key: str, value) -> None:
        self.db.execute("INSERT INTO os_config VALUES (?,?,?,?) ON CONFLICT(module, key) DO UPDATE SET value=excluded.value, "
                        "updated_at=excluded.updated_at", (module, key, json.dumps(value, ensure_ascii=False), time.time()))

    def all(self, module: str) -> dict:
        return {r["key"]: json.loads(r["value"]) for r in self.db.q("SELECT key, value FROM os_config WHERE module=?", (module,))}
