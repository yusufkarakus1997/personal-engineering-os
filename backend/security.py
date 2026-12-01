"""Pure-ASGI security layer in front of every route.

Checks, in order:
1. Host header must be the loopback address the server listens on
   (blocks DNS-rebinding attacks from web pages).
2. If an Origin header is present it must be an allowed origin (our
   extension). Browsers always attach Origin to cross-origin POST/PUT/DELETE
   requests, so ordinary web pages cannot drive the API.
3. Request bodies are capped (64 KiB by default, larger for the glossary) and
   POST/PUT bodies must be JSON.
4. Every /api/* route requires the local access token (X-ULT-Token header),
   compared in constant time — or (v1.0) a Studio session cookie together with
   the `X-ULT-Studio: 1` header from the Studio's own origin (see studio.py).
   /health and the Studio's static files stay public but reveal nothing.
5. (v1.0) Rate limits per category (studio.RateLimiter): failed token checks,
   model-heavy calls, documents, login. Valid requests are never slowed by an
   attacker's failures (only failing requests count towards auth_fail).
"""
from __future__ import annotations

import hmac
import json

from .config import Settings

TOKEN_HEADER = b"x-ult-token"
STUDIO_CSP = (b"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
              b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _is_import_path(path: str) -> bool:
    """Engineering OS uploads (module import, transcript/paper PDFs, code analysis)."""
    return path.startswith("/api/os/") and (path.endswith(("/import", "/import-csv", "/import.csv")) or path in IMPORT_PATHS)


IMPORT_PATHS = {"/api/os/university/transcript/parse", "/api/os/research/papers", "/api/os/hardware/datasheets"}


async def _send_json(send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class SecurityMiddleware:
    def __init__(self, app, settings: Settings, token: str, studio_auth=None, limiter=None):
        self.app = app
        self.settings = settings
        self.token = token.encode()
        self.allowed_hosts = {h.lower().encode() for h in settings.allowed_hosts}
        self.allowed_origins = {o.encode() for o in settings.allowed_origins}
        self.studio_origins = {b"http://" + h for h in self.allowed_hosts}  # the dashboard's own origin
        self.studio_auth = studio_auth
        self.limiter = limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = {}
        for k, v in scope.get("headers", []):
            headers.setdefault(k.lower(), v)
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")

        if headers.get(b"host", b"").lower() not in self.allowed_hosts:
            return await _send_json(send, 400, "bad_host", "Host header not allowed")

        origin = headers.get(b"origin")
        if origin is not None and origin not in self.allowed_origins and origin not in self.studio_origins:
            return await _send_json(send, 403, "origin_forbidden", "Origin not allowed")

        auth = None
        if path.startswith("/api/"):
            supplied = headers.get(TOKEN_HEADER, b"")
            if supplied and hmac.compare_digest(supplied, self.token):
                auth = "token"
            elif self._studio_ok(headers, origin):
                auth = "studio"
            else:
                if self.limiter is not None and not self.limiter.allow("auth_fail"):
                    return await _send_json(send, 429, "rate_limited", "Too many failed authentications")
                return await _send_json(send, 401, "unauthorized", "Missing or invalid X-ULT-Token")
            scope.setdefault("state", {})["ult_auth"] = auth

        if self.limiter is not None:
            from .studio import RateLimiter
            cat = RateLimiter.category(path, method)
            if cat and not self.limiter.allow(cat):
                return await _send_json(send, 429, "rate_limited", f"Rate limit for {cat} exceeded; try again in a minute")

        if method in {"POST", "PUT", "PATCH"}:
            ctype = headers.get(b"content-type", b"").split(b";")[0].strip().lower()
            if ctype != b"application/json":
                return await _send_json(send, 415, "unsupported_media_type",
                                        "Content-Type must be application/json")

        limit = (self.settings.max_glossary_body_bytes if path == "/api/glossary"
                 else self.settings.max_session_body_bytes if path == "/api/library/session"
                 else self.settings.max_asr_body_bytes if path.startswith("/api/asr/sessions/")
                else self.settings.max_document_body_bytes if path == "/api/knowledge/documents"
                 else self.settings.max_import_body_bytes if _is_import_path(path)
                 else self.settings.max_body_bytes)
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    return await _send_json(send, 413, "payload_too_large",
                                            f"Request body exceeds {limit} bytes")
            except ValueError:
                return await _send_json(send, 400, "bad_request", "Invalid Content-Length")

        # Read the (bounded) body up front, then replay it. Later receive()
        # calls go to the real channel so disconnects are still observed.
        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                return await _send_json(send, 413, "payload_too_large",
                                        f"Request body exceeds {limit} bytes")
            more = message.get("more_body", False)

        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        studio_page = path == "/studio" or path.startswith("/studio/")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                hdrs.append((b"cache-control", b"no-store"))
                hdrs.append((b"x-content-type-options", b"nosniff"))
                if studio_page:
                    hdrs += [(b"content-security-policy", STUDIO_CSP), (b"x-frame-options", b"DENY"),
                             (b"referrer-policy", b"no-referrer"), (b"cross-origin-opener-policy", b"same-origin")]
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, replay_receive, send_with_headers)

    def _studio_ok(self, headers: dict, origin: bytes | None) -> bool:
        """Dashboard request: valid session cookie + custom header + own origin."""
        if self.studio_auth is None or headers.get(b"x-ult-studio") != b"1":
            return False
        if origin is not None and origin not in self.studio_origins:
            return False
        if headers.get(b"sec-fetch-site", b"same-origin") not in (b"same-origin", b"none"):
            return False
        from .studio import cookie_value
        return self.studio_auth.valid(cookie_value(headers.get(b"cookie")))
