"""v0.7.0: FSRS, flashcards from verified notes, grounded quizzes, learning status."""
import json
import math

import pytest

from backend import fsrs
from backend.study import QUIZ_SYSTEM, cards_from_notes, validate_quiz

from .conftest import subtitle_of
from .test_library_notes import SESSION, notes_responder, wait_notes

pytestmark = pytest.mark.anyio
DAY = 86400.0


# ------------------------------------------------------------------ FSRS
def test_fsrs_formulas_by_hand():
    assert math.isclose(fsrs.retrievability(10, 10), 0.9, rel_tol=1e-12)  # R(S, S) = 0.9 by construction
    assert fsrs.retrievability(0, 5) == 1.0
    assert math.isclose(fsrs.init_difficulty(fsrs.GOOD), 5.1618)
    assert math.isclose(fsrs.init_difficulty(fsrs.AGAIN), 5.1618 + 2 * 1.2298)
    assert fsrs.init_difficulty(fsrs.EASY) == pytest.approx(5.1618 - 1.2298)
    assert math.isclose(fsrs.interval_days(7.0), 7.0, rel_tol=1e-9)  # I = S at 90 % retention
    # success at R = 0.9 from S = 3.7145, D = 5.1618 (hand calculation of the formula)
    s = 3.7145
    exp = s * (math.exp(1.6474) * (11 - 5.1618) * s ** -0.1367 * (math.exp(1.0461 * 0.1) - 1) + 1)
    assert math.isclose(fsrs.stability_after_success(5.1618, s, 0.9, fsrs.GOOD), exp)


def test_fsrs_review_sequence_properties():
    now = 1_800_000_000.0
    c0 = fsrs.CardState()
    good, log = fsrs.review(c0, fsrs.GOOD, now)
    assert good.stability == pytest.approx(3.7145) and log["interval_days"] == pytest.approx(3.7145, abs=0.01)
    easy, _ = fsrs.review(c0, fsrs.EASY, now)
    hard, _ = fsrs.review(c0, fsrs.HARD, now)
    again, _ = fsrs.review(c0, fsrs.AGAIN, now)
    assert again.stability < hard.stability < good.stability < easy.stability
    assert again.lapses == 1 and (again.due - now) <= DAY + 1
    # reviewing on the due date: Good grows stability, Again collapses it
    t = good.due
    g2, l2 = fsrs.review(good, fsrs.GOOD, t)
    a2, _ = fsrs.review(good, fsrs.AGAIN, t)
    assert l2["retrievability"] == pytest.approx(0.9, abs=0.01)
    assert g2.stability > good.stability > a2.stability
    assert g2.due - t > good.due - now  # intervals grow
    assert 1 <= g2.difficulty <= 10 and a2.difficulty > g2.difficulty
    with pytest.raises(ValueError):
        fsrs.review(c0, 5, now)


# ----------------------------------------------------------------- cards
def test_cards_only_from_verified_items():
    content = {"terms": [{"en": "publisher", "tr": "yayıncı", "t": 1.0, "label": "SOURCE_EXTRACTED"},
                         {"en": "Kalman filter", "tr": "Kalman filtresi", "label": "UNVERIFIED"}],
               "concepts": [{"name": "Node", "explanation": "Süreç.", "t": 2.0, "label": "SOURCE_PARAPHRASED"}],
               "key_points": [{"text": "Uydurma.", "label": "UNVERIFIED"}],
               "ai_explanations": [{"topic": "QoS", "text": "Kuyruk.", "label": "AI_EXPLANATION"}],
               "formulas": [{"latex": "v = \\omega r", "meaning": "Doğrusal hız", "t": 6.0, "label": "SOURCE_PARAPHRASED"}]}
    cards = cards_from_notes(content)
    assert [(c["kind"], c["front"]) for c in cards] == [("term", "publisher"), ("concept", "Node nedir?"), ("formula", "Doğrusal hız")]


# ------------------------------------------------------------------ quiz
SEGS = SESSION["segments"]


