"""Kernel-enforced isolation for sandbox processes without root (v2.0.1).

Why not bwrap/firejail/namespaces: on this host unprivileged user namespaces are restricted by
AppArmor (`kernel.apparmor_restrict_unprivileged_userns=1`), so `unshare -rn` fails and bwrap
0.9.0 cannot configure loopback ("RTM_NEWADDR: Operation not permitted"); firejail is not
installed (installing it would need sudo).

What works unprivileged (and is applied to the calling process; irreversible):
* seccomp-bpf (PR_SET_NO_NEW_PRIVS + SECCOMP_SET_MODE_FILTER, TSYNC):
  - no sockets at all (socket/socketpair/connect/bind/listen/accept/sendto/sendmsg)
  - no execve/execveat, no fork/vfork; clone only with CLONE_THREAD (threads); clone3 -> ENOSYS
  - no ptrace, mount, unshare/setns, bpf, perf_event_open, io_uring, keyctl, module/kexec/reboot ...
* Landlock (ABI >= 1; ABI 4 also TCP): read-only access below the given read paths, read/write
  only below the given write paths, everything else denied; TCP bind/connect denied (ABI >= 4).
Linux x86_64 only."""
from __future__ import annotations

import ctypes
import errno
import os
import platform
import struct

_libc = ctypes.CDLL(None, use_errno=True)
_libc.syscall.restype = ctypes.c_long

NR = {"seccomp": 317, "landlock_create_ruleset": 444, "landlock_add_rule": 445, "landlock_restrict_self": 446}
DENY = {  # x86_64 syscall numbers -> name
    41: "socket", 42: "connect", 43: "accept", 44: "sendto", 46: "sendmsg", 49: "bind", 50: "listen", 53: "socketpair",
    288: "accept4", 299: "recvmmsg", 307: "sendmmsg", 59: "execve", 322: "execveat", 57: "fork", 58: "vfork", 101: "ptrace",
    165: "mount", 166: "umount2", 272: "unshare", 308: "setns", 321: "bpf", 298: "perf_event_open", 310: "process_vm_readv",
    311: "process_vm_writev", 425: "io_uring_setup", 426: "io_uring_enter", 427: "io_uring_register", 248: "add_key",
    249: "request_key", 250: "keyctl", 135: "personality", 161: "chroot", 155: "pivot_root", 175: "init_module",
    313: "finit_module", 246: "kexec_load", 169: "reboot", 167: "swapon", 168: "swapoff", 172: "iopl", 173: "ioperm",
    323: "userfaultfd", 303: "name_to_handle_at", 304: "open_by_handle_at", 154: "modify_ldt",
}
AUDIT_ARCH_X86_64 = 0xC000003E
CLONE_THREAD = 0x00010000
RET_ALLOW, RET_ERRNO, RET_KILL = 0x7FFF0000, 0x00050000, 0x80000000


class IsolationError(RuntimeError):
    pass


class _SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(_SockFilter))]


def _ins(code, jt, jf, k):
    return _SockFilter(code, jt, jf, k)


def _ld(off):
    return _ins(0x20, 0, 0, off)  # BPF_LD|BPF_W|BPF_ABS


def _jeq(k, jt, jf):
    return _ins(0x15, jt, jf, k)  # BPF_JMP|BPF_JEQ|BPF_K


def _jset(k, jt, jf):
    return _ins(0x45, jt, jf, k)  # BPF_JMP|BPF_JSET|BPF_K


def _ret(k):
    return _ins(0x06, 0, 0, k)  # BPF_RET|BPF_K


def seccomp_program() -> list[_SockFilter]:
    prog = [_ld(4), _jeq(AUDIT_ARCH_X86_64, 1, 0), _ret(RET_KILL), _ld(0)]
    for nr in sorted(DENY):
        prog += [_jeq(nr, 0, 1), _ret(RET_ERRNO | errno.EPERM)]
    prog += [_jeq(435, 0, 1), _ret(RET_ERRNO | errno.ENOSYS)]  # clone3 -> glibc falls back to clone
    # clone: allow only threads (CLONE_THREAD in the low 32 bits of arg0, offset 16)
    prog += [_jeq(56, 0, 3), _ld(16), _jset(CLONE_THREAD, 1, 0), _ret(RET_ERRNO | errno.EPERM), _ret(RET_ALLOW)]
    return prog


