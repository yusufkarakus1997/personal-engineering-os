"""v1.0: Studio dashboard sessions and the security audit (Phase 9)."""
import time

import pytest

from backend import studio as studio_mod

from .conftest import BASE, TOKEN

pytestmark = pytest.mark.anyio
STUDIO = {"X-ULT-Token": "", "Origin": BASE, "X-ULT-Studio": "1"}  # the dashboard: no token, own origin


async def _login(api):
    code = (await api.post("/api/studio/code", json={})).json()["code"]
    r = await api.get(f"/studio/login?code={code}", headers={"X-ULT-Token": "", "Origin": BASE})
    assert r.status_code == 303 and r.headers["location"] == "/studio"
    ck = r.headers["set-cookie"].lower()
    assert "httponly" in ck and "samesite=strict" in ck and "path=/" in ck
    return code


async def test_studio_pages_are_static_and_locked_down(api):
    r = await api.get("/studio", headers={"X-ULT-Token": ""})
    assert r.status_code == 200 and "Local Learning Studio" in r.text
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert r.headers["x-frame-options"] == "DENY" and r.headers["referrer-policy"] == "no-referrer"
    assert (await api.get("/studio/app.js")).headers["content-type"].startswith("text/javascript")
    for bad in ["/studio/index.html.bak", "/studio/..%2Fbackend%2Fmain.py", "/studio/%2e%2e/data/api_token", "/studio/main.py"]:
        assert (await api.get(bad)).status_code == 404, bad
    assert TOKEN not in r.text


async def test_login_code_is_one_time_and_short_lived(api, monkeypatch):
    code = await _login(api)
    again = await api.get(f"/studio/login?code={code}", headers={"X-ULT-Token": ""})
    assert again.status_code == 403  # used
    code2 = (await api.post("/api/studio/code", json={})).json()["code"]
    real = time.time
    monkeypatch.setattr(studio_mod.time, "time", lambda: real() + 61)
    assert (await api.get(f"/studio/login?code={code2}", headers={"X-ULT-Token": ""})).status_code == 403  # expired
    assert (await api.get("/studio/login?code=guess", headers={"X-ULT-Token": ""})).status_code == 403


async def test_cookie_session_needs_header_and_own_origin(api):
    assert (await api.get("/api/status", headers=STUDIO)).status_code == 401  # no session yet
    await _login(api)
    assert (await api.get("/api/status", headers=STUDIO)).status_code == 200
    assert (await api.get("/api/status", headers={**STUDIO, "X-ULT-Studio": ""})).status_code == 401  # CSRF: header required
    assert (await api.get("/api/status", headers={**STUDIO, "Origin": "https://evil.example"})).status_code == 403
    assert (await api.get("/api/status", headers={**STUDIO, "Sec-Fetch-Site": "cross-site"})).status_code == 401
    assert (await api.post("/api/studio/code", json={}, headers=STUDIO)).status_code == 403  # only the extension mints codes
    sec = (await api.get("/api/security", headers=STUDIO)).json()
    assert sec["auth"] == "studio" and len(sec["token_fingerprint"]) == 10 and TOKEN not in str(sec)
    assert sec["db_integrity"] == {"library": "ok", "schema_version": 6}
    assert (await api.post("/api/studio/logout", json={}, headers=STUDIO)).json()["logged_out"]
    assert (await api.get("/api/status", headers=STUDIO)).status_code == 401


async def test_rate_limits_stop_guessing_but_not_the_real_client(api):
    api.app.state.limiter.limits.update(auth_fail=3, model_heavy=2)
    for _ in range(3):
        assert (await api.get("/api/status", headers={"X-ULT-Token": "wrong"})).status_code == 401
    assert (await api.get("/api/status", headers={"X-ULT-Token": "wrong"})).status_code == 429
    assert (await api.get("/api/status")).status_code == 200  # the extension (valid token) is unaffected
    for _ in range(2):
        await api.post("/api/knowledge/ask", json={"question": "nothing in the library"})
    r = await api.post("/api/knowledge/ask", json={"question": "nothing in the library"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    snap = (await api.get("/api/security")).json()["rate_limits"]
    assert snap["blocked"]["auth_fail"] >= 1 and snap["blocked"]["model_heavy"] >= 1


async def test_injection_and_input_validation(api):
    assert (await api.get("/api/library/lessons/1%20OR%201=1")).status_code == 422  # typed path params
    assert (await api.get("/api/knowledge/search", params={"q": "x'); DROP TABLE lessons; --"})).status_code == 200
    assert (await api.get("/api/library/lessons")).status_code == 200  # still there
    assert (await api.get("/api/status", headers={"Host": "evil.example:17841"})).status_code == 400  # DNS rebinding
    assert (await api.post("/api/translate", content=b"{}", headers={"Content-Type": "text/plain"})).status_code == 415
    assert (await api.get("/api/study/plan", params={"tz_offset_min": 100000})).status_code == 422


async def test_dashboard_data_endpoints(api):
    sysinfo = (await api.get("/api/system")).json()
    assert sysinfo["cpu_count"] >= 1 and sysinfo["memory_mib"]["MemTotal"] > 0 and sysinfo["backend_rss_mib"] > 0
    assert "num_ctx" in (await api.get("/api/settings/public")).json()
    assert "token" not in str((await api.get("/api/settings/public")).json()).lower()
    assert (await api.get("/api/library/notes-jobs")).json() == {"jobs": []}


def test_binding_and_ollama_must_stay_local(tmp_path):
    from backend.config import Settings
    base = dict(db_path=tmp_path / "c", token_path=tmp_path / "t", library_path=tmp_path / "l")
    for host in ["0.0.0.0", "192.168.1.10", "example.com"]:
        with pytest.raises(ValueError):
            Settings(host=host, **base)
    with pytest.raises(ValueError):
        Settings(ollama_url="http://10.0.0.5:11434", **base)
    assert Settings(ollama_url="http://10.0.0.5:11434", allow_remote_ollama=True, **base).ollama_url.startswith("http://10.")
    assert Settings(host="127.0.0.1", **base).host == "127.0.0.1"
