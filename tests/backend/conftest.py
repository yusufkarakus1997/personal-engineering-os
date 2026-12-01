"""Shared fixtures: a scriptable fake Ollama and an in-process API client."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from backend.config import EXTENSION_ID, Settings
from backend.main import create_app

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-token-0123456789abcdefghijklmnop"
BASE = "http://127.0.0.1:17841"
EXT_ORIGIN = f"chrome-extension://{EXTENSION_ID}"


@pytest.fixture
def anyio_backend():
    return "asyncio"


def subtitle_of(payload: dict) -> str:
    """Extract the <subtitle> text from the user message of a chat payload."""
    user = payload["messages"][-1]["content"]
    m = re.search(r"<subtitle>(.*)</subtitle>", user, re.S)
    return m.group(1) if m else ""


class FakeOllama:
    """httpx transport imitating Ollama's native API.

    ``responder(payload) -> str`` produces the assistant content. ``mode`` can
    be set to simulate outages: "down" (connection refused), "500",
    "404", "slow" (sleeps ``delay`` seconds before answering).
    """

    def __init__(self):
        self.calls: list[dict] = []
        self.mode = "ok"
        self.delay = 0.0
        self.active = 0
        self.max_active = 0
        self.cancelled = 0
        self.responder = lambda payload: "ÇEV|" + subtitle_of(payload)

    async def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if self.mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.0-fake"})
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5 * 2**30,
                                                         "details": {"parameter_size": "8.2B",
                                                                     "quantization_level": "Q4_K_M"}}]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b", "size": 5 * 2**30,
                                                         "size_vram": 5 * 2**30, "context_length": 4096}]})
        if path != "/api/chat":
            return httpx.Response(404, json={"error": "not found"})

        payload = json.loads(request.content)
        self.calls.append(payload)
        if payload.get("stream") and self.mode == "ok":
            return self._stream(payload)
        if self.mode == "500":
            return httpx.Response(500, json={"error": "boom"})
        if self.mode == "404":
            return httpx.Response(404, json={"error": "model 'qwen3:8b' not found"})
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            content = self.responder(payload)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.active -= 1
        return httpx.Response(200, json={
            "model": payload["model"],
            "message": {"role": "assistant", "content": content},
            "done": True,
            "total_duration": 5_000_000, "load_duration": 0,
            "prompt_eval_count": 100, "prompt_eval_duration": 1_000_000,
            "eval_count": 10, "eval_duration": 2_000_000,
        })

    def _stream(self, payload: dict) -> httpx.Response:
        """NDJSON streaming (v2.0.1). A prefilled assistant message is continued, as Ollama does.
        Constant generation rate like a real model: ``delay`` is the time for the WHOLE response,
        so each 4-char chunk takes delay / chunks(full) — also in a resumed request, which only
        streams the rest. Closing the stream counts as a cancellation."""
        full = self.responder(payload)
        last = payload["messages"][-1]
        prefix = last["content"] if last.get("role") == "assistant" else ""
        rest = full[len(prefix):] if prefix and full.startswith(prefix) else full
        pieces = [rest[i:i + 4] for i in range(0, len(rest), 4)] or [""]
        per_piece = (self.delay or 0) / max(1, -(-len(full) // 4))
        fake = self

        async def body():
            fake.active += 1
            fake.max_active = max(fake.max_active, fake.active)
            finished = False
            try:
                for p in pieces:
                    if per_piece:
                        await asyncio.sleep(per_piece)
                    yield (json.dumps({"message": {"role": "assistant", "content": p}, "done": False}) + "\n").encode()
                yield (json.dumps({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
                                   "prompt_eval_count": 100, "eval_count": len(pieces)}) + "\n").encode()
                finished = True
            finally:
                fake.active -= 1
                if not finished:
                    fake.cancelled += 1
        return httpx.Response(200, content=body(), headers={"content-type": "application/x-ndjson"})

    @property
    def chat_calls(self) -> int:
        return len(self.calls)


@pytest.fixture
def fake():
    return FakeOllama()


@pytest.fixture
def settings(tmp_path) -> Settings:
    glossary = tmp_path / "glossary.json"
    shutil.copy(ROOT / "data" / "glossary.json", glossary)
    return Settings(
        db_path=tmp_path / "cache.sqlite3",
        glossary_path=glossary,
        token_path=tmp_path / "api_token",
        library_path=tmp_path / "library.sqlite3",
        warmup_on_start=False,
        request_timeout_s=2.0,
        request_deadline_s=5.0,
        retry_base_delay_s=0.01,
        max_retries=2,
    )


@asynccontextmanager
async def running_app(settings: Settings, fake: FakeOllama):
    app = create_app(settings, token=TOKEN, ollama_transport=httpx.MockTransport(fake.handler))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=BASE,
                                     headers={"X-ULT-Token": TOKEN, "Origin": EXT_ORIGIN}) as client:
            client.app = app  # type: ignore[attr-defined]
            yield client


@pytest.fixture
async def api(settings, fake):
    async with running_app(settings, fake) as client:
        yield client
