"""Local Learning Studio (v1.0): dashboard sessions and rate limits.

Login (the API token never reaches a web page):
  1. the extension's service worker (token-authenticated) asks POST /api/studio/code
     → a random one-time code, valid 60 s;
  2. it opens http://127.0.0.1:17841/studio/login?code=… ;
  3. the backend swaps the code for a session cookie: HttpOnly, SameSite=Strict,
     Path=/, 12 h, kept in memory only (a backend restart logs out).
API calls from the dashboard carry the cookie AND the header `X-ULT-Studio: 1`.
A page on another origin cannot add that header without a CORS preflight, which
this server never approves, and SameSite=Strict keeps the cookie off cross-site
requests anyway (CSRF). Host/Origin checks of SecurityMiddleware still apply.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import deque

CODE_TTL_S = 60
SESSION_TTL_S = 12 * 3600
COOKIE = "ult_studio"


class StudioAuth:
    def __init__(self):
        self._codes: dict[str, float] = {}
        self._sessions: dict[str, float] = {}
        self._lock = threading.Lock()

    def _gc(self, now: float) -> None:
        for d in (self._codes, self._sessions):
            for k in [k for k, exp in d.items() if exp < now]:
                del d[k]

    def new_code(self) -> str:
        code = secrets.token_urlsafe(24)
        with self._lock:
            self._gc(time.time())
            self._codes[code] = time.time() + CODE_TTL_S
        return code

    def redeem(self, code: str) -> str | None:
        """One-time: a code works once and only before it expires."""
        now = time.time()
        with self._lock:
            self._gc(now)
            exp = self._codes.pop(code or "", None)
            if exp is None or exp < now:
                return None
            sid = secrets.token_urlsafe(32)
            self._sessions[sid] = now + SESSION_TTL_S
            return sid

    def valid(self, sid: str | None) -> bool:
        if not sid:
            return False
        with self._lock:
            exp = self._sessions.get(sid)
            return exp is not None and exp >= time.time()

    def revoke(self, sid: str | None) -> bool:
        with self._lock:
            return self._sessions.pop(sid or "", None) is not None

    def revoke_all(self) -> int:
        with self._lock:
            n = len(self._sessions)
            self._sessions.clear()
            return n

    @property
    def sessions(self) -> int:
        with self._lock:
            self._gc(time.time())
            return len(self._sessions)


def cookie_value(raw: bytes | None, name: str = COOKIE) -> str | None:
    if not raw:
        return None
    for part in raw.decode("latin-1").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None


# ------------------------------------------------------------- rate limits
# (path prefix, method, category). First match wins; None = not limited.
RATE_RULES = [
    ("/api/knowledge/ask", "POST", "model_heavy"),
    ("/api/study/lessons/", "POST", "model_heavy"),     # quiz / cards / self
    ("/api/library/lessons/", "POST", "model_heavy"),   # notes / user notes
    ("/api/library/notes/auto", "POST", "model_heavy"),
    ("/api/knowledge/documents", "POST", "documents"),
    ("/api/asr/sessions", "POST", "asr"),
    ("/api/studio/code", "POST", "login"),
    ("/studio/login", "GET", "login"),
    ("/api/translate", "POST", "translate"),
    # Engineering OS (v1.1+)
    ("/api/os/mathlab/explain", "POST", "model_heavy"),
    ("/api/os/mathlab/", "POST", "compute"),
    ("/api/os/robotics/exercises/draft", "POST", "model_heavy"),
    ("/api/os/robotics/", "POST", "compute"),
    ("/api/os/hardware/calc", "POST", "compute"),
    ("/api/os/venture/calc", "POST", "compute"),
    ("/api/os/assistant/", "POST", "model_heavy"),
    ("/api/os/mentor/", "POST", "model_heavy"),
    ("/api/os/venture/questions", "POST", "model_heavy"),
    ("/api/os/backup/full", "POST", "import"),
    ("/api/os/career/postings/", "POST", "model_heavy"),
    ("/api/os/graph/propose", "POST", "model_heavy"),
    ("/api/os/robotics/exercises/draft", "POST", "model_heavy"),
    ("/api/os/mathlab/explain", "POST", "model_heavy"),
    ("/api/os/research/net/", "POST", "network"),
    ("/api/os/research/papers/", "POST", "model_heavy"),
]
# regex rules checked before the prefix rules
RATE_PATTERNS = [
    (re.compile(r"^/api/os/[a-z]+/import(-csv|\.csv)?$"), "POST", "import"),
    (re.compile(r"^/api/os/university/transcript/parse$"), "POST", "import"),
    (re.compile(r"^/api/os/research/papers$"), "POST", "import"),
]
RATE_LIMITS = {  # requests per 60 s window (all clients are local processes)
    "model_heavy": 60, "documents": 30, "asr": 3000, "login": 20, "translate": 1200, "auth_fail": 30,
    "compute": 240, "network": 20, "import": 20,
}


class RateLimiter:
    """Sliding 60-s window per category. ASR chunks (every 2 s) and live
    captions stay far below their limits; the limits stop runaway loops and
    token guessing, not normal use."""

    def __init__(self, limits: dict | None = None, window_s: float = 60.0):
        self.limits = dict(limits or RATE_LIMITS)
        self.window = window_s
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()
        self.blocked: dict[str, int] = {}

    @staticmethod
    def category(path: str, method: str) -> str | None:
        for rx, m, cat in RATE_PATTERNS:
            if method == m and rx.match(path):
                return cat
        for prefix, m, cat in RATE_RULES:
            if method == m and path.startswith(prefix):
                return cat
        return None

    def allow(self, cat: str, now: float | None = None) -> bool:
        now = now or time.monotonic()
        lim = self.limits.get(cat)
        if lim is None:
            return True
        with self._lock:
            q = self._hits.setdefault(cat, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= lim:
                self.blocked[cat] = self.blocked.get(cat, 0) + 1
                return False
            q.append(now)
            return True

    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            used = {c: sum(1 for t in q if now - t <= self.window) for c, q in self._hits.items()}
        return {"window_s": self.window, "limits": self.limits, "used": used, "blocked": dict(self.blocked)}


def token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:10]
