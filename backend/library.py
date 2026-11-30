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
    # v0.4.1: notes job checkpoints (resume after preemption, cancel or restart)
    # and the reason a job was started (user | auto).
    (2, """
    ALTER TABLE lecture_notes ADD COLUMN progress_json TEXT;
    ALTER TABLE lecture_notes ADD COLUMN origin TEXT NOT NULL DEFAULT 'user';
    """),
    # v0.6.0: full-text search (BM25) over transcripts and user documents. A list =
    # statements run one by one (triggers contain ';').
    (3, [
        "CREATE VIRTUAL TABLE segments_fts USING fts5(en, tr, content='transcript_segments', content_rowid='id', tokenize='unicode61 remove_diacritics 2')",
        """CREATE TRIGGER segments_fts_ai AFTER INSERT ON transcript_segments BEGIN
             INSERT INTO segments_fts(rowid, en, tr) VALUES (new.id, new.en, new.tr); END""",
        """CREATE TRIGGER segments_fts_ad AFTER DELETE ON transcript_segments BEGIN
             INSERT INTO segments_fts(segments_fts, rowid, en, tr) VALUES ('delete', old.id, old.en, old.tr); END""",
        """CREATE TRIGGER segments_fts_au AFTER UPDATE ON transcript_segments BEGIN
             INSERT INTO segments_fts(segments_fts, rowid, en, tr) VALUES ('delete', old.id, old.en, old.tr);
             INSERT INTO segments_fts(rowid, en, tr) VALUES (new.id, new.en, new.tr); END""",
        "INSERT INTO segments_fts(segments_fts) VALUES ('rebuild')",
        """CREATE TABLE documents (id INTEGER PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL,
             size INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL)""",
        """CREATE TABLE document_chunks (id INTEGER PRIMARY KEY,
             document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, idx INTEGER NOT NULL, text TEXT NOT NULL)""",
        "CREATE INDEX idx_chunks_doc ON document_chunks(document_id, idx)",
        "CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='document_chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2')",
        """CREATE TRIGGER chunks_fts_ai AFTER INSERT ON document_chunks BEGIN
             INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text); END""",
        """CREATE TRIGGER chunks_fts_ad AFTER DELETE ON document_chunks BEGIN
             INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text); END""",
    ]),
    # v0.7.0: flashcards (FSRS state), review log, quizzes, answers, self-assessment
    (4, """
    CREATE TABLE cards (
        id INTEGER PRIMARY KEY,
        lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, front TEXT NOT NULL, back TEXT NOT NULL, t REAL,
        stability REAL NOT NULL DEFAULT 0, difficulty REAL NOT NULL DEFAULT 0,
        reps INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0,
        last_review REAL, due REAL, created_at REAL NOT NULL,
        UNIQUE(lesson_id, front)
    );
    CREATE INDEX idx_cards_due ON cards(due);
    CREATE TABLE reviews (
        id INTEGER PRIMARY KEY,
        card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
        rating INTEGER NOT NULL, at REAL NOT NULL, log_json TEXT
    );
    CREATE TABLE quizzes (
        id INTEGER PRIMARY KEY,
        lesson_id INTEGER NOT NULL REFERENCES lessons(id) ON DELETE CASCADE,
        items_json TEXT NOT NULL, stats_json TEXT, created_at REAL NOT NULL
    );
    CREATE TABLE quiz_answers (
        id INTEGER PRIMARY KEY,
        quiz_id INTEGER NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
        item INTEGER NOT NULL, correct INTEGER NOT NULL, graded_by TEXT NOT NULL, at REAL NOT NULL
    );
    CREATE TABLE self_assessments (
        lesson_id INTEGER PRIMARY KEY REFERENCES lessons(id) ON DELETE CASCADE,
        rating INTEGER NOT NULL, at REAL NOT NULL
    );
    """),
    # v0.6.1: duplicate documents (same normalised text) are detected by hash
    (5, """
    ALTER TABLE documents ADD COLUMN sha256 TEXT;
    CREATE UNIQUE INDEX idx_documents_sha ON documents(sha256) WHERE sha256 IS NOT NULL;
    """),
    # v0.7.1: the chosen option of a quiz answer (wrong-answer analysis)
    (6, """
    ALTER TABLE quiz_answers ADD COLUMN choice INTEGER;
    """),
]
ACTIVE_STATUSES = ("queued", "running", "paused")

SCHEMA_VERSION = MIGRATIONS[-1][0]


