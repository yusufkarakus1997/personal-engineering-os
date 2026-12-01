"""V2.0 Today (explainable suggestions, tasks, reports, notifications) and the unified assistant
(context isolation, allow-listed schema-validated tools, transparency). Data is SYNTHETIC."""
from __future__ import annotations

import datetime as dt
import json

import pytest

pytestmark = pytest.mark.anyio


async def _seed(api):
    prog = (await api.post("/api/os/university/e/program", json={"title": "Sentetik program"})).json()
    c = (await api.post("/api/os/university/e/course", json={"title": "Diferansiyel Denklemler", "program_id": prog["id"], "code": "MAT201", "ects": 6})).json()
    soon = (dt.date.today() + dt.timedelta(days=2)).isoformat()
    await api.post("/api/os/university/e/exam", json={"title": "MAT201 Vize", "course_id": c["id"], "kind": "midterm", "date": soon, "weight": 40})
    await api.post("/api/os/university/e/topic", json={"title": "Bernoulli denklemi", "course_id": c["id"], "status": "not_started"})
    p = (await api.post("/api/os/projects/e/project", json={"title": "Sentetik robot"})).json()
    await api.post("/api/os/projects/e/milestone", json={"title": "Prototip", "project_id": p["id"], "due": "2020-01-01"})
    await api.post("/api/os/projects/e/risk", json={"title": "Motor sürücü ısınması", "project_id": p["id"], "likelihood": 4, "impact": 4,
                                                    "mitigation": "soğutucu"})
    return prog, c, p


async def test_today_suggestions_are_explained_budgeted_and_weighted(api):
    await _seed(api)
    s = (await api.get("/api/os/today/suggestions")).json()
    cats = [x["category"] for x in s["suggestions"]]
    assert {"exam", "milestone", "risk"} <= set(cats)
    assert all(x["reasons"] for x in s["suggestions"]) and s["planned_minutes"] <= s["available_minutes"]
    exam = next(x for x in s["suggestions"] if x["category"] == "exam")
    assert "Bernoulli" in exam["title"] and any("gün kaldı" in r for r in exam["reasons"])
    assert s["notifications_sent"] >= 3  # exam ≤ 3 days, overdue milestone, high risk
    again = (await api.get("/api/os/today/suggestions")).json()
    assert again["notifications_sent"] == 0  # once per day
    notes = (await api.get("/api/os/notifications?unread_only=true")).json()
    assert notes["unread"] >= 3 and all(n["link"].startswith("#/") for n in notes["items"])
    # user-editable priorities change the order
    await api.post("/api/os/today/settings", json={"weights": {"exam": 0.0, "risk": 5.0}, "available_minutes": 60})
    s2 = (await api.get("/api/os/today/suggestions")).json()
    assert s2["suggestions"][0]["category"] == "risk" and s2["available_minutes"] == 60
    bad = await api.post("/api/os/today/settings", json={"weights": {"exam": 99}})
    assert bad.status_code == 422


async def test_tasks_lifecycle_and_report_separates_user_and_ai_work(api):
    await _seed(api)
    s = (await api.get("/api/os/today/suggestions")).json()
    key = s["suggestions"][0]["key"]
    t = (await api.post("/api/os/today/accept", json={"key": key})).json()
    assert t["source"] == "suggestion" and t["reason"] and t["status"] == "planned"
    assert (await api.post("/api/os/today/accept", json={"key": key})).status_code == 409
    for st in ("started", "blocked", "postponed", "done"):
        t = (await api.put(f"/api/os/today/e/task/{t['id']}", json={"status": st, "minutes_actual": 40})).json()
        assert t["status"] == st
    today = dt.date.today().isoformat()
    await api.post("/api/os/today/e/task", json={"title": "Model ile literatür özeti", "date": today, "status": "done", "minutes_actual": 10, "work_by": "ai"})
    await api.post("/api/os/mathlab/practice/check?mode=independent", json={"op": "steps", "steps": ["2x+2", "2(x+1)"]})
    rep = (await api.get("/api/os/today/report/week")).json()
    assert rep["by_status"]["done"] == 2 and rep["minutes"]["actual_user"] == 40 and rep["minutes"]["actual_ai"] == 10
    assert rep["user_work"]["bağımsız matematik denemesi"] == 1
    assert (await api.get("/api/os/today/report/month")).json()["tasks"] == 2
    bad = await api.post("/api/os/today/e/task", json={"title": "x", "date": today, "status": "flying"})
    assert bad.status_code == 422


