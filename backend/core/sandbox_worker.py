"""Compute worker process (started by sandbox.py with ``python -I``).

Reads one JSON request per line from stdin, answers one JSON line on the
original stdout. Only task names from ALLOWED can run; arguments are plain
JSON data. Anything printed by libraries goes to stderr (discarded)."""
import importlib
import json
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# task prefix -> module exposing TASKS = {name: fn(args) -> json-able}
ALLOWED = {
    "selftest": None,
    "math": "backend.modules.mathlab.engine",
    "control": "backend.modules.mathlab.control",
    "sim": "backend.modules.robotics.sim",
}


def _selftest(args):
    op = args.get("op")
    if op == "echo":
        return {"echo": args.get("value")}
    if op == "sleep":
        import time
        time.sleep(float(args.get("s", 1)))
        return {"slept": args.get("s")}
    if op == "alloc":
        blob = bytearray(int(args.get("mib", 1)) * 2**20)
        return {"allocated": len(blob)}
    if op == "fail":
        raise ValueError("requested failure")
    if op == "pid":
        return {"pid": os.getpid()}
    if op == "isolation":
        return dict(ISOLATION)
    if op == "socket":
        import socket
        socket.socket()
        return {"socket": "created"}
    raise ValueError("unknown selftest op")


ISOLATION = {"applied": False}


def _isolate():
    """v2.0.1: load the numeric stack first (it reads its own files), then lock the process down."""
    try:
        import numpy  # noqa: F401
        import scipy.integrate, scipy.linalg, scipy.optimize, scipy.signal, scipy.stats  # noqa: E401,F401
        import sympy  # noqa: F401
        for name in [v for v in ALLOWED.values() if v]:
            try:
                importlib.import_module(name)
            except Exception:  # noqa: BLE001  (a module may not exist in this build)
                pass
        from backend.core import isolation
        info = isolation.apply(os.getcwd(), [os.path.join(ROOT, "backend")])
        ISOLATION.update(applied=True, landlock_abi=info["landlock_abi"], seccomp=True)
    except Exception as e:  # noqa: BLE001
        ISOLATION.update(applied=False, error=f"{type(e).__name__}: {e}"[:200])


def main():
    proto = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
    os.dup2(2, 1)  # stray prints from libraries never corrupt the protocol
    sys.stdout = sys.stderr
    if os.environ.get("ULT_SANDBOX_ISOLATE", "1") == "1":
        _isolate()
    cache = {}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        rid = None
        try:
            req = json.loads(line)
            rid = req.get("id")
            task = str(req.get("task", ""))
            prefix, _, name = task.partition(".")
            if prefix not in ALLOWED or not name.isidentifier() or name.startswith("_"):
                raise PermissionError(f"task {task!r} is not allowed")
            if prefix == "selftest":
                result = _selftest(req.get("args") or {})
            else:
                mod = cache.get(prefix) or importlib.import_module(ALLOWED[prefix])
                cache[prefix] = mod
                fn = getattr(mod, "TASKS", {}).get(name)
                if fn is None:
                    raise PermissionError(f"task {task!r} is not allowed")
                result = fn(req.get("args") or {})
            out = {"id": rid, "ok": True, "result": result}
        except MemoryError:
            out = {"id": rid, "ok": False, "error": {"code": "memory_limit", "message": "memory limit reached"}}
        except PermissionError as e:
            out = {"id": rid, "ok": False, "error": {"code": "forbidden", "message": str(e)}}
        except (ValueError, TypeError, KeyError, ArithmeticError, NotImplementedError) as e:
            out = {"id": rid, "ok": False, "error": {"code": getattr(e, "code", "invalid_input"), "message": str(e)[:500]}}
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            out = {"id": rid, "ok": False, "error": {"code": "task_error", "message": f"{type(e).__name__}: {str(e)[:300]}"}}
        try:
            proto.write(json.dumps(out, default=str, allow_nan=False) + "\n")
        except ValueError:
            proto.write(json.dumps({"id": rid, "ok": False, "error": {"code": "non_finite",
                                                                       "message": "result contained NaN/inf"}}) + "\n")


if __name__ == "__main__":
    main()
