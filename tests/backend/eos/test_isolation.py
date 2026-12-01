"""v2.0.1 kernel-level sandbox isolation (seccomp + Landlock, no root). These checks do NOT rely on the
Python audit hook: the probe runs without it, so every block below is enforced by the kernel."""
from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

from backend.core import isolation
from backend.core.sandbox import PROBE, Sandbox, SandboxError

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parents[3]
needs_kernel = pytest.mark.skipif(platform.machine() != "x86_64" or isolation.landlock_abi() < 1, reason="needs x86_64 + Landlock")


@needs_kernel
def test_probe_blocks_network_files_exec_and_fork_but_keeps_numpy(tmp_path):
    out = subprocess.run([sys.executable, "-I", str(PROBE), str(tmp_path)], capture_output=True, text=True, timeout=120)
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r["applied"] and r["verified"], r
    for k in ("inet_socket", "unix_socket", "read_home", "read_etc", "write_home", "write_project", "exec", "fork", "subprocess"):
        assert r[k].startswith("blocked"), (k, r[k])
    for k in ("write_tmp", "import_stdlib", "thread", "numpy"):
        assert r[k] == "allowed", (k, r[k])
    assert not (ROOT / "ult_isolation_probe").exists() and not (Path.home() / ".ult_isolation_probe").exists()


@needs_kernel
async def test_compute_worker_is_isolated_and_still_computes():
    sb = Sandbox(slots=1, mem_mib=2048, default_timeout=60)
    try:
        iso = await sb.run("selftest.isolation", {"op": "isolation"})
        assert iso["applied"] and iso["seccomp"] and iso["landlock_abi"] >= 1
        with pytest.raises(SandboxError) as e:
            await sb.run("selftest.socket", {"op": "socket"})
        assert "Operation not permitted" in str(e.value)  # EPERM from seccomp
        from backend.modules.mathlab.parser import parse
        r = await sb.run("math.ode", {"equation": parse("y' = 2y", {"y"}), "ics": [{"k": 0, "at": parse("0"), "value": parse("3")}]})
        assert r["verification"]["overall"] == "verified"
        status = await sb.isolation_status()
        assert status["verified"] and status["worker"]["applied"]
        assert "AppArmor" in status["alternatives"]["user_namespaces"]
    finally:
        await sb.close()


@needs_kernel
async def test_user_code_runs_under_kernel_isolation_with_limits():
    from backend.modules.robotics.exercises import REFERENCE
    sb = Sandbox(slots=1, mem_mib=512, default_timeout=20)
    try:
        ok = await sb.run_user_code({"harness": "odometry", "code": REFERENCE["odometry"], "params": {}}, timeout=20)
        assert ok["isolation"] == {"applied": True, "seccomp": True, "landlock_abi": isolation.landlock_abi()}
        # network: blocked (audit hook first; the kernel layer is proven by the probe test above)
        code = "import _socket\ndef odometry_step(*a, **k):\n    _socket.socket()\n"
        with pytest.raises(SandboxError) as e:
            await sb.run_user_code({"harness": "odometry", "code": code, "params": {}}, timeout=20)
        assert "socket" in str(e.value) or "Operation not permitted" in str(e.value)
        big = "def odometry_step(*a, **k):\n    x = bytearray(2 * 1024 ** 3)\n"
        with pytest.raises(SandboxError) as e2:
            await sb.run_user_code({"harness": "odometry", "code": big, "params": {}}, timeout=20)
        assert e2.value.code in ("memory_limit", "user_error", "worker_crashed")  # RLIMIT_AS 1 GiB
        loop = "def odometry_step(*a, **k):\n    while True:\n        pass\n"
        with pytest.raises(SandboxError) as e3:
            await sb.run_user_code({"harness": "odometry", "code": loop, "params": {}}, timeout=3)
        assert e3.value.code in ("timeout", "worker_crashed")  # wall-clock timeout + RLIMIT_CPU
    finally:
        await sb.close()


async def test_code_submission_policy(api, monkeypatch):
    lab = api.app.state.os.sandbox

    async def fake_status(refresh=False):
        return {"verified": False}
    monkeypatch.setattr(lab, "isolation_status", fake_status)
    key = (await api.get("/api/os/robotics/exercises")).json()["builtin"][0]["key"]
    r = await api.post(f"/api/os/robotics/exercises/{key}/submit", json={"code": "x = 1"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "isolation_unavailable"

    async def ok_status(refresh=False):
        return {"verified": True}
    monkeypatch.setattr(lab, "isolation_status", ok_status)
    r2 = await api.post(f"/api/os/robotics/exercises/{key}/submit", json={"code": "x = 1", "ai_assisted": True})
    assert r2.status_code == 422 and r2.json()["error"]["code"] == "confirmation_required"
