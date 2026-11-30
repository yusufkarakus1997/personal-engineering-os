"""Personal lecture library (v0.4.0): courses, lessons, timestamped
transcripts, user notes and generated lecture notes.

Separate SQLite file (data/library.sqlite3) with a small versioned migration
runner, so later phases (knowledge base, quizzes, dashboard) can evolve the
schema safely. Everything stays on this machine.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE courses (
        id INTEGER PRIMARY KEY,
        platform TEXT NOT NULL,
        slug TEXT NOT NULL,
        title TEXT,
        created_at REAL NOT NULL,
        UNIQUE(platform, slug)
    );
    CREATE TABLE lessons (
        id INTEGER PRIMARY KEY,
        course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
        external_id TEXT NOT NULL,
        title TEXT,
        url_path TEXT,
        duration_s REAL,
        watch_seconds REAL NOT NULL DEFAULT 0,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE(course_id, external_id)
    );
    CREATE TABLE transcript_segments (
        id INTEGER PRIMARY KEY,
        lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        start REAL NOT NULL,
        end REAL,
        en TEXT NOT NULL,
        tr TEXT,
        created_at REAL NOT NULL,
        UNIQUE(lesson_id, start, en)
    );
    CREATE INDEX idx_segments_lesson ON transcript_segments(lesson_id, start);
    CREATE TABLE user_notes (
        id INTEGER PRIMARY KEY,
        lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        t REAL NOT NULL,
        text TEXT NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE lecture_notes (
        id INTEGER PRIMARY KEY,
        lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        status TEXT NOT NULL,           -- queued | running | paused | done | failed
        model TEXT,
        prompt_version TEXT,
        source_hash TEXT,
        content_json TEXT,
        markdown TEXT,
        stats_json TEXT,
        error TEXT,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE INDEX idx_notes_lesson ON lecture_notes(lesson_id, created_at);
    """),
]

SCHEMA_VERSION = MIGRATIONS[-1][0]


