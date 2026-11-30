"""GPU memory monitoring via nvidia-smi (read-only, cached for a few seconds)."""
from __future__ import annotations

import asyncio
import shutil
import time

_CACHE: dict = {"at": 0.0, "value": None}
TTL_S = 3.0


async def _run(*args: str, timeout: float = 3.0) -> str | None:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    return out.decode(errors="replace").strip() if proc.returncode == 0 else None


async def gpu_info() -> dict | None:
    now = time.monotonic()
    if now - _CACHE["at"] < TTL_S:
        return _CACHE["value"]
    value = None
    if shutil.which("nvidia-smi"):
        out = await _run(
            "nvidia-smi",
            "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
            "--format=csv,noheader,nounits",
        )
        if out:
            first = out.splitlines()[0]
            parts = [p.strip() for p in first.split(",")]
            try:
                value = {
                    "name": parts[0],
                    "memory_total_mib": int(parts[1]),
                    "memory_used_mib": int(parts[2]),
                    "memory_free_mib": int(parts[3]),
                    "utilization_pct": int(parts[4]),
                    "temperature_c": int(parts[5]),
                }
            except (IndexError, ValueError):
                value = None
    _CACHE.update(at=now, value=value)
    return value
