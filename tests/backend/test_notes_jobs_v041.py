"""v0.4.1: independent checks for note labels, the human-labelled evaluation
format, and background-job starvation (checkpoints, retries, duplicates)."""
import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from backend.notes import (SOURCE_PARAPHRASED, UNVERIFIED, anchor_check, apply_verdict, chunk_segments,
                           ground_chunk)

from .conftest import running_app, subtitle_of
from .test_library_notes import SESSION, entail_verdicts, notes_responder, wait_notes

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import notes_eval  # noqa: E402

pytestmark = pytest.mark.anyio


# ------------------------------------------------------------ anchors
def test_anchor_check_catches_wrong_numbers_identifiers_and_terms():
    src = "Now we publish the message on the /chatter topic every 500 milliseconds using a timer callback."
    assert anchor_check("Mesaj her 500 ms'de /chatter topic'ine yayınlanır.", src)[0]
    ok, bad = anchor_check("Mesaj her 2 saniyede bir yayınlanır.", src)
    assert not ok and bad == ["number:2"]
    ok, bad = anchor_check("self.create_subscription çağrılır.", "We call self.create_publisher(String, 'chatter', 10).")
    assert not ok and bad == ["identifier:self.create_subscription"]
    assert anchor_check("self.create_publisher çağrılır.", "We call self.create_publisher(String, 'chatter', 10).")[0]
    terms = [("Kalman filter", "Kalman filtresi"), ("topic", "topic"), ("Denavit-Hartenberg", "Denavit-Hartenberg")]
    ok, bad = anchor_check("Kalman filtresi kullanılarak konum kestirilir.", "We estimate the position with a particle filter.", terms)
    assert not ok and bad == ["term:Kalman filter"]
    assert anchor_check("Mesaj topic'e gider.", "The message goes out.", terms)[0]  # generic term: not an anchor
    assert anchor_check("İki eklem vardır, ROS 2 kullanılır.", "There are two joints and we use ROS 2.")[0]
    assert not anchor_check("Üç eklem vardır.", "There are two joints.")[0]
    fk = "The forward kinematics maps the joint angles to the end effector pose."
    assert anchor_check("Ters kinematik uç işlevci pozundan açıları bulur.", fk)[1] == ["opposite:inverse kinematic≠forward kinematic"]
    assert anchor_check("İleri kinematik pozu hesaplar.", fk)[0]
    assert anchor_check("Mesaj /scan topic'ine gider.", "We publish on the /chatter topic.")[1] == ["identifier:/scan"]
    assert not anchor_check("Abone (subscriber) mesajı alır.", "Now we publish the message.")[0]
    assert anchor_check("Kapalı çevrim kontrolde sensör ölçümü geri beslenir.", "With feedback the sensor reading goes back.")[0]


def test_anchor_scope_lesson_names_vs_local_values():
    terms = [("ROS 2", "ROS 2"), ("PID", "PID")]
    # "ROS 2" is lesson context (written ros2 in commands); its digit is not a value
    assert anchor_check("ROS 2 paketi oluşturulur.", "And now we create a new package with ros2 pkg create.", terms)[0]
    assert anchor_check("ROS 2 düğümü yazılır.", "Then we create a class.", terms, context="ROS 2 first node ~/ros2_ws")[0]
    assert anchor_check("rclpy içe aktarılır.", "We import it here.", context="We import rclpy and Node.")[0]
    assert not anchor_check("rclcpp içe aktarılır.", "We import it here.", context="We import rclpy and Node.")[0]
    assert not anchor_check("PID ayarlanır.", "A rapid change.", terms)[0]  # "pid" inside "rapid" is not the term
    assert anchor_check("Timer 1 saniyede bir çalışır.", "So self.create_timer(1.0, self.timer_callback).")[0]
    assert not anchor_check("Timer 5 saniyede bir çalışır.", "Next line.", context="create_timer(5.0)")[0]  # values stay local


