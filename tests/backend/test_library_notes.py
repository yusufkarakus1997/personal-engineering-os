"""v0.4.0: lecture library + automatic notes (fake model)."""
import asyncio
import json
import shutil
import time

import pytest

from backend.library import SCHEMA_VERSION, Library
from backend.notes import chunk_segments, markdown_to_html, repair_truncated_json, validate_chunk
from backend.scheduler import PRIORITY_BACKGROUND, PRIORITY_LIVE, PriorityGate, Ticket

from .conftest import subtitle_of

pytestmark = pytest.mark.anyio

SESSION = {
    "platform": "udemy", "course_slug": "ros2-for-beginners", "course_title": "ROS 2 for Beginners",
    "lesson_id": "48416219", "lesson_title": "Write a publisher", "url_path": "/course/ros2-for-beginners/learn/lecture/48416219",
    "duration_s": 600, "watch_seconds": 12.5,
    "segments": [
        {"start": 1.0, "end": 3.0, "en": "In this lecture we write a publisher node in Python.", "tr": "Bu derste Python'da bir publisher node yazıyoruz."},
        {"start": 3.0, "end": 6.0, "en": "We call self.create_publisher(String, 'chatter', 10).", "tr": None},
        {"start": 6.0, "end": 9.0, "en": "The velocity is v equals omega times r.", "tr": None},
        {"start": 9.0, "end": 12.0, "en": "<script>alert(1)</script> Then we spin the node.", "tr": None},
    ],
}


def notes_responder(payload):
    sys = payload["messages"][0]["content"]
    if "study notes" in sys:
        return json.dumps({
            "summary": ["Python ile publisher node yazılıyor."],
            "key_points": [{"text": "Publisher oluşturulur.", "t": 3.0}, {"text": "Uydurma nokta.", "t": 500}],
            "concepts": [{"name": "Publisher", "explanation": "Topic'e mesaj gönderen yapı.", "t": 1.2}],
            "terms": [{"en": "publisher", "tr": "publisher", "t": 1.0}, {"en": "Kalman filter", "tr": "Kalman filtresi", "t": 3.0}],
            "formulas": [{"latex": "v = \\omega r", "meaning": "Doğrusal hız", "t": 6.0}],
            "algorithms": [],
            "code": [{"language": "python", "code": "self.create_publisher(String, 'chatter', 10)", "t": 3.0},
                     {"language": "python", "code": "rclpy.init(); node = Node('x'); rclpy.spin(node)", "t": 9.0}],
            "objectives": ["Publisher yazabilmek"], "prerequisites": ["Python"],
        })
    if sys.startswith("Combine the given Turkish summary"):
        return json.dumps({"summary": "Birleştirilmiş özet."})
    return "ÇEV|" + subtitle_of(payload)


