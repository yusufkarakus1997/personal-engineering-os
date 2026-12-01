"""Isolated ROS 2 workspace runner (V1.3).

* Only the project's own workspace (settings.sim_workspace, default ./sim_ws) is built or run.
  No other workspace (robots, AETHER, Farmerbot) is ever touched.
* Every process starts from a minimal environment (the backend's ROS-polluted PYTHONPATH and
  the .venv are NOT inherited), sources /opt/ros/jazzy/setup.bash itself, and gets:
    ROS_DOMAIN_ID = a domain with no bound DDS ports on this machine,
    ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST and ROS_LOCALHOST_ONLY=1 (no discovery on the LAN),
    GZ_IP=127.0.0.1 and its own GZ_PARTITION for Gazebo.
* User-initiated only, one job at a time, own process group, nice 10, hard time limit;
  on timeout the whole group gets SIGINT, then SIGKILL.
* Simulation only: nothing here talks to hardware, motor drivers or real robot networks.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import time
from pathlib import Path

DDS_BASE, DOMAIN_GAIN, MAX_DOMAIN = 7400, 250, 101
PREFERRED = list(range(42, MAX_DOMAIN + 1)) + list(range(1, 42))
SYS_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def bound_udp_ports(proc_root: str = "/proc/net") -> set[int]:
    """Local UDP ports in use (read from /proc/net/udp{,6}; no subprocess)."""
    ports = set()
    for name in ("udp", "udp6"):
        try:
            lines = Path(proc_root, name).read_text().splitlines()[1:]
        except OSError:
            continue
        for ln in lines:
            parts = ln.split()
            if len(parts) > 1 and ":" in parts[1]:
                try:
                    ports.add(int(parts[1].rsplit(":", 1)[1], 16))
                except ValueError:
                    pass
    return ports


def domains_in_use(ports: set[int]) -> set[int]:
    return {(p - DDS_BASE) // DOMAIN_GAIN for p in ports if DDS_BASE <= p < DDS_BASE + DOMAIN_GAIN * (MAX_DOMAIN + 1)}


def pick_domain(in_use: set[int], preferred: list[int] | None = None) -> int:
    for d in preferred or PREFERRED:
        if d not in in_use and 0 < d <= MAX_DOMAIN:
            return d
    raise RuntimeError("no free ROS_DOMAIN_ID")


def ros_env(domain: int, home: Path, extra: dict | None = None) -> dict:
    env = {"PATH": SYS_PATH, "HOME": str(home), "LANG": os.environ.get("LANG", "C.UTF-8"), "USER": os.environ.get("USER", "user"),
           "ROS_DOMAIN_ID": str(domain), "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "ROS_LOCALHOST_ONLY": "1",
           "ROS_STATIC_PEERS": "", "GZ_IP": "127.0.0.1", "GZ_PARTITION": f"ult_sim_lab_{os.getpid()}",
           "RCUTILS_COLORIZED_OUTPUT": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(extra or {})
    return env


def _preexec():
    os.setsid()
    try:
        os.nice(10)
    except OSError:
        pass


class RosLab:
    def __init__(self, ros_setup: Path, workspace: Path):
        self.setup = Path(ros_setup)
        self.ws = Path(workspace)
        self.lock = asyncio.Lock()
        self.proc: asyncio.subprocess.Process | None = None
        self.job: dict | None = None
        self.last: dict | None = None

    @property
    def available(self) -> bool:
        return self.setup.is_file()

    @property
    def built(self) -> bool:
        return (self.ws / "install" / "ult_sim_lab" / "share" / "ult_sim_lab" / "package.xml").exists()

    def status(self) -> dict:
        in_use = domains_in_use(bound_udp_ports())
        try:
            domain = pick_domain(in_use)
        except RuntimeError:
            domain = None
        return {"available": self.available, "ros_setup": str(self.setup), "workspace": str(self.ws), "built": self.built,
                "domain_id": domain, "domains_in_use": sorted(in_use),
                "isolation": {"ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST", "ROS_LOCALHOST_ONLY": "1", "GZ_IP": "127.0.0.1"},
                "running": dict(self.job) if self.job else None, "last": self.last,
                "note": "Yalnızca simülasyon. Gerçek robota, motor sürücüsüne veya ağdaki ROS düğümlerine bağlanılmaz."}

    async def _run(self, kind: str, script: str, args: list[str], timeout: float, out_dir: Path, domain: int) -> dict:
        out_dir.mkdir(parents=True, exist_ok=True)
        log = out_dir / f"{kind}.log"
        env = ros_env(domain, out_dir, {"ROS_LOG_DIR": str(out_dir / "ros_log")})
        t0 = time.monotonic()
        with open(log, "wb") as lf:
            self.proc = await asyncio.create_subprocess_exec(
                "/bin/bash", "-c", script, "ult-ros", *args, stdin=asyncio.subprocess.DEVNULL, stdout=lf,
                stderr=asyncio.subprocess.STDOUT, cwd=str(self.ws), env=env, preexec_fn=_preexec)
            self.job = {"kind": kind, "pid": self.proc.pid, "domain_id": domain, "started": time.time(), "deadline_s": timeout}
            timed_out = False
            try:
                rc = await asyncio.wait_for(self.proc.wait(), timeout)
            except asyncio.TimeoutError:
                timed_out = True
                rc = await self._terminate()
            finally:
                self.job = None
                self.proc = None
        tail = log.read_text(errors="replace").splitlines()[-40:] if log.exists() else []
        return {"kind": kind, "ok": rc == 0 and not timed_out, "returncode": rc, "timed_out": timed_out,
                "seconds": round(time.monotonic() - t0, 2), "domain_id": domain, "log_tail": tail, "out_dir": out_dir.name}

    async def _terminate(self) -> int | None:
        p = self.proc
        if p is None or p.returncode is not None:
            return p.returncode if p else None
        for sig, wait in ((signal.SIGINT, 8), (signal.SIGTERM, 4), (signal.SIGKILL, 4)):
            try:
                os.killpg(p.pid, sig)
            except ProcessLookupError:
                break
            try:
                return await asyncio.wait_for(p.wait(), wait)
            except asyncio.TimeoutError:
                continue
        return p.returncode

    async def stop(self) -> bool:
        if self.proc is None:
            return False
        await self._terminate()
        return True

    def _domain(self) -> int:
        return pick_domain(domains_in_use(bound_udp_ports()))

    async def build(self, timeout: float = 300) -> dict:
        if not self.available:
            raise RuntimeError(f"ROS 2 not found at {self.setup}")
        if self.lock.locked():
            raise BlockingIOError("another ROS job is running")
        async with self.lock:
            script = 'source "$1" && exec colcon build --packages-select ult_sim_lab --event-handlers console_direct-'
            res = await self._run("build", script, [str(self.setup)], timeout, self.ws / "runs" / f"build_{int(time.time())}",
                                  self._domain())
            res["built"] = self.built
            self.last = {k: v for k, v in res.items() if k != "log_tail"}
            return res

    async def run(self, duration_s: float = 20, path_kind: str = "s_curve", speed: float = 0.8, lookahead: float = 1.0,
                  odom_noise: float = 0.01) -> dict:
        if not self.built:
            raise RuntimeError("workspace not built yet (POST /api/os/robotics/ros/build)")
        if self.lock.locked():
            raise BlockingIOError("another ROS job is running")
        async with self.lock:
            out = self.ws / "runs" / f"run_{int(time.time())}"
            script = ('source "$1" && source "$2/install/setup.bash" && exec ros2 launch ult_sim_lab sim_lab.launch.py '
                      'path_kind:="$3" duration:="$4" out_dir:="$5" speed:="$6" lookahead:="$7" odom_noise:="$8"')
            res = await self._run("run", script, [str(self.setup), str(self.ws), path_kind, f"{duration_s:.1f}", str(out),
                                                  f"{speed:.3f}", f"{lookahead:.3f}", f"{odom_noise:.4f}"],
                                  duration_s + 25, out, self._domain())
            mf = out / "metrics.json"
            res["metrics"] = json.loads(mf.read_text()) if mf.exists() else None
            res["ok"] = res["ok"] or (res["metrics"] is not None and not res["timed_out"])
            self.last = {k: v for k, v in res.items() if k not in ("log_tail",)}
            return res

    async def gazebo_smoke(self, world: str = "flat", iterations: int = 2000, timeout: float = 60) -> dict:
        """Headless Gazebo server for N iterations (no GUI, no rendering sensors)."""
        if self.lock.locked():
            raise BlockingIOError("another ROS job is running")
        sdf = self.ws / "src" / "ult_sim_lab" / "worlds" / f"{world}.sdf"
        if not sdf.is_file():
            raise FileNotFoundError(f"unknown world {world}")
        async with self.lock:
            script = 'source "$1" && exec gz sim -s -r --iterations "$2" "$3"'
            res = await self._run("gazebo", script, [str(self.setup), str(int(iterations)), str(sdf)], timeout,
                                  self.ws / "runs" / f"gz_{int(time.time())}", self._domain())
            self.last = {k: v for k, v in res.items() if k != "log_tail"}
            return res
