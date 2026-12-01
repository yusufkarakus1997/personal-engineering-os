"""V1.9 Career & portfolio: evidence-based scores (assisted work separated), CV built only from user
entries + evidence, posting comparison with anchored model extraction. Data is SYNTHETIC."""
from __future__ import annotations

import json
import shutil

import pytest

from backend.modules.career import competency as C

pytestmark = pytest.mark.anyio


def test_keyword_matching_is_word_bounded():
    assert C.matches("ROS 2 Nav2 ile otonom sürüş", "ros2") and C.matches("EKF ile sensör füzyonu", "fusion")
    assert not C.matches("broscience", "ros2") and not C.matches("c++", "python")
    assert C.matches("C++17 and python3", "cpp") and C.matches("python3", "python")  # versions allowed (found by the live test)
    assert not C.matches("we can help", "embedded") and C.matches("CAN bus", "embedded")
    req = C.posting_requirements("We need C++, ROS 2, Docker and CUDA experience; Kalman filter knowledge is a plus.")
    assert {"cpp", "ros2", "fusion"} <= set(req["competencies"]) and {"docker", "cuda"} <= set(req["skills"])


async def test_evidence_scores_separate_independent_and_assisted_work(api):
    # independent math attempts (mathlab) and an AI-assisted one
    for mode in ("independent", "independent", "hints"):
        r = await api.post(f"/api/os/mathlab/practice/check?mode={mode}", json={"op": "steps", "steps": ["(x+1)^2", "x^2+2x+1"]})
        assert r.status_code == 200
    # a project with a passing test (Project center)
    p = (await api.post("/api/os/projects/e/project", json={"title": "Sentetik tarım robotu", "description": "ROS 2 ve EKF ile lokalizasyon",
                                                             "tags": ["ros2", "kalman"]})).json()
    await api.post("/api/os/projects/e/result", json={"title": "T1", "project_id": p["id"], "result": "pass"})
    await api.post("/api/os/career/e/selfassessment", json={"title": "C++", "competency": "cpp", "level": 3})
    d = (await api.get("/api/os/career/competencies")).json()
    math = d["competencies"]["math"]
    assert math["parts"]["independent"]["count"] == 2 and math["parts"]["independent"]["points"] == 10 and math["assisted_count"] == 1
    assert d["competencies"]["ros2"]["parts"]["projects"]["points"] == 10  # passing tests: 2 × 5
    assert d["competencies"]["cpp"]["evidence_score"] == 0 and d["competencies"]["cpp"]["self_level"] == 3  # self-report not scored
    assert "sertifika değildir" in d["note"]


async def test_cv_uses_only_user_entries_and_evidence(api):
    r = await api.get("/api/os/career/cv.md")
    assert r.status_code == 422  # no profile yet: nothing is invented
    await api.post("/api/os/career/e/profile", json={"title": "Test Kullanıcı", "headline": "Robotik mühendisliği öğrencisi", "summary": "Kendi yazdığım özet."})
    await api.post("/api/os/career/e/portfolio", json={"title": "Sentetik robot", "user_contribution": "EKF düğümünü yazdım ve test ettim.",
                                                         "ai_contribution": "Kod incelemesinde model önerileri kullanıldı.", "technologies": ["ROS 2", "Python"]})
    await api.post("/api/os/career/e/portfolio", json={"title": "Gizli taslak", "user_contribution": "x", "include_in_cv": False})
    await api.post("/api/os/career/e/selfassessment", json={"title": "Linux", "competency": "linux", "level": 4})
    cv = (await api.get("/api/os/career/cv.md")).text
    assert cv.startswith("# Test Kullanıcı") and "Kendi yazdığım özet." in cv and "EKF düğümünü yazdım" in cv
    assert "Yapay zekâ desteği: Kod incelemesinde" in cv and "Gizli taslak" not in cv
    assert "Öz değerlendirme (kanıtı sınırlı): Linux" in cv and "## Deneyim" not in cv  # no experience entered -> none shown
    for word in ("|", "<table", "<img"):
        assert word not in cv.split("\n", 3)[-1]  # ATS-friendly: no tables/images in the body
    md = (await api.get("/api/os/career/portfolio.md")).text
    assert "**Kullanıcı katkısı:** EKF düğümünü" in md and "**Yapay zekâ katkısı:**" in md


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="needs Chrome")
async def test_cv_pdf_export(api):
    await api.post("/api/os/career/e/profile", json={"title": "Test Kullanıcı Çağrı Şişli"})
    r = await api.get("/api/os/career/cv.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-") and r.headers["content-disposition"].startswith("attachment")


async def test_posting_comparison_anchors_model_output(api, fake):
    fake.responder = lambda payload: json.dumps({"requirements": ["ROS 2", "Kalman filter", "10 years of Rust", "Gazebo"]})
    text = "Junior robotics engineer: ROS 2, Python, Gazebo simulation, Kalman filter basics. Nice to have: Docker."
    res = (await api.post("/api/os/career/postings/compare", json={"text": text, "use_model": True, "title": "Sentetik ilan"})).json()
    assert res["model_requirements"] == ["ROS 2", "Kalman filter", "Gazebo"] and res["model_dropped_not_in_posting"] == 1
    comps = {r["competency"] for r in res["rows"]}
    assert {"ros2", "python", "fusion", "robotics"} <= comps and "docker" in res["unmatched_skills"]
    assert all(p["steps"] for p in res["plan"]) and "başvuru veya paylaşım yapılmaz" in res["note"]
    saved = (await api.get("/api/os/career/e/posting")).json()["items"]
    assert saved[0]["title"] == "Sentetik ilan"


async def test_portfolio_prefill_from_project_requires_user_contribution(api):
    p = (await api.post("/api/os/projects/e/project", json={"title": "EnergyGuard (sentetik)", "tags": ["embedded"]})).json()
    await api.post("/api/os/projects/e/decision", json={"title": "MCU seçimi", "project_id": p["id"], "decision": "STM32", "status": "accepted"})
    await api.post("/api/os/projects/e/result", json={"title": "Bench", "project_id": p["id"], "result": "pass", "environment": "bench"})
    item = (await api.post(f"/api/os/career/portfolio/from-project/{p['id']}", json={})).json()
    assert item["provenance"] == "imported" and item["include_in_cv"] is False and "SİZİN" in item["user_contribution"]
    assert "MCU seçimi" in item["architecture"] and "1/1" in item["tests"]