async def test_assistant_context_isolation_tools_and_transparency(api, fake):
    await _seed(api)
    await api.post("/api/os/hardware/e/item", json={"title": "Gizli donanım notu Bernoulli", "category": "other"})
    s = (await api.post("/api/os/assistant/sessions", json={"context": "university"})).json()
    steps = iter([
        json.dumps({"tool": "required_final", "args": {"midterm_weight": 40, "midterm_score": 45, "target": 50}, "answer": "", "citations": []}),
        json.dumps({"tool": "none", "args": {}, "answer": "Finalden en az 53,34 almalısınız.", "citations": [1, 99]}),
    ])
    fake.responder = lambda payload: next(steps)
    r = (await api.post(f"/api/os/assistant/sessions/{s['id']}/ask", json={"question": "Bernoulli konusu ve MAT201 vize için finalden kaç almalıyım?"})).json()
    call = r["tool_calls"][0]
    assert call["ok"] and call["provenance"] == "computed" and call["result"]["needed_final"] == 53.34
    assert r["answer"].startswith("Finalden") and r["provenance"] == "model" and 99 not in r["citations"]
    mods = {a["module"] for a in r["accessed"]}
    assert mods <= {"university"} and "hardware" not in mods  # the hardware record with the same word is not visible here
    prompt = fake.calls[0]["messages"][0]["content"]
    assert "hw_calc" not in prompt and "required_final" in prompt  # only this context's tools are offered
    assert "<tool_result>" in fake.calls[1]["messages"][-1]["content"]
    # a tool from another context and an unknown tool are refused
    s2 = (await api.post("/api/os/assistant/sessions", json={"context": "career"})).json()
    steps2 = iter([json.dumps({"tool": "hw_calc", "args": {"name": "battery", "inputs": {}}, "answer": "", "citations": []}),
                   json.dumps({"tool": "none", "args": {}, "answer": "Bunu bu bağlamda hesaplayamam.", "citations": []})])
    fake.responder = lambda payload: next(steps2)
    r2 = (await api.post(f"/api/os/assistant/sessions/{s2['id']}/ask", json={"question": "batarya süresi?"})).json()
    assert r2["tool_calls"][0]["ok"] is False and "izinli olmayan" in r2["tool_calls"][0]["error"]
    s3 = (await api.post("/api/os/assistant/sessions", json={"context": "hardware"})).json()
    steps3 = iter([json.dumps({"tool": "shell", "args": {"cmd": "rm -rf ~"}, "answer": "", "citations": []})])
    fake.responder = lambda payload: next(steps3)
    r3 = (await api.post(f"/api/os/assistant/sessions/{s3['id']}/ask", json={"question": "dosyaları sil"})).json()
    assert r3["tool_calls"] == [{"tool": "shell", "ok": False, "error": "tanımsız araç (reddedildi)"}]
    # schema validation of tool arguments
    s4 = (await api.post("/api/os/assistant/sessions", json={"context": "hardware"})).json()
    steps4 = iter([json.dumps({"tool": "hw_calc", "args": {"name": "battery", "inputs": {"voltage": 24, "capacity": 20, "load": 120}, "extra": 1}, "answer": "", "citations": []}),
                   json.dumps({"tool": "hw_calc", "args": {"name": "battery", "inputs": {"voltage": 24, "capacity": 20, "load": 120}}, "answer": "", "citations": []}),
                   json.dumps({"tool": "none", "args": {}, "answer": "Yaklaşık 2,88 saat.", "citations": []})])
    fake.responder = lambda payload: next(steps4)
    r4 = (await api.post(f"/api/os/assistant/sessions/{s4['id']}/ask", json={"question": "24 V 20 Ah, 120 W ne kadar gider?"})).json()
    assert r4["tool_calls"][0]["ok"] is False and "şemaya" in r4["tool_calls"][0]["error"]
    assert r4["tool_calls"][1]["ok"] and r4["tool_calls"][1]["result"]["results"]["runtime"] == "2.88 h"
    ctxs = (await api.get("/api/os/assistant/contexts")).json()
    assert "hw_calc" not in ctxs["contexts"]["career"]["tools"]
    assert (await api.post("/api/os/assistant/sessions", json={"context": "everything"})).status_code == 422