def test_copied_line_markers_do_not_break_literal_checks():
    chunk = [{"start": 15.0, "end": 18.0, "en": "We create it with ros2 pkg create my_robot_controller --build-type ament_python."}]
    g, _ = ground_chunk({"code": [{"language": "bash", "code": "ros2 pkg create my_robot_controller --build-type ament_python [s=15.0]", "t": 15.0}]}, chunk)
    assert g["code"][0]["label"] == "SOURCE_EXTRACTED" and "[s=" not in g["code"][0]["code"]


def test_model_verdict_alone_never_verifies():
    chunk = SESSION["segments"]
    raw = {"key_points": [
        {"text": "Publisher oluşturulur.", "quote": "We call self.create_publisher", "t": 3.0},
        {"text": "Hız formülü verilir.", "quote": "", "t": 6.0},                                  # timestamp only
        {"text": "Publisher 20 mesaj kuyruğu kullanır.", "quote": "We call self.create_publisher", "t": 3.0},  # wrong number
    ]}
    g, checks = ground_chunk(raw, chunk)
    for c in checks:
        apply_verdict(c, "supported")  # the model says yes to everything
    labels = {x["text"]: (x["label"], x.get("reason")) for x in g["key_points"]}
    assert labels["Publisher oluşturulur."] == (SOURCE_PARAPHRASED, None)
    assert labels["Hız formülü verilir."] == (UNVERIFIED, "model_check_only")
    assert labels["Publisher 20 mesaj kuyruğu kullanır."] == (UNVERIFIED, "anchor_mismatch")
    assert g["key_points"][2]["mismatches"] == ["number:20"]


