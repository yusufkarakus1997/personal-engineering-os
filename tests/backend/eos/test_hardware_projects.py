"""V1.7 Hardware inventory + robot calculators + project management. Data is SYNTHETIC."""
from __future__ import annotations

import base64
import math
import shutil

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from backend.modules.hardware import robotcalc as R

pytestmark = pytest.mark.anyio


# ------------------------------------------------------------- calculators
def test_drive_torque_hand_computed_and_motor_check():
    r = R.drive_torque({"mass": 40, "wheel_radius": 0.1, "slope": 15, "driven_wheels": 2, "efficiency": 0.85, "rolling_resistance": 0.03,
                        "acceleration": 0.2, "safety_factor": 1.5, "motor_rated_torque": 5})
    g, th = 9.80665, math.radians(15)
    F = 40 * g * (math.sin(th) + 0.03 * math.cos(th)) + 40 * 0.2
    assert math.isclose(r["results"]["force"]["value"], F, rel_tol=1e-5)
    assert math.isclose(r["results"]["torque_per_motor"]["value"], F * 0.1 / (2 * 0.85), rel_tol=1e-5)
    assert r["verification"]["overall"] == "verified" and r["risk_status"] == "risk"  # 5 N·m < 1.5 × 7.1 N·m
    assert "güvenli kabul edilemez" in r["note"]


def test_slip_tipping_and_compatibility_findings():
    s = R.slip_risk({"mass": 40, "slope": 15, "friction": 0.5, "driven_load_share": 0.5, "acceleration": 0.2})
    assert s["risk_status"] == "risk" and s["results"]["margin"]["value"] < 1
    ok = R.slip_risk({"mass": 40, "slope": 5, "friction": 0.7, "driven_load_share": 1.0, "acceleration": 0.1})
    assert ok["risk_status"] == "ok"
    t = R.tipping({"cg_height": 0.4, "track_width": 0.5, "wheelbase": 0.6, "slope": 20})
    assert math.isclose(t["results"]["lateral_limit"]["value"], math.degrees(math.atan(0.25 / 0.4)), rel_tol=1e-4)
    assert t["risk_status"] == "ok" and t["warnings"] == []
    t2 = R.tipping({"cg_height": 0.4, "track_width": 0.5, "wheelbase": 0.6, "slope": 25})
    assert t2["warnings"]  # < 10° margin
    c = R.compatibility({"host": {"logic_v": 3.3, "interfaces": ["I2C", "USB"], "rail_current": 0.5},
                         "devices": [{"name": "IMU", "logic_v": 3.3, "interfaces": ["I2C"], "current_a": 0.01},
                                     {"name": "HC-SR04", "logic_v": 5, "interfaces": ["GPIO"], "current_a": 0.6}]})
    kinds = " ".join(x["issue"] for x in c["issues"])
    assert "mantık seviyesi" in kinds and "arayüz" in kinds and "hat sınırı" in kinds


@hsettings(max_examples=120, deadline=None)
@given(st.floats(1, 500), st.floats(0.02, 0.5), st.floats(0, 30), st.integers(1, 8))
def test_drive_torque_monotonic_in_slope_and_mass(m, rw, slope, n):
    a = R.drive_torque({"mass": m, "wheel_radius": rw, "slope": slope, "driven_wheels": n})["results"]["torque_per_motor"]["value"]
    b = R.drive_torque({"mass": m, "wheel_radius": rw, "slope": min(60, slope + 5), "driven_wheels": n})["results"]["torque_per_motor"]["value"]
    c = R.drive_torque({"mass": m * 2, "wheel_radius": rw, "slope": slope, "driven_wheels": n})["results"]["torque_per_motor"]["value"]
    assert b >= a * (1 - 1e-6) and math.isclose(c, 2 * a, rel_tol=1e-4)


def test_bandwidth_storage_units():
    b = R.bandwidth({"streams": [{"name": "kamera", "rate_hz": 30, "size_bytes": 921600, "compression": 0.1, "overhead": 0}], "link_capacity": 10})
    assert math.isclose(b["results"]["total"]["value"], 30 * 921600 * 8 * 0.1 / 1e6, rel_tol=1e-5) and b["risk_status"] == "risk"
    s = R.storage({"data_rate": {"value": 3, "unit": "MB/s"}, "duration": {"value": 4, "unit": "h"}, "disk": 256})
    assert math.isclose(s["results"]["total"]["value"], 43.2, rel_tol=1e-9)


# --------------------------------------------------------------------- API
async def test_inventory_csv_roundtrip_and_validation(api):
    for body in ({"title": "Jetson Orin Nano", "category": "sbc", "quantity": 1, "logic_v": 3.3, "interfaces": ["USB", "UART", "I2C"], "unit_cost": 499, "currency": "USD"},
                 {"title": "RPLIDAR A1", "category": "lidar", "quantity": 2, "unit_cost": 3500, "currency": "TRY", "status": "broken"}):
        assert (await api.post("/api/os/hardware/e/item", json=body)).status_code == 200
    ov = (await api.get("/api/os/hardware/overview")).json()
    assert ov["inventory_value"] == {"USD": 499.0, "TRY": 7000.0} and ov["broken"] == ["RPLIDAR A1"]
    csv_text = (await api.get("/api/os/hardware/export.csv")).text
    assert csv_text.splitlines()[0].startswith("title,category") and "USB;UART;I2C" in csv_text
    imp = (await api.post("/api/os/hardware/import.csv", json={"csv": csv_text})).json()
    assert imp["imported"] == 2
    bad = await api.post("/api/os/hardware/import.csv", json={"csv": "title,category,quantity\nX,warp_core,1\nY,imu,abc\n"})
    assert bad.status_code == 422 and len(bad.json()["error"]["details"]) == 2
    assert len((await api.get("/api/os/hardware/e/item")).json()["items"]) == 4  # nothing from the bad file
    calc = (await api.post("/api/os/hardware/calc/battery", json={"inputs": {"voltage": 24, "capacity": 20, "load": 120}})).json()
    assert calc["results"]["runtime"]["value"] == 2.88 and calc["provenance"] == "computed"
    assert (await api.post("/api/os/hardware/calc/nope", json={"inputs": {}})).status_code == 404