def test_quiz_items_must_be_grounded():
    raw = {"items": [
        {"type": "mcq", "question": "Hangi çağrı yapılır?", "options": ["create_publisher", "create_subscription", "spin", "init"],
         "answer_index": 0, "quote": "We call self.create_publisher(String", "t": 3.0},
        {"type": "mcq", "question": "Uydurma?", "options": ["a", "b", "c", "d"], "answer_index": 1, "quote": "we launch gazebo with the world file", "t": 3.0},
        {"type": "mcq", "question": "Tekrarlı seçenek", "options": ["a", "a", "b", "c"], "answer_index": 0, "quote": "Then we spin the node", "t": 9.0},
        {"type": "mcq", "question": "Kuyruk boyu?", "options": ["10", "20", "50", "100"], "answer_index": 1, "quote": "We call self.create_publisher(String", "t": 3.0},
        {"type": "open", "question": "Hız nasıl hesaplanır?", "model_answer": "v = ω r", "quote": "The velocity is v equals omega times r", "t": 0},
        {"type": "open", "question": "Cevapsız", "quote": "Then we spin the node", "t": 9.0},
    ]}
    items, dropped = validate_quiz(raw, SEGS)
    assert [i["question"] for i in items] == ["Hangi çağrı yapılır?", "Hız nasıl hesaplanır?"]
    assert dropped == 4  # not in transcript, duplicate options, wrong number as the "correct" option, no answer
    assert items[1]["t"] == 6.0  # time from the located quote, not from the model


def quiz_responder(payload):
    sys_ = payload["messages"][0]["content"]
    if sys_ == QUIZ_SYSTEM:
        return json.dumps({"items": [
            {"type": "mcq", "question": "Hangi çağrı yapılır?", "options": ["create_publisher", "create_subscription", "spin", "init"],
             "answer_index": 0, "quote": "We call self.create_publisher(String", "t": 3.0, "explanation": "Derste söylenir."},
            {"type": "open", "question": "Hız nasıl hesaplanır?", "model_answer": "v = ω r", "quote": "The velocity is v equals omega times r", "t": 6.0}]})
    if "study notes" in sys_ or sys_.startswith("You verify") or sys_.startswith("Combine"):
        return notes_responder(payload)
    return "ÇEV|" + subtitle_of(payload)


