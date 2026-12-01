"""Isolated compute workers.

Deterministic heavy work (SymPy, SciPy, simulations) never runs in the API
process. A worker is a separate ``python -I`` process with:
  * rlimits: address space, file size, open files, no core dumps;
  * nice 10 and its own session (the whole process group is killed on timeout);
  * a minimal environment (no PYTHONPATH, single-threaded BLAS);
  * an allow-list of task names (``backend/core/sandbox_worker.py::ALLOWED``);
  * JSON in / JSON out over pipes; inputs are data (e.g. a validated AST), never code.
v2.0.1: both the compute worker and the one-shot user-code worker apply kernel-enforced
isolation without root (``isolation.py``: seccomp-bpf + Landlock — no sockets, no exec/fork,
filesystem read-only except the temp dir). User code is refused (fail closed) when that
isolation cannot be applied or the probe (``isolation_probe.py``) does not verify it. The
audit hook in ``sandbox_usercode.py`` remains as an extra layer. Unprivileged network
namespaces (bwrap) are blocked on this host by AppArmor; see docs/SANDBOX_ISOLATION.md.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import resource
import signal
import sys
import tempfile
import time
from pathlib import Path

log = logging.getLogger("ult.os.sandbox")
HERE = Path(__file__).resolve().parent
WORKER = HERE / "sandbox_worker.py"
PROBE = HERE / "isolation_probe.py"
USERCODE = HERE / "sandbox_usercode.py"
MAX_LINE = 16 * 2**20


class SandboxError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _limits(mem_mib: int, fsize_mib: int, nofile: int, cpu_s: int | None):
    def apply():  # runs in the child between fork and exec
        os.setsid()
        resource.setrlimit(resource.RLIMIT_AS, (mem_mib * 2**20, mem_mib * 2**20))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_mib * 2**20, fsize_mib * 2**20))
        resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, nofile))
        if cpu_s:
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        try:
            os.nice(10)
        except OSError:
            pass
    return apply


def _env(tmp: str) -> dict:
    keep = {k: os.environ[k] for k in ("PATH", "LANG", "LC_ALL") if k in os.environ}
    return {**keep, "HOME": tmp, "TMPDIR": tmp, "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
            "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "NUMEXPR_NUM_THREADS": "1",
            "MPLBACKEND": "Agg"}


async def _kill(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), 5)
    except asyncio.TimeoutError:  # pragma: no cover
        pass


class _Worker:
    def __init__(self, mem_mib: int):
        self.mem_mib = mem_mib
        self.proc: asyncio.subprocess.Process | None = None
        self.tmp: tempfile.TemporaryDirectory | None = None
        self.tasks_run = 0
        self.started_at = 0.0

    async def start(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="ult-sbx-")
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", str(WORKER), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, cwd=self.tmp.name, env=_env(self.tmp.name), limit=MAX_LINE,
            preexec_fn=_limits(self.mem_mib, 64, 256, None))
        self.started_at = time.time()
        self.tasks_run = 0

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def stop(self) -> None:
        if self.proc is not None:
            await _kill(self.proc)
        if self.tmp is not None:
            self.tmp.cleanup()
            self.tmp = None
        self.proc = None

    async def call(self, req: dict, timeout: float) -> dict:
        if not self.alive:
            await self.start()
        assert self.proc and self.proc.stdin and self.proc.stdout
        self.proc.stdin.write((json.dumps(req) + "\n").encode())
        await self.proc.stdin.drain()
        try:
            line = await asyncio.wait_for(self.proc.stdout.readline(), timeout)
        except asyncio.TimeoutError:
            await self.stop()
            raise SandboxError("timeout", f"computation exceeded {timeout:.0f} s and was stopped") from None
        except (ValueError, asyncio.LimitOverrunError):
            await self.stop()
            raise SandboxError("result_too_large", "result exceeded the size limit") from None
        self.tasks_run += 1
        if not line:
            await self.stop()
            raise SandboxError("worker_crashed", "the compute worker stopped (memory limit or crash)")
        return json.loads(line)


class Sandbox:
    def __init__(self, slots: int = 1, mem_mib: int = 2048, default_timeout: float = 20.0, max_timeout: float = 120.0,
                 recycle_after: int = 200):
        self.slots = max(1, slots)
        self.mem_mib = mem_mib
        self.default_timeout = default_timeout
        self.max_timeout = max_timeout
        self.recycle_after = recycle_after
        self._idle: asyncio.Queue[_Worker] | None = None
        self._workers: list[_Worker] = []
        self._ids = itertools.count(1)
        self.stats = {"runs": 0, "errors": 0, "timeouts": 0, "crashes": 0, "busy": 0, "total_ms": 0.0,
                      "usercode_runs": 0}

    def _ensure_pool(self) -> asyncio.Queue:
        if self._idle is None:
            self._idle = asyncio.Queue()
            for _ in range(self.slots):
                w = _Worker(self.mem_mib)
                self._workers.append(w)
                self._idle.put_nowait(w)
        return self._idle

    async def run(self, task: str, args: dict | None = None, timeout: float | None = None) -> dict:
        """Run an allow-listed task. Raises SandboxError on timeout/crash/task error."""
        timeout = min(float(timeout or self.default_timeout), self.max_timeout)
        idle = self._ensure_pool()
        w = await idle.get()
        self.stats["busy"] += 1
        t0 = time.perf_counter()
        try:
            if w.alive and w.tasks_run >= self.recycle_after:
                await w.stop()  # bound memory growth of long-lived workers
            resp = await w.call({"id": next(self._ids), "task": task, "args": args or {}}, timeout)
        except SandboxError as e:
            self.stats["timeouts" if e.code == "timeout" else "crashes"] += 1
            self.stats["errors"] += 1
            raise
        finally:
            self.stats["busy"] -= 1
            self.stats["runs"] += 1
            self.stats["total_ms"] += (time.perf_counter() - t0) * 1000
            idle.put_nowait(w)
        if not resp.get("ok"):
            self.stats["errors"] += 1
            err = resp.get("error") or {}
            raise SandboxError(err.get("code", "task_error"), err.get("message", "computation failed"))
        return resp["result"]

    async def run_user_code(self, payload: dict, timeout: float = 20.0, mem_mib: int = 1024) -> dict:
        """One-shot process for user-written code (never model-generated code
        without the user running it explicitly)."""
        timeout = min(timeout, self.max_timeout)
        self.stats["usercode_runs"] += 1
        with tempfile.TemporaryDirectory(prefix="ult-usr-") as tmp:
            proc = await asyncio.create_subprocess_exec(
                sys.executable, "-I", str(USERCODE), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, cwd=tmp, env=_env(tmp), limit=MAX_LINE,
                preexec_fn=_limits(mem_mib, 8, 64, int(timeout) + 2))
            try:
                out, _ = await asyncio.wait_for(proc.communicate(json.dumps(payload).encode()), timeout)
            except asyncio.TimeoutError:
                await _kill(proc)
                self.stats["timeouts"] += 1
                raise SandboxError("timeout", f"your code exceeded {timeout:.0f} s and was stopped") from None
            finally:
                await _kill(proc)
        if not out:
            raise SandboxError("worker_crashed", "your code stopped the worker (memory/CPU limit or crash)")
        try:
            resp = json.loads(out.splitlines()[-1])
        except (ValueError, IndexError):
            raise SandboxError("bad_output", "worker produced no result") from None
        if not resp.get("ok"):
            err = resp.get("error") or {}
            raise SandboxError(err.get("code", "user_error"), err.get("message", "your code failed"))
        res = resp["result"]
        if isinstance(res, dict):
            res["isolation"] = resp.get("isolation") or {"applied": False}
        return res

    async def isolation_status(self, refresh: bool = False) -> dict:
        """v2.0.1: run the isolation self-test once (kernel-level: seccomp + Landlock) and cache it."""
        if getattr(self, "_iso", None) and not refresh:
            return self._iso
        import shutil
        res: dict = {}
        with tempfile.TemporaryDirectory(prefix="ult-iso-") as tmp:
            try:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-I", str(PROBE), tmp, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                    cwd=tmp, env=_env(tmp), preexec_fn=_limits(1024, 8, 64, 30))
                out, _ = await asyncio.wait_for(proc.communicate(), 60)
                res = json.loads(out.decode().strip().splitlines()[-1])
            except Exception as e:  # noqa: BLE001
                res = {"applied": False, "verified": False, "error": f"{type(e).__name__}: {e}"[:200]}
        try:
            worker = await self.run("selftest.isolation", {"op": "isolation"}, timeout=60)
        except SandboxError as e:
            worker = {"applied": False, "error": str(e)}
        bwrap = shutil.which("bwrap")
        self._iso = {**res, "verified": bool(res.get("verified")), "worker": worker,
                     "alternatives": {"bwrap": f"{bwrap}: AppArmor kısıtı nedeniyle ağ ad alanı kurulamıyor (sudo ile profil gerekir)" if bwrap else "kurulu değil",
                                      "firejail": "kurulu" if shutil.which("firejail") else "kurulu değil (kurulum sudo gerektirir)",
                                      "user_namespaces": "AppArmor ile kısıtlı (kernel.apparmor_restrict_unprivileged_userns=1)"},
                     "limits": {"user_code": {"cpu_s": "zaman aşımı + 2", "memory_mib": 1024, "file_mib": 8, "open_files": 64, "nice": 10},
                                "compute_worker": {"memory_mib": self.mem_mib, "file_mib": 64, "open_files": 256, "nice": 10,
                                                   "timeout_s": self.default_timeout}}}
        return self._iso

    def status(self) -> dict:
        return {"slots": self.slots, "mem_limit_mib": self.mem_mib, "default_timeout_s": self.default_timeout,
                "workers_alive": sum(1 for w in self._workers if w.alive),
                "worker_pids": [w.proc.pid for w in self._workers if w.alive and w.proc],
                **{k: (round(v) if isinstance(v, float) else v) for k, v in self.stats.items()}}

    async def close(self) -> None:
        for w in self._workers:
            await w.stop()