@pytest.mark.skipif(not shutil.which("google-chrome") or not shutil.which("pdftotext"), reason="needs Chrome + pdftotext")
async def test_datasheet_becomes_searchable_knowledge(api):
    from backend.notes import html_to_pdf
    item = (await api.post("/api/os/hardware/e/item", json={"title": "Sentetik IMU", "category": "imu"})).json()
    pdf = html_to_pdf("<!doctype html><meta charset=utf-8><p>SYNTH-IMU datasheet. Supply voltage 3.3 V. Gyroscope range 2000 dps.</p>")
    r = (await api.post("/api/os/hardware/datasheets", json={"item_id": item["id"], "file_name": "imu.pdf", "pdf_base64": base64.b64encode(pdf).decode()})).json()
    assert r["item"]["datasheet_doc_id"] == r["document"]["id"]
    hits = (await api.get("/api/knowledge/search?q=gyroscope range")).json()
    assert any("Veri sayfası" in (h.get("source_title") or "") for h in hits.get("results", hits.get("hits", [])))


async def test_project_dashboard_traceability_risk_fmea_bom(api):
    async def post(kind, body):
        r = await api.post(f"/api/os/projects/e/{kind}", json=body)
        assert r.status_code == 200, r.text
        return r.json()
    inv = (await api.post("/api/os/hardware/e/item", json={"title": "Motor", "category": "motor", "quantity": 1})).json()
    p = await post("project", {"title": "Farmerbot (sentetik)", "kind": "robot", "repo_path": "~/farmerbot_ws"})
    pid = p["id"]
    await post("requirement", {"title": "Eğim", "project_id": pid, "code": "REQ-1", "type": "performance"})
    await post("requirement", {"title": "Acil durdurma", "project_id": pid, "code": "REQ-2", "type": "safety"})
    await post("test", {"title": "T1 eğim simülasyonu", "project_id": pid, "requirement_codes": ["REQ-1"], "environment": "simulation"})
    await post("result", {"title": "T1 koşum", "project_id": pid, "test_title": "T1 eğim simülasyonu", "date": "2026-11-30", "result": "pass", "environment": "simulation"})
    await post("risk", {"title": "Batarya ısınması", "project_id": pid, "likelihood": 4, "impact": 5})
    await post("risk", {"title": "Teslim gecikmesi", "project_id": pid, "likelihood": 2, "impact": 2, "status": "closed"})
    await post("fmea", {"title": "Sürüş", "project_id": pid, "failure_mode": "motor sürücü aşırı ısınma", "severity": 9, "occurrence": 3, "detection": 4})
    await post("fmea", {"title": "Algı", "project_id": pid, "failure_mode": "LiDAR kirlenmesi", "severity": 6, "occurrence": 6, "detection": 5})
    await post("bom", {"title": "Motor", "project_id": pid, "item_id": inv["id"], "qty": 4, "unit_cost": 1500, "currency": "TRY", "status": "have"})
    await post("bom", {"title": "Jetson", "project_id": pid, "qty": 1, "unit_cost": 499, "currency": "USD"})
    await post("milestone", {"title": "Prototip", "project_id": pid, "due": "2020-01-01"})
    await post("progress", {"title": "2026-W48", "project_id": pid, "week": "2026-W48", "hours_self": 10, "hours_ai_assisted": 3})
    d = (await api.get(f"/api/os/projects/{pid}/dashboard")).json()
    rq = {x["code"]: x for x in d["requirements"]["rows"]}
    assert rq["REQ-1"]["verified_by_test"] and rq["REQ-1"]["sim_only"] and not rq["REQ-2"]["has_test"]
    assert d["risks"]["items"][0]["score"] == 20 and d["risks"]["items"][0]["band"] == "yüksek" and d["risks"]["open_high"] == 1
    assert d["risks"]["heatmap"][3][4] == 1 and sum(map(sum, d["risks"]["heatmap"])) == 1  # closed risk not on the heat map
    assert [f["rpn"] for f in d["fmea"]["top"]] == [180, 108] and d["fmea"]["high_severity"] == ["Sürüş"]
    assert d["bom"]["totals"] == {"TRY": 6000.0, "USD": 499.0} and d["bom"]["to_buy"] == {"USD": 499.0}
    assert d["bom"]["stock_issues"] == ["Motor: envanterde 1 adet, gereken 4"]
    assert d["milestones"]["overdue"] == ["Prototip"] and d["progress"]["hours_ai_assisted"] == 3
    bad = await api.post("/api/os/projects/e/risk", json={"title": "x", "project_id": pid, "likelihood": 9, "impact": 1})
    assert bad.status_code == 422
    await api.delete(f"/api/os/projects/e/project/{pid}")
    assert (await api.get("/api/os/projects/e/risk")).json()["items"] == []  # cascade
