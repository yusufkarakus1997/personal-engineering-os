"""Live Engineering OS tests with the real local qwen3:8b (GPU). Run with `-m live`.
They check that model-backed features behave within their guarantees (labels, no invented
citations/requirements, tool results computed by code) — not the quality of the prose."""
from __future__ import annotations

import json
import time
import urllib.request

import httpx
import pytest

from backend.config import Settings
from backend.main import create_app

from ..conftest import BASE, EXT_ORIGIN, ROOT, TOKEN

pytestmark = [pytest.mark.live, pytest.mark.anyio]
OUT = ROOT / "benchmarks" / "results" / "live_os_outputs.json"
REC: list[dict] = []


def _ready() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as r:
            return any(m["name"] == "qwen3:8b" for m in json.load(r)["models"])
    except Exception:
        return False


if not _ready():
    pytest.skip("Ollama with qwen3:8b not reachable", allow_module_level=True)


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
async def live(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("live_os")
    s = Settings(db_path=tmp / "cache.sqlite3", token_path=tmp / "tok", library_path=tmp / "lib.sqlite3",
                 glossary_path=ROOT / "data" / "glossary.json", warmup_on_start=False)
    app = create_app(s, token=TOKEN)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE,
                                     headers={"X-ULT-Token": TOKEN, "Origin": EXT_ORIGIN}, timeout=240) as c:
            yield c
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(REC, ensure_ascii=False, indent=2))


async def _timed(c, method, path, **kw):
    t0 = time.perf_counter()
    r = await c.request(method, path, **kw)
    REC.append({"path": path, "status": r.status_code, "ms": round((time.perf_counter() - t0) * 1000), "body": r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text[:500]})
    return r


async def test_live_math_explanation_is_labelled_and_turkish(live):
    r = (await _timed(live, "POST", "/api/os/mathlab/explain", json={"op": "diff", "problem": "d/dx x^2*sin(x)", "result": "x**2*cos(x) + 2*x*sin(x)",
                                                                     "verification": "verified", "mode": "explain"})).json()
    assert r["provenance"] == "model" and not r["empty"] and any(ch in " ".join(r["steps"]).lower() for ch in "çğıöşü")


async def test_live_assistant_uses_a_deterministic_tool_or_answers_without_invented_citations(live):
    s = (await live.post("/api/os/assistant/sessions", json={"context": "university"})).json()
    r = (await _timed(live, "POST", f"/api/os/assistant/sessions/{s['id']}/ask",
                      json={"question": "Vizeden 45 aldım, vize ağırlığı %40. Dersi 50 ile geçmek için finalden en az kaç almalıyım? Hesap aracını kullan."})).json()
    assert r["provenance"] == "model" and r["citations"] == []  # no passages exist in this empty context
    ok_calls = [c for c in r["tool_calls"] if c["ok"]]
    if ok_calls:  # the model chose the tool: the number must come from code
        assert ok_calls[0]["tool"] == "required_final" and ok_calls[0]["result"]["needed_final"] == 53.34
    assert all(c["tool"] in ("required_final", "exam_plan", "gpa", "math", "search") for c in r["tool_calls"])


async def test_live_posting_extraction_keeps_only_verbatim_requirements(live):
    text = ("We are hiring a ROS 2 developer. Requirements: C++17, Python, Nav2, Gazebo simulation experience, "
            "Kalman filter or EKF based localization, Git and Docker. Nice to have: CUDA.")
    r = (await _timed(live, "POST", "/api/os/career/postings/compare", json={"text": text, "use_model": True, "save": False})).json()
    low = text.lower()
    assert all(x.lower() in low for x in r["model_requirements"])  # anything not in the posting was dropped
    assert {"ros2", "cpp", "python", "fusion"} <= {row["competency"] for row in r["rows"]}


async def test_live_mentor_mode_reply_is_labelled(live):
    s = (await live.post("/api/os/mentor/sessions", json={"mode": "challenge", "task_kind": "tipping", "seed": 4})).json()
    r = (await _timed(live, "POST", f"/api/os/mentor/sessions/{s['id']}/message", json={"text": "Nereden başlamalıyım?"})).json()
    assert r["provenance"] == "model" and r["reply"] and r["session"]["hints_used"] == 1