async def test_pipeline_never_shows_a_wrong_number_as_verified(api, fake, settings):
    """Priority error: a claim that is not in the source must not appear as verified
    lesson content, even when the model's own check says "supported"."""
    settings.notes_idle_s = 0

    def responder(payload):
        sys_ = payload["messages"][0]["content"]
        if "study notes" in sys_:
            return json.dumps({"key_points": [
                {"text": "Publisher, 'chatter' topic'i ve 10 kuyruk boyutuyla oluşturulur.", "quote": "We call self.create_publisher(String, 'chatter', 10)", "t": 3.0},
                {"text": "Publisher 50 kuyruk boyutuyla oluşturulur.", "quote": "We call self.create_publisher(String, 'chatter', 10)", "t": 3.0}]})
        if sys_.startswith("You verify Turkish note items"):
            items = entail_verdicts(payload["messages"][-1]["content"])
            return json.dumps({"results": [dict(r, verdict="supported") for r in json.loads(items)["results"]]})
        if sys_.startswith("Combine the given Turkish"):
            return json.dumps({"summary": "Publisher oluşturulur."})
        return "ÇEV|" + subtitle_of(payload)
    fake.responder = responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    n = await wait_notes(api, (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"])
    c = n["content"]
    assert [x["text"] for x in c["key_points"]] == ["Publisher, 'chatter' topic'i ve 10 kuyruk boyutuyla oluşturulur."]
    (u,) = c["unverified"]
    assert "50" in u["text"] and u["reason"] == "anchor_mismatch"
    assert n["stats"]["rejected_by_anchor"] == 1


# --------------------------------------------------- evaluation format
def test_notes_eval_metrics_on_the_example_file():
    ds = json.loads((ROOT / "tests/notes_eval/example_labeled.json").read_text())
    r = notes_eval.score([ds])
    assert (r["tp"], r["fp"], r["fn"], r["tn"], r["judged"]) == (4, 1, 1, 2, 8)
    assert r["precision"] == 0.8 and r["recall"] == 0.8 and r["f1"] == 0.8
    assert r["false_verification_rate"] == 0.333  # 1 of 3 not-supported items shown as verified
    assert r["unsupported_claim_rate"] == 0.25 and r["shown_unsupported_rate"] == 0.2
    assert r["timestamp_accuracy"] == 0.75  # 3 of 4 verified items within ±5 s
    assert r["false_verifications"] == [{"text": "Timer callback: QoS derinliği 10 olan bir kuyruk kullanır.",
                                         "label": "SOURCE_PARAPHRASED", "human": "unsupported"}]


def test_notes_eval_items_cover_every_section():
    content = {"key_points": [{"text": "a", "t": 1.0, "label": SOURCE_PARAPHRASED, "evidence": {"text": "src"}}],
               "terms": [{"en": "node", "tr": "node", "t": 2.0, "label": "SOURCE_EXTRACTED"}],
               "objectives": ["eski biçim"], "unverified": [{"category": "concepts", "text": "x", "t": None, "reason": "no_evidence"}],
               "ai_explanations": [{"topic": "t", "text": "bg"}], "summary": "özet", "summary_label": SOURCE_PARAPHRASED}
    items = notes_eval.items_from_content(content)
    assert [(i["category"], i["pipeline_label"]) for i in items] == [
        ("objectives", None), ("key_points", SOURCE_PARAPHRASED), ("terms", "SOURCE_EXTRACTED"),
        ("concepts", "UNVERIFIED"), ("ai_explanation", "AI_EXPLANATION"), ("summary", SOURCE_PARAPHRASED)]
    assert all(i["human"] is None for i in items)


# ------------------------------------------------------- starvation
LONG = dict(SESSION, lesson_id="77", segments=[
    {"start": float(i * 3), "end": float(i * 3 + 3),
     "en": f"In part {i} we discuss the publisher node and its timer callback in detail, step {i}. " * 5}
    for i in range(30)])


async def live_loop(api, stop: asyncio.Event, lat: list, gap=0.15):
    i = 0
    while not stop.is_set():
        t0 = time.perf_counter()
        r = await api.post("/api/translate", json={"text": f"Live caption number {i} while notes wait."})
        assert r.status_code == 200
        lat.append(time.perf_counter() - t0)
        i += 1
        await asyncio.sleep(gap)


async def test_continuous_live_captions_pause_notes_then_notes_finish(api, fake, settings):
    settings.notes_idle_s, settings.notes_poll_s = 0.6, 0.05
    fake.responder, fake.delay = notes_responder, 0.1
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    stop, lat = asyncio.Event(), []
    task = asyncio.create_task(live_loop(api, stop, lat))
    await asyncio.sleep(0.3)
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    seen = set()
    for _ in range(30):  # 3 s of continuous live captions
        n = (await api.get(f"/api/library/notes/{nid}")).json()
        seen.add((n["status"], (n.get("progress") or {}).get("waiting")))
        await asyncio.sleep(0.1)
    calls_during = len([c for c in fake.calls if c.get("format")])
    stop.set()
    await task
    assert ("paused", "live") in seen and calls_during == 0  # notes never took the GPU from live captions
    assert sorted(lat)[int(0.95 * len(lat))] < 0.5
    n = await wait_notes(api, nid, timeout=15)
    assert n["status"] == "done"


async def test_paused_video_lets_notes_run_without_the_long_idle_wait(api, fake, settings):
    settings.notes_idle_s, settings.notes_poll_s = 30.0, 0.05  # would wait 30 s without the pause signal
    fake.responder = notes_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    await api.post("/api/translate", json={"text": "The last live caption before the pause."})
    await api.post("/api/activity", json={"state": "paused"})
    t0 = time.perf_counter()
    n = await wait_notes(api, (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"], timeout=10)
    assert n["status"] == "done" and time.perf_counter() - t0 < 6
    assert (await api.post("/api/activity", json={"state": "rewinding"})).status_code == 422


async def test_cancel_keeps_the_checkpoint_and_the_next_start_resumes(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder, fake.delay = notes_responder, 0.05
    lid = (await api.post("/api/library/session", json=LONG)).json()["lesson"]
    chunks = len(chunk_segments([{"start": s["start"], "en": s["en"]} for s in LONG["segments"]]))
    assert chunks >= 3
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    for _ in range(200):
        p = (await api.get(f"/api/library/notes/{nid}")).json().get("progress") or {}
        if p.get("chunks_done", 0) >= 2:
            break
        await asyncio.sleep(0.02)
    assert (await api.delete(f"/api/library/notes/{nid}")).json()["cancelled"]
    await asyncio.sleep(0.2)
    n = (await api.get(f"/api/library/notes/{nid}")).json()
    assert n["status"] == "cancelled" and n["progress"]["chunks_done"] >= 2
    r = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()
    assert r["notes_id"] == nid and r.get("resumed")
    n = await wait_notes(api, nid, timeout=20)
    assert n["status"] == "done" and n["stats"]["resumed"] == 1
    extraction = [c for c in fake.calls if "study notes" in c["messages"][0]["content"]]
    assert len(extraction) <= 2 * chunks + 1  # done parts were not asked again (one in-flight call may repeat)


async def test_backend_restart_resumes_jobs_from_their_checkpoint(settings, fake):
    settings.notes_idle_s = 0
    fake.responder, fake.delay = notes_responder, 0.05
    async with running_app(settings, fake) as api:
        lid = (await api.post("/api/library/session", json=LONG)).json()["lesson"]
        nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
        for _ in range(200):
            p = (await api.get(f"/api/library/notes/{nid}")).json().get("progress") or {}
            if p.get("chunks_done", 0) >= 1:
                break
            await asyncio.sleep(0.02)
    first = len([c for c in fake.calls if "study notes" in c["messages"][0]["content"]])
    async with running_app(settings, fake) as api:  # "restart"
        n = await wait_notes(api, nid, timeout=20)
        assert n["status"] == "done" and n["stats"]["resumed"] == 1
    chunks = len(chunk_segments([{"start": s["start"], "en": s["en"]} for s in LONG["segments"]]))
    total = len([c for c in fake.calls if "study notes" in c["messages"][0]["content"]])
    assert first >= 2 and total <= 2 * chunks + 1


async def test_duplicate_jobs_are_prevented(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder, fake.delay = notes_responder, 0.05
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    a = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()
    b = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()
    assert a["notes_id"] == b["notes_id"] and b["existing"] and not a["existing"]
    await wait_notes(api, a["notes_id"])
    c = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()
    assert c == {"notes_id": a["notes_id"], "status": "done", "existing": True}  # same transcript: no new job
    d = (await api.post(f"/api/library/lessons/{lid}/notes", json={"regenerate": True})).json()
    assert d["notes_id"] != a["notes_id"] and not d["existing"]
    await wait_notes(api, d["notes_id"])


async def test_model_errors_are_retried_with_backoff(api, fake, settings):
    settings.notes_idle_s, settings.notes_retry_base_s = 0, 0.15
    fake.responder = notes_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    fake.mode = "500"  # Ollama fails for a while
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    await asyncio.sleep(0.25)
    fake.mode = "ok"
    n = await wait_notes(api, nid, timeout=10)
    assert n["status"] == "done" and n["stats"]["retries"] >= 1


async def test_failed_job_keeps_checkpoint_and_resumes(api, fake, settings):
    settings.notes_idle_s, settings.notes_retries, settings.notes_retry_base_s = 0, 0, 0
    fake.responder = notes_responder
    lid = (await api.post("/api/library/session", json=SESSION)).json()["lesson"]
    fake.mode = "500"
    nid = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()["notes_id"]
    n = await wait_notes(api, nid)
    assert n["status"] == "failed" and n["progress"] is not None
    fake.mode = "ok"
    r = (await api.post(f"/api/library/lessons/{lid}/notes", json={})).json()
    assert r["notes_id"] == nid and r.get("resumed")
    assert (await wait_notes(api, nid))["status"] == "done"


async def test_lesson_end_auto_notes(api, fake, settings):
    settings.notes_idle_s = 0
    fake.responder = notes_responder
    body = {"platform": "udemy", "course_slug": SESSION["course_slug"], "lesson_id": SESSION["lesson_id"]}
    assert (await api.post("/api/library/notes/auto", json=body)).json() == {"started": False, "reason": "unknown_lesson"}
    await api.post("/api/library/session", json=SESSION)
    r = (await api.post("/api/library/notes/auto", json=body)).json()
    assert r == {"started": False, "reason": "too_short", "segments": 4}
    settings.auto_notes_min_segments = 2
    r = (await api.post("/api/library/notes/auto", json=body)).json()
    assert r["started"] and r["status"] == "queued"
    again = (await api.post("/api/library/notes/auto", json=body)).json()
    assert not again["started"] and again["notes_id"] == r["notes_id"]  # lesson end + lesson change → one job
    n = await wait_notes(api, r["notes_id"])
    assert n["status"] == "done" and n["origin"] == "auto"
