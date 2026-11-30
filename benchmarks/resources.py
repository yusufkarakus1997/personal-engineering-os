"""System resource sampling (CPU, RAM, GPU/VRAM, temperature, per-process RSS).

Stdlib only (reads /proc and nvidia-smi). Used by Phase 0 baseline, the
translation benchmark and the long-running stability test. Never modifies
anything.
"""
from __future__ import annotations

import os
import shutil
import statistics
import subprocess
import threading
import time
from pathlib import Path


def _cpu_times() -> tuple[int, int]:
    with open("/proc/stat") as fh:
        parts = [int(x) for x in fh.readline().split()[1:]]
    idle = parts[3] + parts[4]  # idle + iowait
    return idle, sum(parts)


def _meminfo() -> dict:
    out = {}
    with open("/proc/meminfo") as fh:
        for ln in fh:
            k, v = ln.split(":", 1)
            out[k] = int(v.split()[0]) // 1024  # MiB
    return out


def _proc_rss_mib(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/status") as fh:
            for ln in fh:
                if ln.startswith("VmRSS:"):
                    return int(ln.split()[1]) // 1024
    except OSError:
        return None
    return None


def _proc_cpu_ticks(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return int(f[11]) + int(f[12])  # utime + stime
    except (OSError, IndexError, ValueError):
        return None


def find_pids(pattern: str) -> list[int]:
    pids = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if pattern in cmd and "resources.py" not in cmd:
            pids.append(int(d.name))
    return pids


def gpu_snapshot() -> dict | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free,utilization.gpu,temperature.gpu,power.draw",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4).stdout.strip().splitlines()[0]
        used, free, util, temp, power = [x.strip() for x in out.split(",")]
        return {"vram_used": int(used), "vram_free": int(free), "util": int(util), "temp": int(temp),
                "power": float(power) if power not in ("[N/A]", "") else None}
    except Exception:  # noqa: BLE001
        return None


def pct(values, q):
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))], 1)


class ResourceSampler:
    """Background sampler. `processes` maps a label to a cmdline substring."""

    def __init__(self, interval: float = 1.0, processes: dict[str, str] | None = None):
        self.interval = interval
        self.processes = processes or {"backend": "backend.main", "ollama_runner": "llama-server"}
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)
        self._hz = os.sysconf("SC_CLK_TCK")

    def _run(self):
        prev_idle, prev_total = _cpu_times()
        prev_proc = {}
        prev_t = time.monotonic()
        while not self._stop.wait(self.interval):
            now = time.monotonic()
            idle, total = _cpu_times()
            cpu = 100.0 * (1 - (idle - prev_idle) / max(1, total - prev_total))
            prev_idle, prev_total = idle, total
            mem = _meminfo()
            s = {"t": time.time(), "cpu_pct": round(cpu, 1),
                 "ram_used_mib": mem["MemTotal"] - mem["MemAvailable"], "ram_avail_mib": mem["MemAvailable"]}
            g = gpu_snapshot()
            if g:
                s.update({f"gpu_{k}": v for k, v in g.items()})
            for label, pattern in self.processes.items():
                pids = find_pids(pattern)
                rss = sum(filter(None, (_proc_rss_mib(p) for p in pids))) if pids else None
                ticks = sum(filter(None, (_proc_cpu_ticks(p) for p in pids))) if pids else None
                s[f"{label}_rss_mib"] = rss
                if ticks is not None and label in prev_proc:
                    s[f"{label}_cpu_pct"] = round(100.0 * (ticks - prev_proc[label]) / self._hz / max(1e-6, now - prev_t), 1)
                if ticks is not None:
                    prev_proc[label] = ticks
            prev_t = now
            self.samples.append(s)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(5)

    def summary(self) -> dict:
        if not self.samples:
            return {}
        out = {"samples": len(self.samples), "duration_s": round(self.samples[-1]["t"] - self.samples[0]["t"], 1)}
        keys = sorted({k for s in self.samples for k in s if k != "t"})
        for k in keys:
            vals = [s[k] for s in self.samples if isinstance(s.get(k), (int, float))]
            if vals:
                out[k] = {"mean": round(statistics.fmean(vals), 1), "p95": pct(vals, 0.95),
                          "max": round(max(vals), 1), "min": round(min(vals), 1)}
        return out


if __name__ == "__main__":
    import json
    import sys
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    with ResourceSampler(1.0) as rs:
        time.sleep(secs)
    print(json.dumps(rs.summary(), indent=2))
