"""V1.6 Engineering Mentor: answer keys never leak, AI help vs independent success, deterministic
checks, rubric totals computed by code, interviews, read-only code analysis safety."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from backend.modules.mentor import banks, codeanalysis

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[3]


async def test_challenge_key_is_hidden_and_independence_is_tracked(api, fake):
    s = (await api.post("/api/os/mentor/sessions", json={"mode": "challenge", "task_kind": "battery_sizing", "seed": 7})).json()
    assert "answer" not in json.dumps(s["task"]) and "params" not in s["task"]
    rec = (await api.get(f"/api/os/mentor/e/session/{s['id']}")).json()
    assert "answer" not in json.dumps(rec)  # the generic API cannot see it either
    exp = (await api.get("/api/os/mentor/export")).json()
    assert "tolerance" not in json.dumps(exp)
    key = banks.make_challenge("battery_sizing", 7)
    ok = (await api.post(f"/api/os/mentor/sessions/{s['id']}/submit", json={"answer": str(round(key["answer"], 3))})).json()
    assert ok["correct"] and ok["independent"]
    # second session: a hint from the model, then a correct answer -> correct but NOT independent
    s2 = (await api.post("/api/os/mentor/sessions", json={"mode": "challenge", "task_kind": "tipping", "seed": 3})).json()
    fake.responder = lambda payload: json.dumps({"reply": "İpucu: ağırlık merkezinden tekerleğe çizilen doğruyu düşünün."})
    m = (await api.post(f"/api/os/mentor/sessions/{s2['id']}/message", json={"text": "nereden başlamalıyım?"})).json()
    assert m["provenance"] == "model" and m["session"]["hints_used"] == 1
    sent = fake.calls[-1]["messages"]
    assert "NEVER reveal" in sent[0]["content"] and "<message>" in sent[-1]["content"]
    ans = banks.make_challenge("tipping", 3)["answer"]
    r2 = (await api.post(f"/api/os/mentor/sessions/{s2['id']}/submit", json={"answer": f"{ans:.4f}"})).json()
    assert r2["correct"] and not r2["independent"]
    # third: reveal then answer
    s3 = (await api.post("/api/os/mentor/sessions", json={"mode": "challenge", "task_kind": "bandwidth", "seed": 1})).json()
    sol = (await api.post(f"/api/os/mentor/sessions/{s3['id']}/reveal", json={})).json()
    r3 = (await api.post(f"/api/os/mentor/sessions/{s3['id']}/submit", json={"answer": str(sol["answer"])})).json()
    assert r3["correct"] and not r3["independent"]
    wrong = (await api.post("/api/os/mentor/sessions", json={"mode": "challenge", "task_kind": "motor_sizing", "seed": 2})).json()
    r4 = (await api.post(f"/api/os/mentor/sessions/{wrong['id']}/submit", json={"answer": "0.001"})).json()
    assert not r4["correct"]
    st = (await api.get("/api/os/mentor/stats")).json()
    assert st["by_mode"]["challenge"]["correct"] == 3 and st["by_mode"]["challenge"]["independent_correct"] == 1
    assert st["help"]["solutions_shown"] == 1 and st["help"]["hints"] == 1


async def test_math_exam_is_checked_deterministically_without_model(api, fake):
    calls = fake.chat_calls
    for seed in range(40):
        s = (await api.post("/api/os/mentor/sessions", json={"mode": "exam", "seed": seed})).json()
        if s["task"]["id"] in ("d1", "i1", "o1") or seed == 39:
            break
    m = (await api.post(f"/api/os/mentor/sessions/{s['id']}/message", json={"text": "çözümü söyler misin?"})).json()
    assert m["provenance"] == "computed" and "yardım verilmez" in m["reply"] and fake.chat_calls == calls
    bank = {p["id"]: p for p in json.loads((ROOT / "backend/modules/mathlab/problems.json").read_text())["problems"]}
    p = bank[s["task"]["id"]]
    ref = p["expect"]["value"]
    good = ";".join(ref) if isinstance(ref, list) else ref
    r = (await api.post(f"/api/os/mentor/sessions/{s['id']}/submit", json={"answer": good})).json()
    assert r["correct"] and r["independent"], (p["id"], r)
    s2 = (await api.post("/api/os/mentor/sessions", json={"mode": "exam", "seed": 5})).json()
    bad = (await api.post(f"/api/os/mentor/sessions/{s2['id']}/submit", json={"answer": "x^17 + 42"})).json()
    assert bad["correct"] is False


async def test_rubric_total_is_computed_by_code_not_by_the_model(api, fake):
    fake.responder = lambda payload: json.dumps({"scores": [
        {"criterion": "Gereksinim karşılama", "score": 4, "justification": "tüm gereksinimler"},
        {"criterion": "Bileşen ayrımı ve arayüzler", "score": 2, "justification": "arayüz belirsiz"},
        {"criterion": "Uydurma ölçüt", "score": 4, "justification": "x"},
        {"criterion": "Hata ve güvenlik düşünülmüş mü", "score": 9, "justification": "aşırı"}], "feedback": "iyi başlangıç", "total": 99})
    r = (await api.post("/api/os/mentor/evaluate", json={"rubric": "architecture", "question": "Tarım robotu yazılım mimarisi?", "answer": "Nav2 + EKF + ..."})).json()
    ev = r["evaluation"]
    assert {s["criterion"] for s in ev["scores"]} == {"Gereksinim karşılama", "Bileşen ayrımı ve arayüzler", "Hata ve güvenlik düşünülmüş mü"}
    assert max(s["score"] for s in ev["scores"]) == 4  # clamped
    assert ev["total"] == banks.weighted_total(ev["scores"], "architecture") == round(100 * (3 * 4 + 3 * 2 + 2 * 4) / (4 * 10), 1)
    assert r["missing_criteria"] == ["Ölçeklenebilirlik ve bakım"] and "hatalı olabilir" in r["disclaimer"] and ev["provenance"] == "model"
    bad = await api.post("/api/os/mentor/evaluate", json={"rubric": "nope", "question": "q", "answer": "a"})
    assert bad.status_code == 422


async def test_interview_flow(api, fake):
    iv = (await api.post("/api/os/mentor/interviews", json={"role": "ros2"})).json()
    assert len(iv["items"]) == 5 and "QoS" in iv["items"][0]["q"]
    fake.responder = lambda payload: json.dumps({"scores": [{"criterion": "Teknik doğruluk", "score": 3, "justification": "doğru"},
                                                            {"criterion": "Derinlik", "score": 2, "justification": "kısa"}], "feedback": "örnek ekleyin"})
    r = (await api.post(f"/api/os/mentor/interviews/{iv['id']}/evaluate", json={"answers": ["best_effort ve keep_last…", "", "a", "b", "c"]})).json()
    items = r["interview"]["items"]
    assert items[1]["total"] == 0.0 and items[0]["total"] == banks.weighted_total(items[0]["scores"], "interview")
    assert r["interview"]["status"] == "evaluated" and "hatalı olabilir" in r["disclaimer"]


@pytest.fixture
def code_dir():
    d = ROOT / "tests" / "backend" / "eos" / "_tmp_code"
    shutil.rmtree(d, ignore_errors=True)
    (d / "pkg" / "test").mkdir(parents=True)
    (d / "pkg" / "node.py").write_text(
        "import rclpy, subprocess\nfrom rclpy.node import Node\nclass Talker(Node):\n    def __init__(self):\n"
        "        super().__init__('t')\n        self.pub = self.create_publisher(String, 'chatter', 10)\n\n"
        "def risky(x):\n    try:\n        return eval(x)\n    except:\n        pass\n    subprocess.run(x, shell=True)\n"
        "API_KEY = 'abcd1234secretvalue'\nf = open('x.txt')\n")
    (d / "pkg" / "test" / "test_node.py").write_text("def test_ok():\n    assert True\n")
    (d / "pkg" / "package.xml").write_text("<package><name>pkg</name></package>")
    (d / ".env").write_text("TOKEN=supersecret\n")
    (d / "pkg" / "secrets.yaml").write_text("password: x")
    try:
        os.symlink("/etc", d / "pkg" / "etc_link")
    except OSError:
        pass
    yield d
    shutil.rmtree(d, ignore_errors=True)


async def test_code_analysis_is_read_only_scoped_and_hides_secrets(api, code_dir):
    before = {p: p.stat().st_mtime for p in code_dir.rglob("*") if p.is_file() and not p.is_symlink()}
    r = (await api.post("/api/os/mentor/code/analyze", json={"path": str(code_dir)})).json()
    kinds = {(f["kind"], f["message"].split(":")[0]) for f in r["findings"]}
    assert ("security", "eval/exec") in kinds and ("security", "shell=True") in kinds
    assert any(f["kind"] == "error_handling" for f in r["findings"]) and any(f["kind"] == "resource" for f in r["findings"])
    sec = [f for f in r["findings"] if f["kind"] == "secret"]
    assert sec and all("abcd1234" not in json.dumps(f) for f in sec)
    assert "supersecret" not in json.dumps(r) and r["skipped"]["secret_files"] >= 2
    assert r["metrics"]["ros"]["publishers"] == 1 and r["metrics"]["ros_packages"] == 1 and r["metrics"]["test_files"] == 1
    assert any("QoS" in n for n in r["architecture_notes"])
    assert {p: p.stat().st_mtime for p in code_dir.rglob("*") if p.is_file() and not p.is_symlink()} == before  # nothing written
    for bad in ("/etc", "/tmp", str(Path.home()), str(code_dir / "missing")):
        resp = await api.post("/api/os/mentor/code/analyze", json={"path": bad})
        assert resp.status_code == 422, bad
    assert codeanalysis.analyze(str(code_dir / "pkg" / "node.py"))["metrics"]["files"] == 1
