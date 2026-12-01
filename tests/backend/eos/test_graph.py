"""V1.4 Personal Knowledge Graph: extraction from verified notes only, provenance separation,
cycles, learning paths, model proposals never auto-confirmed. Lesson data here is SYNTHETIC."""
from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.anyio

LESSON = {
    "platform": "udemy", "course_slug": "estimation-101", "lesson_id": "42", "lesson_title": "Kalman filter basics",
    "url_path": "/course/estimation-101/learn/lecture/42",
    "segments": [
        {"start": 5.0, "end": 9.0, "en": "The Kalman filter needs linear algebra and probability.", "tr": None},
        {"start": 9.0, "end": 14.0, "en": "The extended Kalman filter linearizes the model; the Kalman filter is the linear case.", "tr": None},
    ],
}
CONTENT = {
    "concepts": [
        {"name": "Kalman filter", "explanation": "Doğrusal sistemler için en iyi durum kestirimi.", "quote": "The Kalman filter needs linear algebra",
         "t": 5.0, "label": "SOURCE_EXTRACTED"},
        {"name": "Extended Kalman filter", "explanation": "Modeli doğrusallaştırır.", "quote": "The extended Kalman filter linearizes the model",
         "t": 9.0, "label": "SOURCE_PARAPHRASED"},
        {"name": "Quantum magic", "explanation": "uydurma", "quote": "", "t": None, "label": "UNVERIFIED"},
    ],
    "prerequisites": [{"text": "Linear algebra bilgisi", "quote": "needs linear algebra", "t": 5.0, "label": "SOURCE_EXTRACTED"}],
    "formulas": [{"latex": "K = P H^T (H P H^T + R)^{-1}", "quote": "Kalman filter gain", "t": 7.0, "label": "SOURCE_EXTRACTED"}],
}


async def _lesson_with_notes(api):
    await api.post("/api/library/session", json=LESSON)
    lib = api.app.state.library
    lid = [l for l in lib.lessons() if l["external_id"] == "42"][0]["id"]
    nid = lib.create_notes_job(lid, model="test", prompt_version="n2", source_hash="x")
    lib.update_notes(nid, status="done", content_json=CONTENT)
    return lid


async def test_import_takes_only_verified_items_with_evidence(api):
    lid = await _lesson_with_notes(api)
    await api.post("/api/os/graph/e/concept", json={"title": "Lineer cebir", "name_en": "Linear algebra"})
    res = (await api.post("/api/os/graph/import/notes", json={})).json()
    assert res["concepts_created"] == 2 and res["skipped_unverified"] == 1
    concepts = {c["title"]: c for c in (await api.get("/api/os/graph/e/concept")).json()["items"]}
    assert "Quantum magic" not in concepts  # UNVERIFIED items never become concepts
    kf = concepts["Kalman filter"]
    assert kf["provenance"] == "source" and kf["evidence"][0]["ref_id"] == lid and kf["evidence"][0]["t"] == 5.0
    assert kf["formulas"] == ["K = P H^T (H P H^T + R)^{-1}"]
    rels = (await api.get("/api/os/graph/e/relation")).json()["items"]
    pre = [r for r in rels if r["type"] == "prerequisite_of"]
    assert pre and all(r["status"] == "proposed" and r["provenance"] == "source" for r in pre)  # evidence, but not confirmed
    again = (await api.post("/api/os/graph/import/notes", json={})).json()
    assert again["concepts_created"] == 0 and again["relations_proposed"] == 0  # idempotent


async def test_model_proposals_are_labelled_and_never_confirmed(api, fake):
    await _lesson_with_notes(api)
    await api.post("/api/os/graph/import/notes", json={})
    fake.responder = lambda payload: json.dumps({"relations": [
        {"source": "Kalman filter", "target": "Extended Kalman filter", "type": "prerequisite_of", "reason": "EKF, KF'nin genellemesidir."},
        {"source": "Kalman filter", "target": "Warp drive", "type": "used_in", "reason": "uydurma"},
        {"source": "Extended Kalman filter", "target": "Kalman filter", "type": "example_of", "reason": "?"}]})
    res = (await api.post("/api/os/graph/propose", json={})).json()
    assert len(res["added"]) == 2 and res["rejected"][0]["target"] == "Warp drive"  # unknown concept refused
    kf_ekf = [a for a in res["added"] if a["type"] == "prerequisite_of"][0]
    assert kf_ekf["provenance"] == "source" and kf_ekf["evidence"] >= 1  # both names in the same transcript passage
    ex = [a for a in res["added"] if a["type"] == "example_of"][0]
    assert ex["provenance"] in ("source", "model")
    rels = (await api.get("/api/os/graph/e/relation")).json()["items"]
    assert all(r["status"] == "proposed" for r in rels)
    sent = fake.calls[-1]["messages"][-1]["content"]
    assert sent.startswith("<concepts>")


