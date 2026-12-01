"""Compute sandbox: allow-list, timeouts, memory limits, recovery, user-code restrictions."""
from __future__ import annotations

import os
import time

import pytest

from backend.core.sandbox import Sandbox, SandboxError

pytestmark = pytest.mark.anyio


async def test_echo_and_forbidden_tasks():
    sb = Sandbox(slots=1, mem_mib=512, default_timeout=10)
    try:
        assert await sb.run("selftest.echo", {"op": "echo", "value": [1, "ç"]}) == {"echo": [1, "ç"]}
        with pytest.raises(SandboxError) as e:
            await sb.run("os.system", {"cmd": "id"})
        assert e.value.code == "forbidden"
        with pytest.raises(SandboxError) as e:
            await sb.run("math.__import__", {})
        assert e.value.code == "forbidden"
        with pytest.raises(SandboxError) as e:
            await sb.run("selftest.fail", {"op": "fail"})
        assert e.value.code == "invalid_input"
    finally:
        await sb.close()


async def test_timeout_kills_worker_and_pool_recovers():
    sb = Sandbox(slots=1, mem_mib=512, default_timeout=10)
    try:
        pid1 = (await sb.run("selftest.pid", {"op": "pid"}))["pid"]
        t0 = time.monotonic()
        with pytest.raises(SandboxError) as e:
            await sb.run("selftest.sleep", {"op": "sleep", "s": 30}, timeout=1.0)
        assert e.value.code == "timeout" and time.monotonic() - t0 < 8
        with pytest.raises(ProcessLookupError):
            os.kill(pid1, 0)  # the old worker is gone
        pid2 = (await sb.run("selftest.pid", {"op": "pid"}))["pid"]
        assert pid2 != pid1
        assert sb.status()["timeouts"] == 1
    finally:
        await sb.close()


async def test_memory_limit_is_enforced():
    sb = Sandbox(slots=1, mem_mib=400, default_timeout=10)
    try:
        assert (await sb.run("selftest.alloc", {"op": "alloc", "mib": 16}))["allocated"] == 16 * 2**20
        with pytest.raises(SandboxError) as e:
            await sb.run("selftest.alloc", {"op": "alloc", "mib": 2048})
        assert e.value.code in ("memory_limit", "worker_crashed")
        assert (await sb.run("selftest.echo", {"op": "echo", "value": 1}))["echo"] == 1  # still usable
    finally:
        await sb.close()
