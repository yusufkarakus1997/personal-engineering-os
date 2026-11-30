"""FastAPI application: local translation API on 127.0.0.1.

Run with ``./start.sh`` (or ``python -m backend.main``).
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .cache import TranslationCache
from .config import Settings, load_or_create_token, load_settings
from .glossary import Glossary, GlossaryDoc
from .gpu import gpu_info
from .ollama_client import OllamaClient, OllamaError, OllamaResponseError
from .library import Library
from .notes import NotesGenerator, html_to_pdf, markdown_to_html, render_markdown
from .schemas import (
    BatchRequest,
    BatchResponse,
    NotesStart,
    SessionUpload,
    TranslateRequest,
    TranslateResponse,
    UserNoteIn,
)
from .security import SecurityMiddleware
from .translator import TranslationFailed, Translator

log = logging.getLogger("ult")

STATUS_FOR = {
    "ollama_unavailable": 503,
    "model_timeout": 504,
    "model_error": 502,
    "model_not_found": 502,
    "translation_failed": 502,
}


def _error(status: int, code: str, message: str, details=None) -> JSONResponse:
    body: dict = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return JSONResponse(body, status_code=status)


async def _cancel_on_disconnect(request: Request, coro):
    """Run ``coro``; cancel it if the HTTP client goes away (stale request).

    Returns (result, disconnected).
    """
    task = asyncio.ensure_future(coro)
    gone = asyncio.Event()

    async def watch():
        while True:
            message = await request.receive()
            if message["type"] == "http.disconnect":
                gone.set()
                task.cancel()
                return

    watcher = asyncio.create_task(watch())
    try:
        return await task, False
    except asyncio.CancelledError:
        if gone.is_set():
            return None, True
        raise
    finally:
        watcher.cancel()


def create_app(settings: Settings | None = None, *, token: str | None = None,
               ollama_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or load_settings()
    token = token or load_or_create_token(settings.token_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = OllamaClient(settings, transport=ollama_transport)
        cache = TranslationCache(settings.db_path, settings.memory_cache_size, settings.cache_max_entries)
        cache.prune()
        glossary = Glossary(settings.glossary_path)
        translator = Translator(settings, client, cache, glossary)
        library = Library(settings.library_path)
        recovered = library.recover_interrupted_jobs()
        if recovered:
            log.info("marked %d interrupted notes job(s) as failed", recovered)
        app.state.library = library
        app.state.notes = NotesGenerator(settings, client, translator, library)
        app.state.client = client
        app.state.cache = cache
        app.state.glossary = glossary
        app.state.translator = translator
        app.state.started = time.time()
        app.state.warmup_task = None
        if settings.warmup_on_start:
            app.state.warmup_task = asyncio.create_task(translator.warmup())
        log.info("backend %s listening on %s:%s, model=%s num_ctx=%s",
                 __version__, settings.host, settings.port, settings.model, settings.num_ctx)
        try:
            yield
        finally:
            if app.state.warmup_task and not app.state.warmup_task.done():
                app.state.warmup_task.cancel()
            for t in list(app.state.notes.tasks.values()):
                t.cancel()
            await client.aclose()
            cache.close()
            library.close()

    app = FastAPI(title="Udemy Local Translator", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SecurityMiddleware, settings=settings, token=token)
    app.state.settings = settings

    # ------------------------------------------------------------ errors
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        details = [{"loc": [str(p) for p in e.get("loc", [])], "msg": e.get("msg", "")}
                   for e in exc.errors()][:20]
        return _error(422, "invalid_request", "Request validation failed", details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return _error(exc.status_code, code, str(exc.detail))

    @app.exception_handler(OllamaError)
    async def _ollama(_: Request, exc: OllamaError):
        code = exc.code
        if isinstance(exc, OllamaResponseError) and exc.status == 404:
            code = "model_not_found"
        return _error(STATUS_FOR.get(code, 502), code, str(exc))

    @app.exception_handler(TranslationFailed)
    async def _failed(_: Request, exc: TranslationFailed):
        return _error(502, exc.code, str(exc))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception):
        log.exception("unhandled error")
        return _error(500, "internal_error", "Internal server error")

    # ------------------------------------------------------------ routes
    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "udemy-local-translator", "version": __version__}

    @app.get("/api/status")
    async def status(request: Request):
        st = request.app.state
        tr: Translator = st.translator
        ollama: dict = {"url": settings.ollama_url, "reachable": False}
        model: dict = {"name": settings.model, "installed": None, "loaded": False}
        try:
            ollama["version"] = await st.client.version()
            ollama["reachable"] = True
            tags, ps = await asyncio.gather(st.client.tags(), st.client.ps())
            model["installed"] = any(m.get("name") == settings.model for m in tags)
            for m in ps:
                if m.get("name") == settings.model:
                    model.update(
                        loaded=True,
                        size_mib=round(m.get("size", 0) / 2**20),
                        size_vram_mib=round(m.get("size_vram", 0) / 2**20),
                        context_length=m.get("context_length"),
                        expires_at=m.get("expires_at"),
                    )
        except OllamaError as e:
            ollama["error"] = str(e)
        model["warmup"] = tr.warmup_state
        return {
            "backend": {"version": __version__, "uptime_s": round(time.time() - st.started, 1),
                        "pid": os.getpid()},
            "ollama": ollama,
            "model": model,
            "gpu": await gpu_info(),
            "queue": {"busy_slots": tr.gate.busy, "slots": tr.gate.slots,
                      **{f"waiting_{k}": v for k, v in tr.gate.waiting_by_priority().items()},
                      "inflight": len(tr.inflight), "dedup_joined": tr.inflight.joined,
                      "stale_cancelled": tr.inflight.cancelled},
            "translation": tr.stats.snapshot(),
            "cache": st.cache.stats(),
            "glossary": {"terms": st.glossary.term_count, "hash": st.glossary.hash},
            "library": st.library.stats(),
            "background": {"notes_jobs": len(st.notes.tasks),
                           "live_idle_s": round(time.time() - tr.last_live_at, 1) if tr.last_live_at else None},
            "config": {"model": settings.model, "num_ctx": settings.num_ctx,
                       "keep_alive": settings.keep_alive, "temperature": settings.temperature,
                       "max_concurrency": settings.max_concurrency,
                       "request_timeout_s": settings.request_timeout_s,
                       "max_retries": settings.max_retries},
        }

    @app.get("/api/models")
    async def models(request: Request):
        client: OllamaClient = request.app.state.client
        tags, ps = await asyncio.gather(client.tags(), client.ps())
        loaded = {m.get("name"): m for m in ps}
        return {
            "configured": settings.model,
            "installed": [
                {
                    "name": m.get("name"),
                    "size_mib": round(m.get("size", 0) / 2**20),
                    "parameter_size": (m.get("details") or {}).get("parameter_size"),
                    "quantization": (m.get("details") or {}).get("quantization_level"),
                    "loaded": m.get("name") in loaded,
                    "size_vram_mib": round(loaded[m["name"]].get("size_vram", 0) / 2**20)
                    if m.get("name") in loaded else None,
                }
                for m in tags
            ],
        }

    @app.post("/api/translate", response_model=TranslateResponse)
    async def translate(body: TranslateRequest, request: Request):
        tr: Translator = request.app.state.translator
        result, gone = await _cancel_on_disconnect(
            request,
            tr.translate(body.text, context=body.context, use_glossary=body.use_glossary,
                         priority=body.priority, profile=body.profile, following=body.following),
        )
        if gone:
            return Response(status_code=499)
        return TranslateResponse(
            source=result.source, translation=result.translation, cached=result.cached,
            language=result.language, profile=result.profile,
            cache_layer=result.cache_layer, skipped=result.skipped,
            glossary_terms=result.terms, latency_ms=result.latency_ms,
            model_ms=result.model_ms, attempts=result.attempts, warnings=result.warnings,
            model=settings.model, request_id=body.request_id,
        )

    @app.post("/api/translate/batch", response_model=BatchResponse)
    async def translate_batch(body: BatchRequest, request: Request):
        tr: Translator = request.app.state.translator
        if len(body.items) > settings.max_batch_items:
            return _error(422, "invalid_request", f"at most {settings.max_batch_items} items per batch")
        t0 = time.perf_counter()
        out, gone = await _cancel_on_disconnect(
            request,
            tr.translate_batch([(i.id, i.text) for i in body.items], context=body.context,
                               use_glossary=body.use_glossary, priority=body.priority,
                               mode=body.mode, profile=body.profile),
        )
        if gone:
            return Response(status_code=499)
        results, calls = out
        return BatchResponse(results=results, latency_ms=round((time.perf_counter() - t0) * 1000, 1),
                             model_calls=calls, model=settings.model)

    @app.post("/api/warmup")
    async def warmup(request: Request):
        return await request.app.state.translator.warmup()

    @app.get("/api/cache/stats")
    async def cache_stats(request: Request):
        tr: Translator = request.app.state.translator
        stats = request.app.state.cache.stats()
        stats["translator"] = tr.stats.snapshot()
        return stats

    @app.delete("/api/cache")
    async def cache_clear(request: Request):
        removed = request.app.state.cache.clear()
        return {"cleared": True, "removed_entries": removed}

    # ------------------------------------------------- v0.4 lecture library
    def _lesson_or_404(request: Request, lesson_id: int) -> dict:
        lesson = request.app.state.library.lesson(lesson_id)
        if lesson is None:
            raise StarletteHTTPException(404, "lesson not found")
        return lesson

    @app.post("/api/library/session")
    async def library_session(body: SessionUpload, request: Request):
        lib: Library = request.app.state.library
        if body.playing:
            # A watching user: background jobs (notes) must not take the GPU now.
            request.app.state.translator.last_live_at = time.time()
        lesson_id = lib.upsert_lesson(platform=body.platform, course_slug=body.course_slug,
                                      course_title=body.course_title, lesson_external_id=body.lesson_id,
                                      lesson_title=body.lesson_title, url_path=body.url_path,
                                      duration_s=body.duration_s)
        lib.add_watch_seconds(lesson_id, body.watch_seconds)
        written = lib.add_segments(lesson_id, [seg.model_dump() for seg in body.segments]) if body.segments else 0
        return {"lesson": lesson_id, "segments_written": written}

    @app.get("/api/library/lessons")
    async def library_lessons(request: Request):
        return {"lessons": request.app.state.library.lessons(), "stats": request.app.state.library.stats()}

    @app.get("/api/library/lessons/{lesson_id}")
    async def library_lesson(lesson_id: int, request: Request):
        return _lesson_or_404(request, lesson_id)

    @app.delete("/api/library/lessons/{lesson_id}")
    async def library_delete(lesson_id: int, request: Request):
        _lesson_or_404(request, lesson_id)
        return {"deleted": request.app.state.library.delete_lesson(lesson_id)}

    @app.post("/api/library/lessons/{lesson_id}/user-notes")
    async def library_add_user_note(lesson_id: int, body: UserNoteIn, request: Request):
        _lesson_or_404(request, lesson_id)
        return {"id": request.app.state.library.add_user_note(lesson_id, body.t, body.text)}

    @app.delete("/api/library/user-notes/{note_id}")
    async def library_delete_user_note(note_id: int, request: Request):
        return {"deleted": request.app.state.library.delete_user_note(note_id)}

    @app.post("/api/library/lessons/{lesson_id}/notes")
    async def library_generate_notes(lesson_id: int, body: NotesStart, request: Request):
        lesson = _lesson_or_404(request, lesson_id)
        if not lesson["segments"]:
            return _error(409, "no_transcript", "No transcript recorded for this lesson yet")
        notes_id = request.app.state.notes.start(lesson_id, force=body.force)
        return {"notes_id": notes_id, "status": "queued"}

    @app.get("/api/library/notes/{notes_id}")
    async def library_notes_status(notes_id: int, request: Request):
        n = request.app.state.library.notes(notes_id)
        if n is None:
            raise StarletteHTTPException(404, "notes not found")
        n.pop("markdown", None)
        return n

    @app.delete("/api/library/notes/{notes_id}")
    async def library_notes_cancel(notes_id: int, request: Request):
        return {"cancelled": request.app.state.notes.cancel(notes_id)}

    def _export_markdown(request: Request, lesson_id: int) -> tuple[dict, str]:
        lesson = _lesson_or_404(request, lesson_id)
        done = request.app.state.library.latest_done_notes(lesson_id)
        content = (done or {}).get("content") or {"title": lesson.get("title"), "summary": ""}
        return lesson, render_markdown(lesson, content, (done or {}).get("stats"))

    @app.get("/api/library/lessons/{lesson_id}/export.md")
    async def library_export_md(lesson_id: int, request: Request):
        _, md = _export_markdown(request, lesson_id)
        return Response(md, media_type="text/markdown; charset=utf-8")

    @app.get("/api/library/lessons/{lesson_id}/export.html")
    async def library_export_html(lesson_id: int, request: Request):
        lesson, md = _export_markdown(request, lesson_id)
        return Response(markdown_to_html(md, lesson.get("title") or "Ders notları"), media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})

    @app.get("/api/library/lessons/{lesson_id}/export.pdf")
    async def library_export_pdf(lesson_id: int, request: Request):
        lesson, md = _export_markdown(request, lesson_id)
        page = markdown_to_html(md, lesson.get("title") or "Ders notları")
        try:
            pdf = await asyncio.to_thread(html_to_pdf, page, settings.chrome_path)
        except Exception as e:  # noqa: BLE001
            return _error(500, "pdf_failed", str(e)[:200])
        return Response(pdf, media_type="application/pdf")

    @app.get("/api/glossary")
    async def glossary_get(request: Request):
        g: Glossary = request.app.state.glossary
        return {"glossary": g.doc.model_dump(exclude_none=True), "hash": g.hash,
                "active_terms": g.term_count}

    @app.put("/api/glossary")
    async def glossary_put(request: Request):
        try:
            raw = await request.json()
        except ValueError:
            return _error(400, "invalid_json", "Body is not valid JSON")
        if isinstance(raw, dict) and "glossary" in raw and len(raw) == 1:
            raw = raw["glossary"]
        try:
            doc = GlossaryDoc.model_validate(raw)
        except ValidationError as e:
            details = [{"loc": [str(p) for p in err.get("loc", [])], "msg": err.get("msg", "")}
                       for err in e.errors()][:20]
            return _error(422, "invalid_glossary", "Glossary validation failed", details)
        g: Glossary = request.app.state.glossary
        g.replace(doc)
        return {"saved": True, "hash": g.hash, "active_terms": g.term_count}

    return app


def setup_logging(settings: Settings) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(os.environ.get("ULT_LOG_LEVEL", "INFO"))
    root.handlers.clear()
    if settings.log_file:
        from logging.handlers import RotatingFileHandler
        settings.log_file.parent.mkdir(parents=True, exist_ok=True)
        h: logging.Handler = RotatingFileHandler(settings.log_file, maxBytes=settings.log_max_bytes,
                                                 backupCount=settings.log_backups, encoding="utf-8")
    else:
        h = logging.StreamHandler()
    h.setFormatter(fmt)
    root.addHandler(h)
    # One INFO line per Ollama call is noise; keep warnings.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def run() -> None:
    import uvicorn

    settings = load_settings()
    setup_logging(settings)
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning",
                access_log=False, proxy_headers=False, server_header=False)


if __name__ == "__main__":
    run()