async def wait_notes(api, notes_id, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        n = (await api.get(f"/api/library/notes/{notes_id}")).json()
        if n["status"] in ("done", "failed"):
            return n
        await asyncio.sleep(0.05)
    raise AssertionError("notes job did not finish")


# ------------------------------------------------------------------ storage
def test_migrations_are_versioned_and_idempotent(tmp_path):
    lib = Library(tmp_path / "l.sqlite3")
    assert lib.schema_version() == SCHEMA_VERSION
    lib.close()
    lib2 = Library(tmp_path / "l.sqlite3")
    assert lib2.migrate() == [] and lib2.schema_version() == SCHEMA_VERSION


async def test_session_upload_upserts_and_dedupes(api):
    r = (await api.post("/api/library/session", json=SESSION)).json()
    again = dict(SESSION, segments=[dict(SESSION["segments"][1], tr="Sonradan gelen çeviri.")], watch_seconds=7.5)
    await api.post("/api/library/session", json=again)
    lesson = (await api.get(f"/api/library/lessons/{r['lesson']}")).json()
    assert len(lesson["segments"]) == 4
    assert lesson["segments"][1]["tr"] == "Sonradan gelen çeviri."
    assert lesson["watch_seconds"] == 20.0 and lesson["course_title"] == "ROS 2 for Beginners"
    lst = (await api.get("/api/library/lessons")).json()
    assert lst["lessons"][0]["segments"] == 4 and lst["stats"]["lessons"] == 1


@pytest.mark.parametrize("bad", [
    {"course_slug": "has space"}, {"lesson_id": "<x>"}, {"url_path": "javascript:alert(1)"},
    {"platform": "Udemy!"}, {"watch_seconds": 99999}, {"segments": [{"start": -1, "en": "x"}]},
    {"segments": [{"start": 1, "en": ""}]}, {"extra": 1},
])
async def test_session_validation(api, bad):
    r = await api.post("/api/library/session", json=dict(SESSION, **bad))
    assert r.status_code == 422


async def test_session_body_limit_is_path_specific(api):
    big = dict(SESSION, segments=[{"start": i, "en": "word " * 150} for i in range(200)])  # ~150 KB
    assert (await api.post("/api/library/session", json=big)).status_code == 200
    assert (await api.post("/api/translate", json={"text": "x", "context": ["y" * 390] * 300})).status_code == 413


async def test_playing_session_counts_as_live_activity(api):
    tr = api.app.state.translator
    tr.last_live_at = 0
    await api.post("/api/library/session", json=dict(SESSION, segments=[]))
    assert tr.last_live_at == 0
    await api.post("/api/library/session", json=dict(SESSION, segments=[], playing=True))
    assert time.time() - tr.last_live_at < 2


async def test_user_notes_and_delete_cascade(api):
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    nid = (await api.post(f"/api/library/lessons/{lid}/user-notes", json={"t": 4.25, "text": "Burayı tekrar et"})).json()["id"]
    lesson = (await api.get(f"/api/library/lessons/{lid}")).json()
    assert lesson["user_notes"][0]["t"] == 4.25
    assert (await api.delete(f"/api/library/user-notes/{nid}")).json()["deleted"]
    assert (await api.post("/api/library/lessons/999/user-notes", json={"t": 1, "text": "x"})).status_code == 404
    assert (await api.delete(f"/api/library/lessons/{lid}")).json()["deleted"]
    assert (await api.get(f"/api/library/lessons/{lid}")).status_code == 404
    assert api.app.state.library.stats()["segments"] == 0


# --------------------------------------------------------------- generation
def test_validate_chunk_drops_unsupported_items():
    chunk = SESSION["segments"]
    raw = json.loads(notes_responder({"messages": [{"content": "You write concise study notes"}]}))
    clean, dropped = validate_chunk(raw, chunk)
    assert [k["t"] for k in clean["key_points"]] == [3.0]  # t=500 has no transcript line
    assert [t["en"] for t in clean["terms"]] == ["publisher"]  # "Kalman filter" was never said
    assert len(clean["code"]) == 1 and "create_publisher" in clean["code"][0]["code"]  # invented code dropped
    assert clean["concepts"][0]["t"] == 1.0  # snapped to the supporting line
    assert dropped["key_points"] == 1 and dropped["terms"] == 1 and dropped["code"] == 1


def test_chunking_respects_budget():
    segs = [{"start": i, "en": "x" * 100} for i in range(100)]
    chunks = chunk_segments(segs, max_chars=1200)
    assert len(chunks) > 5 and all(sum(len(s["en"]) + 14 for s in c) <= 1200 for c in chunks)
    assert [s["start"] for c in chunks for s in c] == list(range(100))


async def test_generate_notes_end_to_end(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder = notes_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    await api.post(f"/api/library/lessons/{lid}/user-notes", json={"t": 6.0, "text": "Formülü ezberle"})
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    n = await wait_notes(api, nid)
    assert n["status"] == "done", n
    c = n["content"]
    assert c["summary"] == "Python ile publisher node yazılıyor."
    assert c["formulas"][0]["latex"] == "v = \\omega r"
    assert n["stats"]["dropped_unsupported"]["code"] == 1
    calls = [x for x in fake.calls if x.get("format")]
    assert calls and all(x["options"]["num_predict"] == 1000 and x["options"]["num_ctx"] == 4096 for x in calls)
    md = (await api.get(f"/api/library/lessons/{lid}/export.md")).text
    for part in ["## Özet", "## Önemli noktalar", "[`00:03`](https://www.udemy.com/course/ros2-for-beginners/learn/lecture/48416219?start=3)", "$$\nv = \\omega r\n$$", "```python",
                 "## Kişisel notlarım", "Formülü ezberle", "## Zaman damgalı transkript", "?start=", "dayanağı bulunamayan 3 öğe", "\\<script\\>alert(1)\\</script\\>"]:
        assert part in md, part
    assert "<script>" not in md  # Markdown viewers must not see raw HTML from the transcript
    page = (await api.get(f"/api/library/lessons/{lid}/export.html"))
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;" in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert 'href="https://www.udemy.com/course/ros2-for-beginners/learn/lecture/48416219?start=3"' in page.text
    assert "http-equiv=\"Content-Security-Policy\"" in page.text


async def test_multi_chunk_notes_use_summary_call(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder = notes_responder
    segs = [{"start": float(i), "en": f"In this part we discuss topic {i} and the publisher {i}. " * 6} for i in range(40)]
    lid = (await api.post("/api/library/session", json=dict(SESSION, segments=segs))).json()["lesson"]
    n = await wait_notes(api, (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"])
    assert n["status"] == "done" and n["stats"]["chunks"] > 1
    assert n["content"]["summary"] == "Birleştirilmiş özet."
    assert n["stats"]["model_calls"] == 2 * n["stats"]["chunks"] + 1  # two bounded calls per part + summary


async def test_notes_wait_for_live_idle_and_yield_to_live(api, fake, settings):
    settings.notes_idle_s = 0.6
    fake.responder = notes_responder
    fake.delay = 0.15
    segs = [{"start": float(i), "en": f"Sentence {i} about the publisher node and the topic. " * 6} for i in range(30)]
    lid = (await api.post("/api/library/session", json=dict(SESSION, segments=segs))).json()["lesson"]
    await api.post("/api/translate", json={"text": "A live caption right now."})  # user is watching
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    await asyncio.sleep(0.25)
    assert (await api.get(f"/api/library/notes/{nid}")).json()["status"] == "paused"
    n = await wait_notes(api, nid)
    assert n["status"] == "done"
    assert fake.max_active == 1  # never two model calls at once
    order = ["notes" if c.get("format") else "live" for c in fake.calls]
    assert order[0] == "live"


async def test_notes_without_transcript_and_unknown_lesson(api):
    lid = (await api.post("/api/library/session", json=dict(SESSION, segments=[]))).json()["lesson"]
    assert (await api.post(f"/api/library/lessons/{lid}/notes", json={})).status_code == 409
    assert (await api.post("/api/library/lessons/4242/notes", json={})).status_code == 404


def test_interrupted_jobs_are_recovered(tmp_path):
    lib = Library(tmp_path / "l.sqlite3")
    lid = lib.upsert_lesson(platform="udemy", course_slug="c", course_title=None, lesson_external_id="1",
                            lesson_title=None, url_path=None, duration_s=None)
    nid = lib.create_notes_job(lid, model="m", prompt_version="n1", source_hash="x")
    lib.update_notes(nid, status="running")
    assert lib.recover_interrupted_jobs() == 1
    assert lib.notes(nid)["status"] == "failed"


def test_markdown_to_html_escapes_everything():
    h = markdown_to_html("# T <b>x</b>\n\n- `[01:05]` a <img src=x onerror=1>\n\n```python\nprint('<script>')\n```\n")
    assert "<img" not in h and "&lt;img" in h and "&lt;script&gt;" in h
    assert 'data-t="65"' in h


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="Chrome not installed")
async def test_pdf_export_with_headless_chrome(api, fake, settings):
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    r = await api.get(f"/api/library/lessons/{lid}/export.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and len(r.content) > 2000


def test_near_duplicate_segments_are_merged(tmp_path):
    lib = Library(tmp_path / "l.sqlite3")
    lid = lib.upsert_lesson(platform="udemy", course_slug="c", course_title=None, lesson_external_id="1",
                            lesson_title=None, url_path=None, duration_s=None)
    lib.add_segments(lid, [{"start": 0.504, "en": "Hi there.", "tr": None}])
    lib.add_segments(lid, [{"start": 0.506, "end": 2.8, "en": "Hi there.", "tr": "Merhaba."}])
    lib.add_segments(lid, [{"start": 9.8, "en": "Hi there.", "tr": None}])  # a real later repeat
    segs = lib.lesson(lid)["segments"]
    assert [(s["start"], s["end"], s["tr"]) for s in segs] == [(0.504, 2.8, "Merhaba."), (9.8, None, None)]


def test_repair_truncated_json():
    assert repair_truncated_json('{"a": [{"x": 1}, {"x": 2}, {"x": "cut') == {"a": [{"x": 1}, {"x": 2}]}
    assert repair_truncated_json('{"k": [1, 2], "s": ["ok", "tru') == {"k": [1, 2], "s": ["ok"]}
    assert repair_truncated_json('{"a": "x \\" y", "b": [') == {"a": 'x " y'}
    assert repair_truncated_json("not json") == {}


async def test_live_request_preempts_background_holder():
    gate = PriorityGate(1)
    started = asyncio.Event()
    bg = Ticket(PRIORITY_BACKGROUND, preemptible=True)

    async def background():
        started.set()
        await asyncio.sleep(10)

    task = asyncio.create_task(gate.run(bg, background))
    await started.wait()
    t0 = time.perf_counter()
    await gate.run(Ticket(PRIORITY_LIVE), lambda: asyncio.sleep(0))
    assert time.perf_counter() - t0 < 0.5 and bg.preempted and gate.preemptions == 1
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.busy == 0


async def test_non_preemptible_work_is_not_cancelled():
    gate = PriorityGate(1)
    prefetch = Ticket(10)
    done = asyncio.Event()

    async def work():
        await asyncio.sleep(0.2)
        done.set()

    task = asyncio.create_task(gate.run(prefetch, work))
    await asyncio.sleep(0.01)
    await gate.run(Ticket(PRIORITY_LIVE), lambda: asyncio.sleep(0))
    assert done.is_set() and not prefetch.preempted
    await task


async def test_notes_call_is_preempted_by_live_and_retried(api, fake, settings):
    settings.notes_idle_s = 0.3
    fake.responder = notes_responder
    fake.delay = 1.0  # every model call takes 1 s
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={"force": True})).json()["notes_id"]
    await asyncio.sleep(0.3)  # a notes call is on the "GPU" now
    t0 = time.perf_counter()
    r = await api.post("/api/translate", json={"text": "A live caption while notes are generated."})
    live_ms = (time.perf_counter() - t0) * 1000
    assert r.status_code == 200
    assert live_ms < 1600, live_ms  # ~1 s model time, NOT waiting for the notes call to finish first
    n = await wait_notes(api, nid, timeout=20)
    assert n["status"] == "done" and n["stats"]["preempted"] >= 1
    assert fake.cancelled >= 1  # the in-flight Ollama call was really aborted
