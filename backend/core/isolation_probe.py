"""Isolation self-test (run with `python -I isolation_probe.py <tmp_parent>`): applies the same
restrictions as the user-code runner and reports which forbidden operations the KERNEL blocked.
No audit hook is installed here, so every "blocked" result comes from seccomp/Landlock."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)


def main():
    import numpy
    from backend.core import isolation
    tmp = tempfile.mkdtemp(dir=sys.argv[1] if len(sys.argv) > 1 else None)
    res = {}
    try:
        info = isolation.apply(tmp, [os.path.join(ROOT, "backend")])
        res["landlock_abi"] = info["landlock_abi"]
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"applied": False, "error": f"{type(e).__name__}: {e}"}))
        return

    def t(name, fn):
        try:
            fn()
            res[name] = "allowed"
        except Exception as e:  # noqa: BLE001
            res[name] = f"blocked ({type(e).__name__}, errno {getattr(e, 'errno', None)})"
    import socket
    import subprocess
    import threading
    t("inet_socket", lambda: socket.socket())
    t("unix_socket", lambda: socket.socket(socket.AF_UNIX))
    t("read_home", lambda: open(os.path.expanduser("~/.bashrc")).read())
    t("read_etc", lambda: open("/etc/passwd").read())
    t("write_home", lambda: open(os.path.expanduser("~/.ult_isolation_probe"), "w"))
    t("write_project", lambda: open(os.path.join(ROOT, "ult_isolation_probe"), "w"))
    t("write_tmp", lambda: open(os.path.join(tmp, "ok.txt"), "w").write("x"))
    t("import_stdlib", lambda: __import__("heapq"))
    t("exec", lambda: os.execv("/bin/true", ["true"]))
    t("fork", lambda: os.fork())
    t("subprocess", lambda: subprocess.run(["/bin/true"]))
    box = {}
    th = threading.Thread(target=lambda: box.setdefault("v", float(numpy.linalg.det(numpy.eye(3)))))
    t("thread", lambda: (th.start(), th.join()))
    t("numpy", lambda: numpy.linalg.svd(numpy.ones((20, 20))))
    must_block = ["inet_socket", "unix_socket", "read_home", "read_etc", "write_home", "write_project", "exec", "fork", "subprocess"]
    must_allow = ["write_tmp", "import_stdlib", "thread", "numpy"]
    res["applied"] = True
    res["verified"] = all(res[k].startswith("blocked") for k in must_block) and all(res[k] == "allowed" for k in must_allow)
    print(json.dumps(res))


if __name__ == "__main__":
    main()