def _fmt_t(t) -> str:
    if t is None:
        return ""
    t = int(max(0, t))
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60:02d}:{t % 60:02d}"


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
                    stmts = sql if isinstance(sql, list) else [x.strip() for x in sql.split(";") if x.strip()]
                    for stmt in stmts:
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
        for k in ("content_json", "stats_json", "progress_json"):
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
    def create_notes_job(self, lesson_id: int, *, model: str, prompt_version: str, source_hash: str,
                         origin: str = "user") -> int:
        now = time.time()
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO lecture_notes (lesson_id, status, model, prompt_version, source_hash, origin, created_at, updated_at)
                   VALUES (?, 'queued', ?, ?, ?, ?, ?, ?)""", (lesson_id, model, prompt_version, source_hash, origin, now, now))
            return cur.lastrowid

    def active_notes_job(self, lesson_id: int) -> dict | None:
        """The lesson's queued/running/paused job, if any (one job per lesson at a time)."""
        with self._lock:
            return self._notes_row(self._db.execute(
                "SELECT * FROM lecture_notes WHERE lesson_id = ? AND status IN ('queued', 'running', 'paused') "
                "ORDER BY id DESC LIMIT 1", (lesson_id,)).fetchone())

    def resumable_notes_job(self, lesson_id: int, *, source_hash: str, prompt_version: str) -> dict | None:
        """A cancelled/failed job for the same transcript and prompt that has a checkpoint."""
        with self._lock:
            return self._notes_row(self._db.execute(
                "SELECT * FROM lecture_notes WHERE lesson_id = ? AND status IN ('failed', 'cancelled') "
                "AND source_hash = ? AND prompt_version = ? AND progress_json IS NOT NULL ORDER BY id DESC LIMIT 1",
                (lesson_id, source_hash, prompt_version)).fetchone())

    def jobs_to_resume(self) -> list[dict]:
        with self._lock:
            return [self._notes_row(r) for r in self._db.execute(
                "SELECT * FROM lecture_notes WHERE status = 'queued' ORDER BY id")]

    def find_lesson(self, platform: str, course_slug: str, external_id: str) -> int | None:
        with self._lock:
            row = self._db.execute(
                "SELECT l.id FROM lessons l JOIN courses c ON c.id = l.course_id "
                "WHERE c.platform = ? AND c.slug = ? AND l.external_id = ?", (platform, course_slug, external_id)).fetchone()
            return row[0] if row else None

    def update_notes(self, notes_id: int, **fields) -> None:
        allowed = {"status", "content_json", "markdown", "stats_json", "error", "progress_json"}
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

    def notes_jobs(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                """SELECT n.id, n.lesson_id, n.status, n.origin, n.error, n.created_at, n.updated_at, n.progress_json,
                          l.title, l.external_id FROM lecture_notes n JOIN lessons l ON l.id = n.lesson_id
                   ORDER BY n.updated_at DESC LIMIT ?""", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            prog = json.loads(d.pop("progress_json") or "null") or {}
            d["progress"] = {k: v for k, v in prog.items() if k not in ("chunks", "verdicts", "summary_text")} or None
            out.append(d)
        return out

    def recover_interrupted_jobs(self) -> int:
        """Jobs left 'running'/'paused' by a crash or restart go back to 'queued';
        they resume from their checkpoint (NotesGenerator.resume_pending)."""
        with self._lock:
            return self._db.execute(
                "UPDATE lecture_notes SET status = 'queued', error = 'resumed after backend restart' "
                "WHERE status IN ('running', 'paused')").rowcount

    # ------------------------------------------------- v0.6 knowledge base
    def document_by_hash(self, sha: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM documents WHERE sha256 = ?", (sha,)).fetchone()
            return dict(r) if r else None

    def add_document(self, title: str, kind: str, chunks: list[str], size: int, sha256: str | None = None) -> int:
        now = time.time()
        with self._lock:
            self._db.execute("BEGIN")
            try:
                doc = self._db.execute("INSERT INTO documents (title, kind, size, created_at, sha256) VALUES (?, ?, ?, ?, ?)",
                                       (title, kind, size, now, sha256)).lastrowid
                self._db.executemany("INSERT INTO document_chunks (document_id, idx, text) VALUES (?, ?, ?)",
                                     [(doc, i, c) for i, c in enumerate(chunks)])
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
            return doc

    def documents(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT d.*, (SELECT COUNT(*) FROM document_chunks c WHERE c.document_id = d.id) AS chunks "
                "FROM documents d ORDER BY d.created_at DESC")]

    def delete_document(self, doc_id: int) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM documents WHERE id = ?", (doc_id,)).rowcount > 0

    def fts_search(self, query: str, limit: int = 10) -> list[dict]:
        """BM25 over transcript lines (EN + TR) and document chunks. `query` must be a
        safe FTS5 expression (knowledge.fts_query). Lesson hits carry ±1 neighbour
        lines as context."""
        out = []
        with self._lock:
            for r in self._db.execute(
                    """SELECT s.id, s.lesson_id, s.start, bm25(segments_fts) AS score, l.title, l.external_id, l.url_path,
                              c.platform, c.slug AS course_slug
                       FROM segments_fts JOIN transcript_segments s ON s.id = segments_fts.rowid
                       JOIN lessons l ON l.id = s.lesson_id JOIN courses c ON c.id = l.course_id
                       WHERE segments_fts MATCH ? ORDER BY score LIMIT ?""", (query, limit)):
                ctx = self._db.execute(
                    """SELECT en, tr FROM transcript_segments WHERE lesson_id = ? AND start BETWEEN ? AND ?
                       ORDER BY start LIMIT 5""", (r["lesson_id"], r["start"] - 8, r["start"] + 8)).fetchall()
                hit = dict(r)
                hit.update(kind="lesson", t=r["start"], text=" ".join(x["en"] for x in ctx)[:900],
                           tr=" ".join(x["tr"] for x in ctx if x["tr"])[:900] or None,
                           source_title=r["title"] or f"Ders {r['external_id']}")
                out.append(hit)
            for r in self._db.execute(
                    """SELECT ch.id, ch.document_id, ch.idx, ch.text, bm25(chunks_fts) AS score, d.title
                       FROM chunks_fts JOIN document_chunks ch ON ch.id = chunks_fts.rowid
                       JOIN documents d ON d.id = ch.document_id
                       WHERE chunks_fts MATCH ? ORDER BY score LIMIT ?""", (query, limit)):
                out.append(dict(r, kind="document", t=None, source_title=r["title"]))
        out.sort(key=lambda h: h["score"])  # bm25: lower is better
        # one hit per lesson moment / document chunk, merged neighbours never twice
        seen, uniq = set(), []
        for h in out:
            key = (h["kind"], h.get("lesson_id"), round((h.get("t") or 0) / 10)) if h["kind"] == "lesson" else ("doc", h["id"])
            if key in seen:
                continue
            seen.add(key)
            h["t_label"] = _fmt_t(h.get("t"))
            uniq.append(h)
        return uniq[:limit]

    # ------------------------------------------------------ v0.7 study
    def add_cards(self, lesson_id: int, cards: list[dict]) -> int:
        now = time.time()
        with self._lock:
            n = 0
            for c in cards:
                n += self._db.execute(
                    "INSERT OR IGNORE INTO cards (lesson_id, kind, front, back, t, due, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (lesson_id, c["kind"], c["front"][:500], c["back"][:1000], c.get("t"), now, now)).rowcount
            return n

    def card(self, card_id: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
            return dict(r) if r else None

    def cards(self, lesson_id: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM cards WHERE lesson_id = ? ORDER BY id", (lesson_id,))]

    def due_cards(self, now: float, limit: int = 20, lesson_id: int | None = None) -> list[dict]:
        sql = ("SELECT c.*, l.title AS lesson_title, l.external_id, l.url_path, co.platform, co.slug AS course_slug "
               "FROM cards c JOIN lessons l ON l.id = c.lesson_id JOIN courses co ON co.id = l.course_id WHERE c.due <= ?")
        args: list = [now]
        if lesson_id is not None:
            sql += " AND c.lesson_id = ?"
            args.append(lesson_id)
        with self._lock:
            return [dict(r) for r in self._db.execute(sql + " ORDER BY c.due LIMIT ?", (*args, limit))]

    def save_review(self, card_id: int, st, entry: dict, now: float) -> None:
        with self._lock:
            self._db.execute("BEGIN")
            try:
                self._db.execute("UPDATE cards SET stability = ?, difficulty = ?, reps = ?, lapses = ?, last_review = ?, due = ? "
                                 "WHERE id = ?", (st.stability, st.difficulty, st.reps, st.lapses, st.last_review, st.due, card_id))
                self._db.execute("INSERT INTO reviews (card_id, rating, at, log_json) VALUES (?, ?, ?, ?)",
                                 (card_id, entry["rating"], now, json.dumps(entry)))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def add_quiz(self, lesson_id: int, items: list[dict], stats: dict) -> int:
        with self._lock:
            return self._db.execute("INSERT INTO quizzes (lesson_id, items_json, stats_json, created_at) VALUES (?, ?, ?, ?)",
                                    (lesson_id, json.dumps(items, ensure_ascii=False), json.dumps(stats), time.time())).lastrowid

    def quiz(self, quiz_id: int) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["items"] = json.loads(d.pop("items_json"))
        d["stats"] = json.loads(d.pop("stats_json") or "{}")
        return d

    def add_quiz_answer(self, quiz_id: int, item: int, correct: bool, graded_by: str, choice: int | None = None) -> None:
        with self._lock:
            self._db.execute("INSERT INTO quiz_answers (quiz_id, item, correct, graded_by, at, choice) VALUES (?, ?, ?, ?, ?, ?)",
                             (quiz_id, item, int(correct), graded_by, time.time(), choice))

    def wrong_answers(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                """SELECT a.quiz_id, a.item, a.choice, a.graded_by, a.at, q.items_json, q.lesson_id, l.title, l.external_id,
                          l.url_path, c.platform, c.slug AS course_slug
                   FROM quiz_answers a JOIN quizzes q ON q.id = a.quiz_id JOIN lessons l ON l.id = q.lesson_id
                   JOIN courses c ON c.id = l.course_id WHERE a.correct = 0 ORDER BY a.at DESC LIMIT ?""", (limit,)).fetchall()
        out = []
        for r in rows:
            items = json.loads(r["items_json"])
            if not 0 <= r["item"] < len(items):
                continue
            it = items[r["item"]]
            d = {k: r[k] for k in ("quiz_id", "item", "graded_by", "at", "lesson_id", "title", "external_id", "url_path", "platform", "course_slug")}
            d.update(question=it["question"], type=it["type"], t=it["t"], source=it["source"],
                     chosen=it["options"][r["choice"]] if it["type"] == "mcq" and r["choice"] is not None and 0 <= r["choice"] < 4 else None,
                     correct_answer=it["options"][it["answer_index"]] if it["type"] == "mcq" else it.get("model_answer"))
            out.append(d)
        return out

    def review_history(self, limit: int = 100) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                """SELECT r.rating, r.at, r.log_json, c.id AS card_id, c.front, c.kind, l.id AS lesson_id, l.title
                   FROM reviews r JOIN cards c ON c.id = r.card_id JOIN lessons l ON l.id = c.lesson_id
                   ORDER BY r.at DESC LIMIT ?""", (limit,))]

    def all_cards(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT id, lesson_id, due, reps, lapses, stability, last_review FROM cards")]

    def learned_terms(self) -> list[dict]:
        """Verified terms from the latest finished notes of every lesson."""
        with self._lock:
            rows = self._db.execute(
                """SELECT n.content_json, l.id AS lesson_id, l.title, l.external_id FROM lecture_notes n
                   JOIN lessons l ON l.id = n.lesson_id
                   WHERE n.status = 'done' AND n.id = (SELECT MAX(id) FROM lecture_notes x WHERE x.lesson_id = n.lesson_id AND x.status = 'done')""").fetchall()
        terms: dict = {}
        for r in rows:
            content = json.loads(r["content_json"] or "{}")
            for t in content.get("terms", []) or []:
                if t.get("label") != "SOURCE_EXTRACTED" or not t.get("en"):
                    continue
                key = t["en"].strip().lower()
                e = terms.setdefault(key, {"en": t["en"].strip(), "tr": t.get("tr") or "", "lessons": []})
                e["lessons"].append({"lesson_id": r["lesson_id"], "title": r["title"] or r["external_id"], "t": t.get("t")})
        return sorted(terms.values(), key=lambda x: x["en"].lower())

    def quiz_answers(self, lesson_id: int) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT a.* FROM quiz_answers a JOIN quizzes q ON q.id = a.quiz_id WHERE q.lesson_id = ? ORDER BY a.id",
                (lesson_id,))]

    def set_self_assessment(self, lesson_id: int, rating: int) -> None:
        with self._lock:
            self._db.execute("INSERT INTO self_assessments (lesson_id, rating, at) VALUES (?, ?, ?) "
                             "ON CONFLICT(lesson_id) DO UPDATE SET rating = excluded.rating, at = excluded.at",
                             (lesson_id, rating, time.time()))

    def self_assessment(self, lesson_id: int) -> int | None:
        with self._lock:
            r = self._db.execute("SELECT rating FROM self_assessments WHERE lesson_id = ?", (lesson_id,)).fetchone()
            return r[0] if r else None

    # ---------------------------------------------------------- deletion
    def delete_lesson(self, lesson_id: int) -> bool:
        with self._lock:
            return self._db.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,)).rowcount > 0

    def integrity(self) -> str:
        """SQLite quick_check: "ok" or the first problem found."""
        with self._lock:
            return self._db.execute("PRAGMA quick_check").fetchone()[0]

    def stats(self) -> dict:
        with self._lock:
            q = lambda sql: self._db.execute(sql).fetchone()[0]  # noqa: E731
            return {"schema_version": self.schema_version(), "courses": q("SELECT COUNT(*) FROM courses"),
                    "lessons": q("SELECT COUNT(*) FROM lessons"),
                    "segments": q("SELECT COUNT(*) FROM transcript_segments"),
                    "user_notes": q("SELECT COUNT(*) FROM user_notes"),
                    "lecture_notes": q("SELECT COUNT(*) FROM lecture_notes WHERE status = 'done'")}
