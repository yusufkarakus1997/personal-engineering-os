"""One-shot runner for code the USER wrote (robotics lab exercises).

Started by sandbox.py with ``python -I``, rlimits (CPU, memory, 8 MiB files,
64 fds), its own session and an empty temp directory. Before the user's code
runs, an audit hook blocks: sockets, subprocesses, exec/spawn/fork, signals to
other processes, ctypes, and file access outside the interpreter's own files
and the temp directory. Audit hooks are defense in depth, NOT a security
boundary (see docs/SECURITY_AUDIT_V2.md); the user is shown that their code
runs on this machine with these limits.

stdin:  {"harness": "<name>", "code": "<python source>", "params": {...}}
stdout: {"ok": true, "result": {...}} | {"ok": false, "error": {...}}
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

MAX_CODE = 20_000
BLOCKED_EVENTS = {
    "socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname",
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.kill",
    "os.killpg", "pty.spawn", "ctypes.dlopen", "ctypes.dlsym", "ctypes.call_function", "ctypes.cdata",
    "ctypes.create_string_buffer", "os.putenv", "os.unsetenv", "os.chdir", "os.symlink", "os.link", "os.chmod",
    "os.chown", "os.remove", "os.rename", "os.rmdir", "shutil.rmtree", "webbrowser.open", "urllib.Request",
    "sys.setprofile", "sys.settrace", "sys.addaudithook",
}


def _reply(obj):
    sys.__stdout__.write(json.dumps(obj, default=str, allow_nan=False) + "\n")
    sys.__stdout__.flush()


def main():
    req = json.loads(sys.stdin.read() or "{}")
    code = str(req.get("code") or "")
    if len(code) > MAX_CODE:
        return _reply({"ok": False, "error": {"code": "too_long", "message": f"code longer than {MAX_CODE} chars"}})
    from backend.modules.robotics import harness  # our code, imported before the hook
    run = harness.HARNESSES.get(str(req.get("harness")))
    if run is None:
        return _reply({"ok": False, "error": {"code": "forbidden", "message": "unknown exercise harness"}})
    import numpy  # noqa: F401  (pre-import what exercises may use)
    import math, heapq, collections, itertools, functools, bisect, random  # noqa: E401,F401

    tmp = os.path.realpath(os.getcwd())
    allowed_read = tuple({os.path.realpath(p) for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, tmp,
                                                         os.path.join(ROOT, "backend"))})

    def hook(event, args):
        if event in BLOCKED_EVENTS:
            raise PermissionError(f"blocked in the lab sandbox: {event}")
        if event == "open":
            path, mode = args[0], args[1] if len(args) > 1 else "r"
            if isinstance(path, int):
                return
            real = os.path.realpath(str(path))
            writing = isinstance(mode, str) and any(c in mode for c in "wax+")
            if writing and not real.startswith(tmp + os.sep):
                raise PermissionError("writing outside the sandbox temp directory is blocked")
            if not real.startswith(allowed_read):
                raise PermissionError("reading files outside the lab is blocked")
        elif event == "import" and args and str(args[0]).split(".")[0] in {
                "socket", "subprocess", "ctypes", "multiprocessing", "_posixsubprocess", "pty", "urllib", "http",
                "ftplib", "smtplib", "ssl", "asyncio", "threading", "_thread", "signal", "shutil", "importlib"}:
            raise PermissionError(f"import of {args[0]} is blocked in the lab sandbox")

    user_ns = {"__name__": "user_solution", "__builtins__": __builtins__}
    compiled = compile(code, "<your code>", "exec")  # syntax errors reported before the hook is armed
    # v2.0.1: kernel-enforced isolation (seccomp: no network/exec/fork; Landlock: read-only system files,
    # writes only in the temp dir). If it cannot be applied the code is NOT run (fail closed).
    iso_info = {"applied": False}
    try:
        from backend.core import isolation
        info = isolation.apply(tmp, [os.path.join(ROOT, "backend")])
        iso_info = {"applied": True, "seccomp": True, "landlock_abi": info["landlock_abi"]}
    except Exception as e:  # noqa: BLE001
        if os.environ.get("ULT_ALLOW_UNISOLATED_USER_CODE") != "1":
            return _reply({"ok": False, "error": {"code": "isolation_unavailable",
                                                  "message": f"çekirdek yalıtımı uygulanamadı, kod çalıştırılmadı: {e}"}})
    sys.addaudithook(hook)
    try:
        exec(compiled, user_ns)  # noqa: S102 - user's own code, isolated process with limits
        result = run(user_ns, req.get("params") or {})
        _reply({"ok": True, "result": result, "isolation": iso_info})
    except PermissionError as e:
        _reply({"ok": False, "error": {"code": "blocked", "message": str(e)[:300]}})
    except MemoryError:
        _reply({"ok": False, "error": {"code": "memory_limit", "message": "memory limit reached"}})
    except Exception as e:  # noqa: BLE001
        _reply({"ok": False, "error": {"code": "user_error", "message": f"{type(e).__name__}: {str(e)[:300]}"}})


if __name__ == "__main__":
    try:
        main()
    except SyntaxError as e:
        _reply({"ok": False, "error": {"code": "syntax_error", "message": f"line {e.lineno}: {e.msg}"}})
