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
   compared in constant time. /health stays public but reveals nothing.
"""
from __future__ import annotations

import hmac
import json

from .config import Settings

TOKEN_HEADER = b"x-ult-token"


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
    def __init__(self, app, settings: Settings, token: str):
        self.app = app
        self.settings = settings
        self.token = token.encode()
        self.allowed_hosts = {h.lower().encode() for h in settings.allowed_hosts}
        self.allowed_origins = {o.encode() for o in settings.allowed_origins}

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
        if origin is not None and origin not in self.allowed_origins:
            return await _send_json(send, 403, "origin_forbidden", "Origin not allowed")

        if path.startswith("/api/"):
            supplied = headers.get(TOKEN_HEADER, b"")
            if not supplied or not hmac.compare_digest(supplied, self.token):
                return await _send_json(send, 401, "unauthorized", "Missing or invalid X-ULT-Token")

        if method in {"POST", "PUT", "PATCH"}:
            ctype = headers.get(b"content-type", b"").split(b";")[0].strip().lower()
            if ctype != b"application/json":
                return await _send_json(send, 415, "unsupported_media_type",
                                        "Content-Type must be application/json")

        limit = (self.settings.max_glossary_body_bytes if path == "/api/glossary"
                 else self.settings.max_session_body_bytes if path == "/api/library/session"
                 else self.settings.max_asr_body_bytes if path.startswith("/api/asr/sessions/")
                else self.settings.max_document_body_bytes if path == "/api/knowledge/documents"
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

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                hdrs.append((b"cache-control", b"no-store"))
                hdrs.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": hdrs}
            await send(message)

        await self.app(scope, replay_receive, send_with_headers)
