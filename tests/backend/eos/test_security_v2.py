"""V2.0 security checks across the Engineering OS API (see docs/SECURITY_AUDIT_V2.md)."""
from __future__ import annotations

import stat

import pytest

from backend.studio import RateLimiter

from ..conftest import EXT_ORIGIN, TOKEN

pytestmark = pytest.mark.anyio

GET_ROUTES = ["/api/os/modules", "/api/os/search?q=x", "/api/os/audit", "/api/os/errors", "/api/os/events", "/api/os/notifications",
              "/api/os/resources", "/api/os/db", "/api/os/backups", "/api/os/today/suggestions", "/api/os/assistant/contexts",
              "/api/os/mentor/catalog", "/api/os/career/competencies", "/api/os/research/net/config", "/api/os/hardware/overview",
              "/api/os/university/overview", "/api/os/graph/overview", "/api/os/mathlab/eng", "/api/os/university/export"]


async def test_every_os_route_requires_auth_and_rejects_foreign_origins(api):
    mods = (await api.get("/api/os/modules")).json()["modules"]
    routes = GET_ROUTES + [f"/api/os/{m['name']}/e/{k['kind']}" for m in mods for k in m["kinds"]] + [f"/api/os/{m['name']}/schema" for m in mods]
    statuses = []
    for path in routes:
        r = await api.get(path, headers={"X-ULT-Token": "", "Origin": EXT_ORIGIN})
        statuses.append(r.status_code)
        assert r.status_code in (401, 429), path  # after 30 failures the auth_fail limiter answers 429 (still denied)
        ok = await api.get(path)
        assert ok.status_code == 200, (path, ok.text[:200])
        assert TOKEN not in ok.text, f"token leaked in {path}"
        assert "access-control-allow-origin" not in {k.lower() for k in ok.headers}
    assert statuses[:30] == [401] * 30 and 429 in statuses  # brute force is throttled
    evil = await api.post("/api/os/university/e/program", json={"title": "x"}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    rebinding = await api.get("/api/os/modules", headers={"Host": "evil.example:17841"})
    assert rebinding.status_code == 400


async def test_injection_and_traversal_inputs_are_rejected(api):
    for bad in ("1 OR 1=1", "1;DROP TABLE uni_courses", "-1", "1e9999"):
        r = await api.get(f"/api/os/university/e/course?program_id={bad}")
        assert r.status_code == 422, bad
    assert (await api.get("/api/os/university/e/..%2F..%2Fetc")).status_code == 404
    assert (await api.get("/api/os/nope/e/thing")).status_code == 404
    assert (await api.get("/studio/modules/..%2Fapp.js")).status_code == 404
    assert (await api.get("/studio/modules/notthere.js")).status_code == 404
    r = await api.get("/api/os/search?q=" + "%22%20OR%20%2A%20NEAR(" * 5)
    assert r.status_code == 200
    big = await api.post("/api/os/university/e/program", json={"title": "x", "notes": "a" * 70_000})
    assert big.status_code == 413  # default body limit 64 KiB
    form = await api.post("/api/os/university/e/program", content=b"title=x", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert form.status_code == 415


async def test_secrets_and_answer_keys_never_returned(api):
    await api.post("/api/os/research/net/config", json={"enabled": False, "openalex_api_key": "OA-SECRET-123"})
    cfg = (await api.get("/api/os/research/net/config")).json()
    assert cfg["openalex_key_set"] is True and "OA-SECRET-123" not in str(cfg)
    exp = (await api.get("/api/os/research/export")).text
    assert "OA-SECRET-123" not in exp


def test_rate_limit_categories_cover_heavy_os_routes():
    cat = RateLimiter.category
    assert cat("/api/os/mathlab/compute", "POST") == "compute"
    assert cat("/api/os/mathlab/explain", "POST") == "model_heavy"
    assert cat("/api/os/robotics/sim/ekf", "POST") == "compute"
    assert cat("/api/os/assistant/sessions/1/ask", "POST") == "model_heavy"
    assert cat("/api/os/mentor/evaluate", "POST") == "model_heavy"
    assert cat("/api/os/research/net/fetch", "POST") == "network"
    assert cat("/api/os/university/import", "POST") == "import"
    assert cat("/api/os/backup/full", "POST") == "import"
    assert cat("/api/os/venture/questions", "POST") == "model_heavy"


async def test_os_db_backups_are_private_and_integrity_is_ok(api):
    r = (await api.post("/api/os/db/backup", json={})).json()
    db = api.app.state.os.db
    path = db.backup_dir / r["backup"]
    assert path.exists() and stat.S_IMODE(path.stat().st_mode) == 0o600
    info = (await api.get("/api/os/db")).json()
    assert info["integrity"]["ok"] and set(info["versions"]) >= {"core", "university", "assistant", "today"}
