"""Thin async client for Ollama's native API (/api/chat, /api/tags, /api/ps).

* ``think: false`` and ``stream: false`` are always sent for chat calls.
* Connection errors, timeouts and 5xx responses are retried with exponential
  backoff inside a total deadline; 4xx responses are not retried.
* Cancelling the awaiting task (e.g. because the browser request went stale)
  closes the HTTP connection, which makes Ollama abort generation.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field

import httpx

from .config import Settings

log = logging.getLogger("ult.ollama")


class OllamaError(Exception):
    code = "ollama_error"


class OllamaUnavailable(OllamaError):
    code = "ollama_unavailable"


class OllamaTimeout(OllamaError):
    code = "model_timeout"


class OllamaResponseError(OllamaError):
    code = "model_error"

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class ChatResult:
    content: str
    wall_ms: float
    load_ms: float = 0.0
    prompt_tokens: int = 0
    prompt_eval_ms: float = 0.0
    gen_tokens: int = 0
    gen_ms: float = 0.0
    attempts: int = 1
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def gen_tok_per_s(self) -> float | None:
        return round(self.gen_tokens / (self.gen_ms / 1000), 1) if self.gen_ms else None


class OllamaClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.s = settings
        self._client = httpx.AsyncClient(
            base_url=settings.ollama_url,
            timeout=httpx.Timeout(settings.request_timeout_s, connect=settings.connect_timeout_s),
            transport=transport,
            # Never pick up proxy settings from the environment: traffic must
            # stay on loopback.
            trust_env=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------------ chat
    def build_payload(self, messages: list[dict], *, fmt: dict | str | None = None,
                      num_predict: int | None = None, keep_alive: str | None = None,
                      num_predict_cap: int | None = None) -> dict:
        cap = num_predict_cap or self.s.num_predict_max
        payload: dict = {
            "model": self.s.model,
            "messages": messages,
            "think": False,
            "stream": False,
            "keep_alive": keep_alive or self.s.keep_alive,
            "options": {
                "temperature": self.s.temperature,
                "top_p": self.s.top_p,
                "top_k": self.s.top_k,
                "seed": self.s.seed,
                # num_ctx must stay identical across every request, otherwise
                # Ollama reloads the model.
                "num_ctx": self.s.num_ctx,
                # Translations are capped by num_predict_max; internal callers
                # (lecture notes) pass their own bounded cap.
                "num_predict": min(num_predict or cap, cap),
            },
        }
        if fmt is not None:
            payload["format"] = fmt
        return payload

    async def chat(self, messages: list[dict], *, fmt: dict | str | None = None,
                   num_predict: int | None = None, keep_alive: str | None = None,
                   deadline_s: float | None = None, num_predict_cap: int | None = None,
                   timeout_s: float | None = None) -> ChatResult:
        payload = self.build_payload(messages, fmt=fmt, num_predict=num_predict, keep_alive=keep_alive,
                                     num_predict_cap=num_predict_cap)
        data, wall_ms, attempts = await self._post_with_retry("/api/chat", payload, deadline_s, timeout_s)
        msg = data.get("message") or {}
        content = msg.get("content")
        if not isinstance(content, str):
            raise OllamaResponseError("Ollama response has no message content")
        ns = 1e6
        return ChatResult(
            content=content,
            wall_ms=wall_ms,
            load_ms=data.get("load_duration", 0) / ns,
            prompt_tokens=data.get("prompt_eval_count", 0) or 0,
            prompt_eval_ms=data.get("prompt_eval_duration", 0) / ns,
            gen_tokens=data.get("eval_count", 0) or 0,
            gen_ms=data.get("eval_duration", 0) / ns,
            attempts=attempts,
            raw=data,
        )

    async def stream_chat(self, messages: list[dict], *, fmt: dict | str | None = None, num_predict: int | None = None,
                          num_predict_cap: int | None = None, timeout_s: float | None = None):
        """Streaming chat (v2.0.1): yields ("token", text) per chunk and finally ("done", stats).
        Closing the generator early (consumer stops or is cancelled) closes the HTTP stream,
        which makes Ollama stop generating — used for cooperative preemption with resume."""
        payload = self.build_payload(messages, fmt=fmt, num_predict=num_predict, num_predict_cap=num_predict_cap)
        payload["stream"] = True
        t = timeout_s or self.s.request_timeout_s
        try:
            async with self._client.stream("POST", "/api/chat", json=payload,
                                           timeout=httpx.Timeout(t, connect=self.s.connect_timeout_s)) as r:
                if r.status_code >= 400:
                    body = (await r.aread()).decode("utf-8", "replace")[:300]
                    raise OllamaResponseError(f"Ollama HTTP {r.status_code}: {body}", status=r.status_code)
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("error"):
                        raise OllamaResponseError(str(d["error"])[:300])
                    piece = (d.get("message") or {}).get("content") or ""
                    if piece:
                        yield ("token", piece)
                    if d.get("done"):
                        ns = 1e6
                        yield ("done", {"prompt_tokens": d.get("prompt_eval_count", 0) or 0,
                                        "prompt_eval_ms": d.get("prompt_eval_duration", 0) / ns,
                                        "gen_tokens": d.get("eval_count", 0) or 0, "gen_ms": d.get("eval_duration", 0) / ns,
                                        "load_ms": (d.get("load_duration", 0) or 0) / ns, "done_reason": d.get("done_reason")})
                        return
        except (httpx.TimeoutException, TimeoutError):
            raise OllamaTimeout(f"Ollama stream stalled for {t:.0f}s") from None
        except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.NetworkError) as e:
            raise OllamaUnavailable(f"cannot reach Ollama at {self.s.ollama_url}: {type(e).__name__}") from None

    async def _post_with_retry(self, path: str, payload: dict, deadline_s: float | None,
                               timeout_s: float | None = None):
        deadline = time.monotonic() + (deadline_s or self.s.request_deadline_s)
        per_attempt = timeout_s or self.s.request_timeout_s
        attempt = 0
        last_exc: OllamaError | None = None
        while True:
            attempt += 1
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise last_exc or OllamaTimeout("deadline exceeded before request")
            timeout = httpx.Timeout(min(per_attempt, remaining),
                                    connect=min(self.s.connect_timeout_s, remaining))
            t0 = time.perf_counter()
            try:
                # httpx timeouts are per network operation; wait_for adds a hard
                # wall-clock limit for the whole attempt.
                r = await asyncio.wait_for(
                    self._client.post(path, json=payload, timeout=timeout),
                    timeout=timeout.read + 0.25,
                )
            except (httpx.TimeoutException, TimeoutError) as e:
                last_exc = OllamaTimeout(f"Ollama did not answer within {timeout.read:.1f}s")
                log.warning("ollama timeout (attempt %d): %s", attempt, type(e).__name__)
            except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError,
                    httpx.WriteError, httpx.NetworkError) as e:
                last_exc = OllamaUnavailable(f"cannot reach Ollama at {self.s.ollama_url}: {type(e).__name__}")
                log.warning("ollama unreachable (attempt %d): %s", attempt, e)
            else:
                wall_ms = (time.perf_counter() - t0) * 1000
                if r.status_code < 400:
                    try:
                        return r.json(), wall_ms, attempt
                    except ValueError as e:
                        raise OllamaResponseError("Ollama returned invalid JSON") from e
                detail = _error_text(r)
                if r.status_code < 500:
                    raise OllamaResponseError(f"Ollama {r.status_code}: {detail}", r.status_code)
                last_exc = OllamaResponseError(f"Ollama {r.status_code}: {detail}", r.status_code)
                log.warning("ollama %d (attempt %d): %s", r.status_code, attempt, detail)

            if attempt > self.s.max_retries:
                raise last_exc
            delay = self.s.retry_base_delay_s * (2 ** (attempt - 1))
            delay *= 1 + random.uniform(-0.2, 0.2)  # jitter
            if time.monotonic() + delay >= deadline:
                raise last_exc
            await asyncio.sleep(delay)

    # ------------------------------------------------------------- metadata
    async def _get(self, path: str) -> dict:
        try:
            r = await self._client.get(path, timeout=httpx.Timeout(5.0, connect=self.s.connect_timeout_s))
        except httpx.TimeoutException as e:
            raise OllamaTimeout(f"GET {path} timed out") from e
        except httpx.HTTPError as e:
            raise OllamaUnavailable(f"cannot reach Ollama at {self.s.ollama_url}: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise OllamaResponseError(f"Ollama {r.status_code}: {_error_text(r)}", r.status_code)
        return r.json()

    async def version(self) -> str:
        return (await self._get("/api/version")).get("version", "unknown")

    async def tags(self) -> list[dict]:
        return (await self._get("/api/tags")).get("models", [])

    async def ps(self) -> list[dict]:
        return (await self._get("/api/ps")).get("models", [])

    async def warmup(self, messages: list[dict] | None = None) -> ChatResult:
        """Load the model into VRAM with the exact options used for translation.

        Passing a realistic translation prompt matters: measured on an RTX 4060,
        the first full-length prompt after loading took ~4.4 s when warm-up used
        a 1-token prompt, versus normal latency when warm-up used the real
        system prompt (GPU kernels for that batch size + prefix KV cache are
        prepared during warm-up instead of during the first subtitle).
        """
        return await self.chat(messages or [{"role": "user", "content": "OK"}], num_predict=8,
                               deadline_s=max(self.s.request_deadline_s, 120.0))


def _error_text(r: httpx.Response) -> str:
    try:
        body = r.json()
        if isinstance(body, dict) and "error" in body:
            return str(body["error"])[:300]
    except ValueError:
        pass
    return r.text[:300]
