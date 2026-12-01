"""v2.0.1 import templates (SYNTHETIC) load cleanly through the API into a separate demo database;
generic CSV import validates everything first (all or nothing)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[3]
T = ROOT / "templates" / "import"


async def test_every_template_loads_into_a_demo_database(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import load_demo_data
    out = await load_demo_data.load(tmp_path / "engineering_os_demo.sqlite3")
    assert out == {"courses": 8, "transcript_rows": 5, "hardware": 6, "requirement": 4, "risk": 3, "bom": 4, "competencies": 3, "papers": 2}
    for f in T.glob("*.csv"):
        assert all(line.split(",")[0].startswith("ÖRNEK") for line in f.read_text().splitlines()[1:] if line.strip()), f.name


def test_demo_loader_refuses_the_real_database(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "load_demo_data.py"), str(tmp_path / "engineering_os.sqlite3")],
                       capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
    assert r.returncode != 0 and "demo" in (r.stderr + r.stdout)
    assert not (tmp_path / "engineering_os.sqlite3").exists()


async def test_generic_csv_import_is_all_or_nothing(api):
    prog = (await api.post("/api/os/university/e/program", json={"title": "P"})).json()
    bad = "title,code,ects,offered_in\nA,AA101,6,fall\nB,BB101,lots,spring\nC,CC101,5,winter\n"
    r = await api.post("/api/os/university/import-csv", json={"kind": "course", "csv": bad, "parent": {"program_id": prog["id"]}})
    assert r.status_code == 422 and len(r.json()["error"]["details"]) == 2  # ects 'lots' and season 'winter'
    assert (await api.get("/api/os/university/e/course")).json()["items"] == []
    unk = await api.post("/api/os/university/import-csv", json={"kind": "course", "csv": "title,code,colour\nA,AA101,red\n", "parent": {"program_id": prog["id"]}})
    assert unk.status_code == 422 and "colour" in unk.json()["error"]["message"]
    ok = await api.post("/api/os/university/import-csv", json={"kind": "course", "csv": (T / "universite_dersler.csv").read_text(), "parent": {"program_id": prog["id"]}})
    assert ok.json()["imported"] == 8
    items = (await api.get("/api/os/university/e/course")).json()["items"]
    mkt = next(c for c in items if c["code"] == "MKT201")
    assert mkt["prerequisites"] == ["MAT102", "FIZ101"] and mkt["provenance"] == "imported"
    orphan = await api.post("/api/os/projects/import-csv", json={"kind": "risk", "csv": (T / "risk_kaydi.csv").read_text()})
    assert orphan.status_code == 422  # a risk needs its project (parent)


async def test_csv_import_route_is_authenticated_rate_limited_and_size_bounded(api):
    from backend.security import _is_import_path
    from backend.studio import RateLimiter

    from ..conftest import EXT_ORIGIN
    body = {"kind": "course", "csv": "title,code\nÖRNEK A,AA101\n", "parent": {}}
    assert (await api.post("/api/os/university/import-csv", json=body, headers={"X-ULT-Token": "", "Origin": EXT_ORIGIN})).status_code == 401
    assert (await api.post("/api/os/university/import-csv", json=body, headers={"Origin": "https://evil.example"})).status_code == 403
    assert RateLimiter.category("/api/os/university/import-csv", "POST") == "import"
    assert RateLimiter.category("/api/os/projects/import-csv", "POST") == "import"
    assert _is_import_path("/api/os/university/import-csv")  # 8 MiB body limit instead of 64 KiB
