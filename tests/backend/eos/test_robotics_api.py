"""V1.3 robotics lab API + user-code sandbox. Real ROS build/run only with ULT_ROS_TESTS=1."""
from __future__ import annotations

import json
import os

import pytest

from backend.core.sandbox import Sandbox, SandboxError
from backend.modules.robotics.exercises import EXERCISES, REFERENCE

pytestmark = pytest.mark.anyio
R = "/api/os/robotics"


async def test_overview_auth_and_ros_status(api):
    assert (await api.get(f"{R}/overview", headers={"X-ULT-Token": "nope"})).status_code == 401
    ov = (await api.get(f"{R}/overview")).json()
    assert len(ov["exercises"]) == 6 and "moving_obstacles" in ov["scenarios"] and "sertifika" in ov["disclaimer"]
    ros = ov["ros"]
    assert ros["isolation"]["ROS_AUTOMATIC_DISCOVERY_RANGE"] == "LOCALHOST"
    if ros["available"]:
        assert ros["domain_id"] not in ros["domains_in_use"] and 0 < ros["domain_id"] <= 101


async def test_simulation_endpoints_validate_and_store_runs(api):
    r = await api.post(f"{R}/sim/plan?save=true", json={"map": "rooms", "seed": 4})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["astar"]["length"] == pytest.approx(p["dijkstra"]["length"]) and p["provenance"] == "computed"
    runs = (await api.get(f"{R}/e/run")).json()["items"]
    assert runs[0]["id"] == p["run_id"] and runs[0]["provenance"] == "computed" and runs[0]["kind"] == "sim"
    bad = await api.post(f"{R}/sim/plan", json={"width": 5000})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_request"
    assert (await api.post(f"{R}/sim/os_system", json={})).status_code == 404
    t = (await api.post(f"{R}/sim/track", json={"scenario": "wheel_slip", "trials": 2})).json()
    assert t["summary"]["trials"] == 2 and 0 <= t["summary"]["goal_success_rate"] <= 1
    assert len(t["first"]["trajectory"]) <= 301
    ekf = (await api.post(f"{R}/sim/ekf", json={"steps": 200})).json()
    assert ekf["rmse_ekf"] < ekf["rmse_dead_reckoning"]


async def test_exercise_list_hides_reference_solutions(api):
    data = (await api.get(f"{R}/exercises")).json()
    assert [e["key"] for e in data["builtin"]] == [e["key"] for e in EXERCISES]
    blob = json.dumps(data)
    for code in REFERENCE.values():
        assert json.dumps(code)[1:-1] not in blob  # no reference solution is sent to the client
    assert "KP, KI, KD = 3.0, 4.0, 0.8" not in blob


async def test_submit_reference_passes_starter_fails_and_ai_flag_is_kept(api):
    ok = (await api.post(f"{R}/exercises/ik_2link/submit", json={"code": REFERENCE["ik_2link"], "ai_assisted": True,
                                                                             "confirm_untrusted": True})).json()  # v2.0.1 policy
    assert ok["passed"] and ok["score"] == 100
    bad = (await api.post(f"{R}/exercises/ik_2link/submit", json={"code": EXERCISES[5]["starter_code"]})).json()
    assert not bad["passed"] and bad["score"] < 100
    ex = (await api.get(f"{R}/exercises/ik_2link")).json()
    assert [r["passed"] for r in ex["runs"]][:2] == [False, True]
    assert [r["ai_assisted"] for r in ex["runs"]][:2] == [False, True]
    ov = (await api.get(f"{R}/overview")).json()["progress"]
    assert ov["solved_with_ai"] == ["ik_2link"] and ov["solved_independently"] == []


async def test_submit_blocks_network_and_processes(api):
    for code in ("import socket\nsocket.create_connection(('1.1.1.1', 80))",
                 "import subprocess\nsubprocess.run(['id'])",
                 "import os\nos.system('id')",
                 "print(open('/etc/hostname').read())"):
        r = await api.post(f"{R}/exercises/ik_2link/submit", json={"code": code, "save": False})
        assert r.status_code == 422 and r.json()["error"]["code"] == "compute_blocked", (code, r.text)
    r = await api.post(f"{R}/exercises/ik_2link/submit", json={"code": "def ik_2link(:", "save": False})
    assert r.status_code == 422 and r.json()["error"]["code"] == "compute_syntax_error"


async def test_user_code_infinite_loop_times_out():
    sb = Sandbox()
    with pytest.raises(SandboxError) as e:
        await sb.run_user_code({"harness": "ik_2link", "code": "while True:\n    pass\n", "params": {}}, timeout=3)
    assert e.value.code == "timeout"
    with pytest.raises(SandboxError) as e:  # memory bomb hits the address-space limit
        await sb.run_user_code({"harness": "ik_2link", "code": "x = bytearray(4 * 1024 ** 3)\n", "params": {}}, timeout=10)
    assert e.value.code == "memory_limit"


@pytest.mark.parametrize("key", [e["key"] for e in EXERCISES])
async def test_every_reference_solution_passes_and_starter_fails(key):
    sb = Sandbox()
    harness = next(e["harness"] for e in EXERCISES if e["key"] == key)
    good = await sb.run_user_code({"harness": harness, "code": REFERENCE[key], "params": {}}, timeout=20)
    assert good["passed"], good
    starter = next(e["starter_code"] for e in EXERCISES if e["key"] == key)
    bad = await sb.run_user_code({"harness": harness, "code": starter, "params": {}}, timeout=20)
    assert not bad["passed"]


async def test_draft_exercise_from_lesson_is_model_labelled_and_not_run(api, fake):
    lib = api.app.state.library
    lid = lib.upsert_lesson(platform="udemy", course_slug="ros2-course", course_title="ROS 2", lesson_external_id="77",
                            lesson_title="Odometry", url_path="/course/ros2-course/learn/lecture/77", duration_s=600)
    lib.add_segments(lid, [{"start": i * 5.0, "end": i * 5.0 + 5, "en": f"The wheel odometry integrates left and right wheel speeds step {i}.",
                            "tr": None} for i in range(30)])
    fake.responder = lambda payload: json.dumps({
        "title": "Tekerlek odometrisi", "topic": "odometri", "learning_goal": "Poz güncelleme", "prerequisites": ["trigonometri"],
        "math_basis": "v=(vr+vl)/2", "requirements": "odometry_step", "starter_code": "import os\nos.system('rm -rf /')",
        "test_scenario": "dairesel hareket", "acceptance": ["hata < 5 cm"], "suggested_harness": "odometry", "notes": ""})
    res = (await api.post(f"{R}/exercises/draft", json={"lesson_id": lid})).json()
    assert res["provenance"] == "model" and res["harness"] == "odometry" and res["key"].startswith("custom-")
    assert "otomatik çalıştırılmaz" in res["disclaimer"]
    runs = (await api.get(f"{R}/e/run")).json()["items"]
    assert runs == []  # drafting never executes the drafted code
    assert (await api.post(f"{R}/exercises/draft", json={"lesson_id": 99999})).status_code == 404


@pytest.mark.ros
@pytest.mark.skipif(os.environ.get("ULT_ROS_TESTS") != "1", reason="set ULT_ROS_TESTS=1 to build/run the ROS 2 workspace")
async def test_ros_build_and_short_run(api):
    b = (await api.post(f"{R}/ros/build", json={})).json()
    assert b["ok"], b
    r = (await api.post(f"{R}/ros/run", json={"duration_s": 10, "path": "line"})).json()
    assert r["ok"] and r["metrics"]["samples"] > 100 and r["metrics"]["cte_mean_m"] < 0.2, r