async def test_cycles_paths_and_user_decisions(api):
    for name in ("Lineer cebir", "Olasılık", "Kalman filtresi", "EKF", "Sensör füzyonu", "Lokalizasyon"):
        await api.post("/api/os/graph/e/concept", json={"title": name})
    async def link(a, b, t="prerequisite_of"):
        r = await api.post("/api/os/graph/link", json={"source": a, "target": b, "type": t})
        assert r.status_code == 200, r.text
        return r.json()
    await link("Lineer cebir", "Kalman filtresi")
    await link("Olasılık", "Kalman filtresi")
    await link("Kalman filtresi", "EKF")
    await link("EKF", "Sensör füzyonu")
    await link("Lokalizasyon", "Sensör füzyonu", "depends_on")  # localization depends on fusion
    concepts = {c["title"]: c["id"] for c in (await api.get("/api/os/graph/e/concept")).json()["items"]}
    p = (await api.get(f"/api/os/graph/path/{concepts['Lokalizasyon']}")).json()
    order = [s["title"] for s in p["steps"]]
    assert order[-1] == "Lokalizasyon" and order.index("Kalman filtresi") < order.index("EKF") < order.index("Sensör füzyonu")
    assert {"Lineer cebir", "Olasılık"} <= set(order[:2]) and not p["warnings"]  # all confirmed by the user
    await api.put(f"/api/os/graph/e/concept/{concepts['Lineer cebir']}", json={"mastery": "known"})
    p2 = (await api.get(f"/api/os/graph/path/{concepts['Lokalizasyon']}")).json()
    assert "Lineer cebir" not in [s["title"] for s in p2["steps"]] and p2["skipped_known"] == 1
    # a cycle is detected and blocks the path
    res = await link("Sensör füzyonu", "Kalman filtresi")
    assert res["cycles"] and {c["title"] for c in res["cycles"][0]} >= {"Kalman filtresi", "EKF", "Sensör füzyonu"}
    bad = await api.get(f"/api/os/graph/path/{concepts['Lokalizasyon']}")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "prerequisite_cycle"
    # rejecting the bad edge removes the cycle
    rid = res["relation"]["id"]
    assert (await api.post(f"/api/os/graph/relations/{rid}/reject", json={})).json()["relation"]["status"] == "rejected"
    assert (await api.get("/api/os/graph/cycles")).json()["cycles"] == []
    # duplicates and self loops are refused
    dup = await api.post("/api/os/graph/e/relation", json={"title": "x", "source_id": concepts["EKF"], "target_id": concepts["EKF"], "type": "related_to"})
    assert dup.status_code == 422
    g = (await api.get(f"/api/os/graph/graph?concept_id={concepts['EKF']}&depth=1")).json()
    assert {n["title"] for n in g["nodes"]} >= {"EKF", "Kalman filtresi", "Sensör füzyonu"}


async def test_seed_pack_is_proposed_and_search_works(api):
    res = (await api.post("/api/os/graph/seed", json={})).json()
    assert res["concepts"] == 6 and res["relations"] == 6
    rels = (await api.get("/api/os/graph/e/relation")).json()["items"]
    assert {r["provenance"] for r in rels} == {"imported"} and {r["status"] for r in rels} == {"proposed"}
    ids = {c["title"]: c["id"] for c in (await api.get("/api/os/graph/e/concept")).json()["items"]}
    p = (await api.get(f"/api/os/graph/path/{ids['Kalman filtresi']}")).json()
    assert p["warnings"]  # unconfirmed relations are flagged on the path
    hits = (await api.get("/api/os/graph/search?q=kalman")).json()["items"]
    assert any(h["title"].startswith("Kalman") for h in hits)
    ov = (await api.get("/api/os/graph/overview")).json()
    assert ov["concepts"] == 6 and ov["by_status"] == {"proposed": 6}