class Library:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(db_path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self.migrate()

    # ------------------------------------------------------------ schema
    def schema_version(self) -> int:
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL, applied_at REAL NOT NULL)")
            row = self._db.execute("SELECT MAX(version) FROM schema_version").fetchone()
            return row[0] or 0

    def migrate(self) -> list[int]:
        applied = []
        with self._lock:
            current = self.schema_version()
            for version, sql in MIGRATIONS:
                if version <= current:
                    continue
                self._db.execute("BEGIN")
                try:
                    for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                        self._db.execute(stmt)
                    self._db.execute("INSERT INTO schema_version VALUES (?, ?)", (version, time.time()))
                    self._db.execute("COMMIT")
                except Exception:
                    self._db.execute("ROLLBACK")
                    raise
                applied.append(version)
        return applied

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------- sessions
    def upsert_lesson(self, *, platform: str, course_slug: str, course_title: str | None,
                      lesson_external_id: str, lesson_title: str | None, url_path: str | None,
                      duration_s: float | None) -> int:
        now = time.time()
        with self._lock:
            self._db.execute(
                """INSERT INTO courses (platform, slug, title, created_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT(platform, slug) DO UPDATE SET title = COALESCE(excluded.title, courses.title)""",
                (platform, course_slug, course_title, now))
            course_id = self._db.execute("SELECT id FROM courses WHERE platform = ? AND slug = ?",
                                         (platform, course_slug)).fetchone()[0]
            self._db.execute(
                """INSERT INTO lessons (course_id, external_id, title, url_path, duration_s, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(course_id, external_id) DO UPDATE SET
                       title = COALESCE(excluded.title, lessons.title),
                       url_path = COALESCE(excluded.url_path, lessons.url_path),
                       duration_s = COALESCE(excluded.duration_s, lessons.duration_s),
                       updated_at = excluded.updated_at""",
                (course_id, lesson_external_id, lesson_title, url_path, duration_s, now, now))
            return self._db.execute("SELECT id FROM lessons WHERE course_id = ? AND external_id = ?",
                                    (course_id, lesson_external_id)).fetchone()[0]

    def add_watch_seconds(self, lesson_id: int, seconds: float) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self._db.execute("UPDATE lessons SET watch_seconds = watch_seconds + ?, updated_at = ? WHERE id = ?",
                             (min(seconds, 3600.0), time.time(), lesson_id))

    def add_segments(self, lesson_id: int, segments: list[dict]) -> int:
        """Insert or update segments; (lesson, start, en) is unique. Returns rows written."""
        now = time.time()
        n = 0
        with self._lock:
            self._db.execute("BEGIN")
            try:
                for s in segments:
                    start = round(float(s["start"]), 3)
                    near = self._db.execute(
                        "SELECT id FROM transcript_segments WHERE lesson_id = ? AND en = ? AND ABS(start - ?) < 1.0 AND start != ?",
                        (lesson_id, s["en"], start, start)).fetchone()
                    if near:  # same line logged twice a few ms apart: update, don't duplicate
                        cur = self._db.execute(
                            "UPDATE transcript_segments SET end = COALESCE(?, end), tr = COALESCE(?, tr) WHERE id = ?",
                            (s.get("end"), s.get("tr"), near[0]))
                        n += cur.rowcount
                        continue
                    cur = self._db.execute(
                        """INSERT INTO transcript_segments (lesson_id, start, end, en, tr, created_at)
                           VALUES (?, ?, ?, ?, ?, ?)
                           ON CONFLICT(lesson_id, start, en) DO UPDATE SET
                               end = COALESCE(excluded.end, transcript_segments.end),
                               tr = COALESCE(excluded.tr, transcript_segments.tr)""",
                        (lesson_id, start, s.get("end"), s["en"], s.get("tr"), now))
                    n += cur.rowcount
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return n

    # ------------------------------------------------------------ reads
    def lessons(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                """SELECT l.id, l.external_id, l.title, l.url_path, l.duration_s, l.watch_seconds, l.updated_at,
                          c.platform, c.slug AS course_slug, c.title AS course_title,
                          (SELECT COUNT(*) FROM transcript_segments s WHERE s.lesson_id = l.id) AS segments,
                          (SELECT COUNT(*) FROM user_notes u WHERE u.lesson_id = l.id) AS user_notes,
                          (SELECT status FROM lecture_notes n WHERE n.lesson_id = l.id ORDER BY n.id DESC LIMIT 1) AS notes_status
                   FROM lessons l JOIN courses c ON c.id = l.course_id ORDER BY l.updated_at DESC""").fetchall()
        return [dict(r) for r in rows]

    def lesson(self, lesson_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute(
                """SELECT l.*, c.platform, c.slug AS course_slug, c.title AS course_title
                   FROM lessons l JOIN courses c ON c.id = l.course_id WHERE l.id = ?""", (lesson_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["segments"] = [dict(r) for r in self._db.execute(
                "SELECT id, start, end, en, tr FROM transcript_segments WHERE lesson_id = ? ORDER BY start", (lesson_id,))]
            d["user_notes"] = [dict(r) for r in self._db.execute(
                "SELECT id, t, text, created_at FROM user_notes WHERE lesson_id = ? ORDER BY t", (lesson_id,))]
            n = self._db.execute(
                "SELECT * FROM lecture_notes WHERE lesson_id = ? ORDER BY id DESC LIMIT 1", (lesson_id,)).fetchone()
            d["notes"] = self._notes_row(n)
            return d

    @staticmethod
    def _notes_row(n) -> dict | None:
        if not n:
            return None
        d = dict(n)
        for k in ("content_json", "stats_json"):
            d[k.replace("_json", "")] = json.loads(d.pop(k)) if d.get(k) else None
        return d

    # -------------------------------------------------------- user notes
    def add_user_note(self, lesson_id: int, t: float, text: str) -> int:
        now = time.time()
        with self._lock:
            cur = self._db.execute("INSERT INTO user_notes (lesson_id, t, text, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                                   (lesson_id, round(t, 2), text, now, now))
            return cur.lastrowid

    def delete_user_note(self, note_id: int) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM user_notes WHERE id = ?", (note_id,)).rowcount > 0

    # ----------------------------------------------------- lecture notes
    def create_notes_job(self, lesson_id: int, *, model: str, prompt_version: str, source_hash: str) -> int:
        now = time.time()
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO lecture_notes (lesson_id, status, model, prompt_version, source_hash, created_at, updated_at)
                   VALUES (?, 'queued', ?, ?, ?, ?, ?)""", (lesson_id, model, prompt_version, source_hash, now, now))
            return cur.lastrowid

    def update_notes(self, notes_id: int, **fields) -> None:
        allowed = {"status", "content_json", "markdown", "stats_json", "error"}
        sets = {k: (json.dumps(v, ensure_ascii=False) if k.endswith("_json") and not isinstance(v, str) else v)
                for k, v in fields.items() if k in allowed}
        if not sets:
            return
        sets["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in sets)
        with self._lock:
            self._db.execute(f"UPDATE lecture_notes SET {cols} WHERE id = ?", (*sets.values(), notes_id))  # noqa: S608 - fixed column names

    def notes(self, notes_id: int) -> dict | None:
        with self._lock:
            return self._notes_row(self._db.execute("SELECT * FROM lecture_notes WHERE id = ?", (notes_id,)).fetchone())

    def latest_done_notes(self, lesson_id: int) -> dict | None:
        with self._lock:
            return self._notes_row(self._db.execute(
                "SELECT * FROM lecture_notes WHERE lesson_id = ? AND status = 'done' ORDER BY id DESC LIMIT 1",
                (lesson_id,)).fetchone())

    def recover_interrupted_jobs(self) -> int:
        """Jobs left 'running'/'queued' by a crash or restart become 'failed'."""
        with self._lock:
            return self._db.execute(
                "UPDATE lecture_notes SET status = 'failed', error = 'interrupted (backend restarted)' "
                "WHERE status IN ('queued', 'running', 'paused')").rowcount

    # ---------------------------------------------------------- deletion
    def delete_lesson(self, lesson_id: int) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,)).rowcount > 0

    def stats(self) -> dict:
        with self._lock:
            q = lambda sql: self._db.execute(sql).fetchone()[0]  # noqa: E731
            return {"schema_version": self.schema_version(), "courses": q("SELECT COUNT(*) FROM courses"),
                    "lessons": q("SELECT COUNT(*) FROM lessons"),
                    "segments": q("SELECT COUNT(*) FROM transcript_segments"),
                    "user_notes": q("SELECT COUNT(*) FROM user_notes"),
                    "lecture_notes": q("SELECT COUNT(*) FROM lecture_notes WHERE status = 'done'")}