async def test_study_flow_cards_reviews_quiz_status(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder = quiz_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    assert (await api.post(f"/api/study/lessons/{lid}/cards", json={})).status_code == 409  # no notes yet
    await wait_notes(api, (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"])
    made = (await api.post(f"/api/study/lessons/{lid}/cards", json={})).json()
    assert made["added"] >= 2 and (await api.post(f"/api/study/lessons/{lid}/cards", json={})).json()["added"] == 0  # no duplicates
    due = (await api.get("/api/study/due", params={"lesson_id": lid})).json()["cards"]
    assert len(due) == made["added"]
    r = (await api.post(f"/api/study/cards/{due[0]['id']}/review", json={"rating": 3})).json()
    assert r["interval_days"] > 1 and r["due"] > due[0]["due"]
    assert (await api.post(f"/api/study/cards/{due[0]['id']}/review", json={"rating": 7})).status_code == 422
    assert len((await api.get("/api/study/due", params={"lesson_id": lid})).json()["cards"]) == made["added"] - 1
    q = (await api.post(f"/api/study/lessons/{lid}/quiz", json={})).json()
    assert len(q["items"]) == 2 and q["dropped"] == 0
    a1 = (await api.post(f"/api/study/quizzes/{q['quiz_id']}/answers", json={"item": 0, "choice": 0})).json()
    assert a1["correct"] and "create_publisher" in a1["source"]
    assert (await api.post(f"/api/study/quizzes/{q['quiz_id']}/answers", json={"item": 1})).status_code == 422  # self-graded
    a2 = (await api.post(f"/api/study/quizzes/{q['quiz_id']}/answers", json={"item": 1, "self_correct": False})).json()
    assert not a2["correct"] and a2["model_answer"] == "v = ω r"
    st = (await api.post(f"/api/study/lessons/{lid}/self", json={"rating": 5})).json()
    assert st["quiz_accuracy"] == 0.5 and st["self_assessment"] == 5 and st["reviewed"] == 1
    assert st["mastery_inputs"] == ["quiz", "reviews", "self"] and 0 < st["mastery"] < 1
    assert "İzleme süresi" in st["note"]


async def test_watch_time_alone_is_not_learning(api):
    lid = (await api.post("/api/library/session", json=dict(SESSION, watch_seconds=3000))).json()["lesson"]
    st = (await api.get(f"/api/study/lessons/{lid}/status")).json()
    assert st["mastery"] is None and st["mastery_inputs"] == []


def test_daily_plan_uses_the_local_calendar_day(tmp_path):
    """A card due at 23:30 Istanbul time is 'later today'; 00:30 is tomorrow,
    although both are the same UTC day (20:30 / 21:30 UTC)."""
    from backend.library import Library
    from backend.study import Study
    lib = Library(tmp_path / "l.sqlite3")
    lid = lib.upsert_lesson(platform="udemy", course_slug="c", course_title=None, lesson_external_id="1",
                            lesson_title=None, url_path=None, duration_s=None)
    lib.add_cards(lid, [{"kind": "term", "front": f"t{i}", "back": "b"} for i in range(4)])
    ids = [c["id"] for c in lib.cards(lid)]
    import datetime as dt
    utc = dt.timezone.utc
    now = dt.datetime(2026, 12, 1, 18, 0, tzinfo=utc).timestamp()            # 21:00 in Istanbul
    dues = [dt.datetime(2026, 12, 1, 20, 30, tzinfo=utc).timestamp(),        # 23:30 local → today
            dt.datetime(2026, 12, 1, 21, 30, tzinfo=utc).timestamp(),        # 00:30 local → tomorrow
            dt.datetime(2026, 12, 1, 17, 0, tzinfo=utc).timestamp(),         # already due
            dt.datetime(2026, 12, 9, 12, 0, tzinfo=utc).timestamp()]         # beyond 7 days
    with lib._lock:
        for i, d in zip(ids, dues):
            lib._db.execute("UPDATE cards SET due = ? WHERE id = ?", (d, i))
    p = Study(lib).plan(180, 7, now=now)
    assert p["due_now"] == 1 and p["later_today"] == 1 and p["next_days"][1]["count"] == 1
    assert sum(x["count"] for x in p["next_days"]) == 2
    utc_plan = Study(lib).plan(0, 7, now=now)  # in UTC both evening cards are "today"
    assert utc_plan["later_today"] == 2


async def test_wrong_answers_history_and_learned_terms(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder = quiz_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    await wait_notes(api, (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"])
    await api.post(f"/api/study/lessons/{lid}/cards", json={})
    card = (await api.get("/api/study/due")).json()["cards"][0]
    await api.post(f"/api/study/cards/{card['id']}/review", json={"rating": 1})
    q = (await api.post(f"/api/study/lessons/{lid}/quiz", json={})).json()
    await api.post(f"/api/study/quizzes/{q['quiz_id']}/answers", json={"item": 0, "choice": 2})  # wrong: "spin"
    wrong = (await api.get("/api/study/wrong")).json()["answers"]
    assert wrong[0]["chosen"] == "spin" and wrong[0]["correct_answer"] == "create_publisher" and wrong[0]["t"] == 3.0
    hist = (await api.get("/api/study/history")).json()["reviews"]
    assert hist[0]["rating"] == 1 and hist[0]["log"]["interval_days"] <= 1 and hist[0]["front"] == card["front"]
    terms = (await api.get("/api/study/terms")).json()["terms"]
    assert [t["en"] for t in terms] == ["publisher"] and terms[0]["lessons"][0]["lesson_id"] == lid  # Kalman (UNVERIFIED) excluded
    assert (await api.get("/api/study/plan", params={"tz_offset_min": 9999})).status_code == 422
    assert (await api.get("/api/study/plan", params={"tz_offset_min": 180})).json()["due_now"] >= 1