def apply_seccomp() -> None:
    if platform.machine() != "x86_64":
        raise IsolationError("seccomp filter is only defined for x86_64")
    prog = seccomp_program()
    arr = (_SockFilter * len(prog))(*prog)
    fprog = _SockFprog(len(prog), ctypes.cast(arr, ctypes.POINTER(_SockFilter)))
    if _libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise IsolationError(f"PR_SET_NO_NEW_PRIVS failed: {os.strerror(ctypes.get_errno())}")
    # seccomp(SECCOMP_SET_MODE_FILTER=1, SECCOMP_FILTER_FLAG_TSYNC=1, &prog)
    if _libc.syscall(NR["seccomp"], 1, 1, ctypes.byref(fprog)) != 0:
        raise IsolationError(f"seccomp filter failed: {os.strerror(ctypes.get_errno())}")


def landlock_abi() -> int:
    v = _libc.syscall(NR["landlock_create_ruleset"], None, 0, 1)  # LANDLOCK_CREATE_RULESET_VERSION
    return int(v) if v > 0 else 0


def apply_landlock(read_paths: list[str], write_paths: list[str]) -> int:
    abi = landlock_abi()
    if abi < 1:
        raise IsolationError("Landlock is not available")
    fs_bits = {1: 13, 2: 14, 3: 15, 4: 15}.get(abi, 16)
    handled_fs = (1 << fs_bits) - 1
    handled_net = 0b11 if abi >= 4 else 0  # BIND_TCP | CONNECT_TCP, no rule -> denied
    attr = struct.pack("QQ", handled_fs, handled_net) if abi >= 4 else struct.pack("Q", handled_fs)
    buf = ctypes.create_string_buffer(attr, len(attr))
    rfd = _libc.syscall(NR["landlock_create_ruleset"], buf, len(attr), 0)
    if rfd < 0:
        raise IsolationError(f"landlock_create_ruleset failed: {os.strerror(ctypes.get_errno())}")
    read_rights = (1 << 0) | (1 << 2) | (1 << 3)  # EXECUTE | READ_FILE | READ_DIR
    try:
        for paths, rights in ((read_paths, read_rights), (write_paths, handled_fs)):
            for p in paths:
                if not os.path.exists(p):
                    continue
                fd = os.open(p, os.O_PATH | os.O_CLOEXEC)
                try:
                    is_dir = os.path.isdir(p)
                    allowed = rights if is_dir else rights & ((1 << 0) | (1 << 1) | (1 << 2) | (1 << 14 if abi >= 3 else 0))
                    rule = struct.pack("=Qi", allowed, fd)  # packed landlock_path_beneath_attr
                    rb = ctypes.create_string_buffer(rule, len(rule))
                    if _libc.syscall(NR["landlock_add_rule"], rfd, 1, rb, 0) != 0:
                        raise IsolationError(f"landlock_add_rule {p}: {os.strerror(ctypes.get_errno())}")
                finally:
                    os.close(fd)
        if _libc.prctl(38, 1, 0, 0, 0) != 0:
            raise IsolationError("PR_SET_NO_NEW_PRIVS failed")
        if _libc.syscall(NR["landlock_restrict_self"], rfd, 0) != 0:
            raise IsolationError(f"landlock_restrict_self failed: {os.strerror(ctypes.get_errno())}")
    finally:
        os.close(rfd)
    return abi


def apply(tmp_dir: str, extra_read: list[str] | None = None) -> dict:
    """Landlock first (needs no socket/exec), then seccomp. Raises IsolationError if either fails."""
    import sys
    read = sorted({os.path.realpath(p) for p in [sys.prefix, sys.base_prefix, sys.exec_prefix, "/usr", "/lib", "/lib64",
                                                   "/etc/ld.so.cache", "/etc/localtime", "/dev/urandom", *(extra_read or [])]})
    abi = apply_landlock(read, [os.path.realpath(tmp_dir), "/dev/null"])
    apply_seccomp()
    return {"landlock_abi": abi, "seccomp": True, "read_paths": read}
