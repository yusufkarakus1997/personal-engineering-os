"""FastAPI application: local translation API on 127.0.0.1.

Run with ``./start.sh`` (or ``python -m backend.main``).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path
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
from .asr import AsrService, AsrUnavailable
from .library import Library
from .knowledge import Knowledge, pdf_to_text
from .studio import COOKIE, SESSION_TTL_S, RateLimiter, StudioAuth, token_fingerprint
from .study import Study
from .notes import NotesGenerator, html_to_pdf, markdown_to_html, render_markdown
from .schemas import (
    Activity,
    AsrChunk,
    DocumentIn,
    KnowledgeAsk,
    QuizAnswerIn,
    ReviewIn,
    SelfAssessmentIn,
    AsrStart,
    AutoNotes,
    BatchRequest,
    BatchResponse,
    NotesStart,
    SessionUpload,
    TranslateRequest,
    TranslateResponse,
    UserNoteIn,
)
from .security import SecurityMiddleware
from .core import bootstrap as os_boot
from .modules.catalog import MODULES as OS_MODULES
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
    os_ctx = os_boot.create_context(settings, OS_MODULES)  # Engineering OS (v1.1+), started in lifespan

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        client = OllamaClient(settings, transport=ollama_transport)
        cache = TranslationCache(settings.db_path, settings.memory_cache_size, settings.cache_max_entries)
        cache.prune()
        glossary = Glossary(settings.glossary_path)
        translator = Translator(settings, client, cache, glossary)
        library = Library(settings.library_path)
        recovered = library.recover_interrupted_jobs()
        app.state.library = library
        app.state.notes = NotesGenerator(settings, client, translator, library)
        resumed = app.state.notes.resume_pending()  # checkpointed jobs continue (v0.4.1)
        if recovered or resumed:
            log.info("notes: %d interrupted job(s) re-queued, %d resumed from checkpoint", recovered, resumed)
        app.state.asr = AsrService(settings)
        app.state.knowledge = Knowledge(library, client, translator)
        app.state.study = Study(library, client, translator)
        app.state.client = client
        app.state.translator = translator
        await os_boot.start(os_ctx, app.state)
        app.state.os = os_ctx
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
            app.state.notes.shutting_down = True  # jobs stay 'queued' and resume on the next start
            for t in list(app.state.notes.tasks.values()):
                t.cancel()
            if app.state.notes.tasks:
                await asyncio.gather(*app.state.notes.tasks.values(), return_exceptions=True)
            await os_boot.stop(os_ctx)
            await client.aclose()
            cache.close()
            library.close()

    app = FastAPI(title="Udemy Local Translator", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    studio_auth = StudioAuth()
    limiter = RateLimiter()
    app.state.studio_auth, app.state.limiter = studio_auth, limiter
    app.add_middleware(SecurityMiddleware, settings=settings, token=token, studio_auth=studio_auth, limiter=limiter)
    studio_dir = Path(__file__).resolve().parents[1] / "studio"
    STUDIO_FILES = {"app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8"}  # explicit allow-list
    # v1.1+: module pages. Allow-list built once from the directory (names only, no path components).
    STUDIO_MODULE_FILES = {p.name for p in (studio_dir / "modules").glob("*.js")
                           if p.is_file() and not p.is_symlink() and p.name.replace("_", "").replace(".js", "").isalnum()}

    # ---------------------------------------------- v1.0 Local Learning Studio
    @app.get("/studio")
    async def studio_index():
        return Response((studio_dir / "index.html").read_bytes(), media_type="text/html; charset=utf-8")

    @app.get("/studio/login")
    async def studio_login(code: str = ""):
        sid = studio_auth.redeem(code[:100])
        if not sid:
            return Response("<!doctype html><meta charset=utf-8><p>Giriş bağlantısının süresi doldu ya da kullanıldı. "
                            "Eklenti simgesi → <b>Studio'yu aç</b> ile yeniden açın.</p>",
                            status_code=403, media_type="text/html; charset=utf-8")
        r = Response(status_code=303, headers={"location": "/studio"})
        r.set_cookie(COOKIE, sid, max_age=SESSION_TTL_S, httponly=True, samesite="strict", path="/")
        return r

    @app.get("/studio/{name}")
    async def studio_file(name: str):
        if name not in STUDIO_FILES:  # no path traversal: only these two names exist
            raise StarletteHTTPException(404, "not found")
        return Response((studio_dir / name).read_bytes(), media_type=STUDIO_FILES[name])

    @app.get("/studio/modules/{name}")
    async def studio_module_file(name: str):
        if name not in STUDIO_MODULE_FILES:
            raise StarletteHTTPException(404, "not found")
        return Response((studio_dir / "modules" / name).read_bytes(), media_type="text/javascript; charset=utf-8")

    @app.post("/api/studio/code")
    async def studio_code(request: Request):
        if request.scope.get("state", {}).get("ult_auth") != "token":
            return _error(403, "token_required", "Only the extension (API token) can open a Studio session")
        return {"code": studio_auth.new_code(), "path": "/studio/login"}

    @app.post("/api/studio/logout")
    async def studio_logout(request: Request):
        from .studio import cookie_value
        sid = cookie_value(request.headers.get("cookie", "").encode())
        r = Response(json.dumps({"logged_out": studio_auth.revoke(sid)}), media_type="application/json")
        r.delete_cookie(COOKIE, path="/")
        return r

    @app.get("/api/system")
    async def system_info(request: Request):
        def meminfo():
            out = {}
            for ln in Path("/proc/meminfo").read_text().splitlines():
                k, _, v = ln.partition(":")
                if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
                    out[k] = int(v.split()[0]) // 1024
            return out

        def rss(pid):
            try:
                for ln in Path(f"/proc/{pid}/status").read_text().splitlines():
                    if ln.startswith("VmRSS:"):
                        return int(ln.split()[1]) // 1024
            except OSError:
                return None
        disk = shutil.disk_usage(str(settings.library_path.parent))
        st = request.app.state
        return {"cpu_count": os.cpu_count(), "loadavg": [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]],
                "memory_mib": meminfo(), "backend_rss_mib": rss(os.getpid()),
                "disk_free_gib": round(disk.free / 2**30, 1), "disk_total_gib": round(disk.total / 2**30, 1),
                "gpu": await gpu_info(), "asr": st.asr.engine.status(),
                "queue": {"busy_slots": st.translator.gate.busy, "waiting": st.translator.gate.waiting_by_priority(),
                          "preemptions": st.translator.gate.preemptions},
                "notes_jobs_running": len(st.notes.tasks)}

    @app.get("/api/security")
    async def security_info(request: Request):
        return {"bind": f"{settings.host}:{settings.port}", "allowed_hosts": settings.allowed_hosts,
                "allowed_origins": settings.allowed_origins, "token_fingerprint": token_fingerprint(token),
                "auth": request.scope.get("state", {}).get("ult_auth"),
                "studio_sessions": studio_auth.sessions, "rate_limits": limiter.snapshot(),
                "body_limits": {"default": settings.max_body_bytes, "glossary": settings.max_glossary_body_bytes,
                                "session": settings.max_session_body_bytes, "asr_chunk": settings.max_asr_body_bytes,
                                "document": settings.max_document_body_bytes},
                "remote_ollama_allowed": settings.allow_remote_ollama, "ollama_url": settings.ollama_url,
                "db_integrity": {"library": request.app.state.library.integrity(), "schema_version": request.app.state.library.schema_version()}}

    @app.post("/api/security/studio-logout-all")
    async def studio_logout_all():
        return {"revoked": studio_auth.revoke_all()}

    @app.get("/api/library/notes-jobs")
    async def notes_jobs(request: Request, limit: int = 50):
        return {"jobs": request.app.state.library.notes_jobs(max(1, min(200, limit)))}

    @app.get("/api/settings/public")
    async def settings_public():
        keys = ["model", "num_ctx", "temperature", "keep_alive", "max_concurrency", "request_timeout_s", "max_retries",
                "cache_max_entries", "notes_idle_s", "notes_max_gpu_temp", "notes_retries", "auto_notes_min_segments",
                "asr_model", "asr_device", "asr_cpu_threads", "asr_vram_margin_mib", "asr_max_segment_s", "asr_min_silence_ms"]
        return {k: getattr(settings, k) for k in keys}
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

    @app.exception_handler(AsrUnavailable)
    async def _asr_unavailable(_: Request, exc: AsrUnavailable):
        return _error(503, exc.code, str(exc))

    @app.exception_handler(TranslationFailed)
    async def _failed(_: Request, exc: TranslationFailed):
        return _error(502, exc.code, str(exc))

    os_boot.install(app, os_ctx)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("unhandled error")
        if os_ctx.audit is not None:
            os_ctx.audit.report_error(request.url.path, exc)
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
            "asr": {"sessions": len(st.asr.sessions), "loaded": st.asr.engine.model_name, "device": st.asr.engine.device},
            "background": {"notes_jobs": len(st.notes.tasks), "viewer": st.notes.viewer["state"],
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
        return request.app.state.notes.start(lesson_id, force=body.force, regenerate=body.regenerate)

    @app.post("/api/library/notes/auto")
    async def library_auto_notes(body: AutoNotes, request: Request):
        """Lesson ended or the user moved on: queue notes (they wait for a free GPU)."""
        lib: Library = request.app.state.library
        lesson_id = lib.find_lesson(body.platform, body.course_slug, body.lesson_id)
        if lesson_id is None:
            return {"started": False, "reason": "unknown_lesson"}
        lesson = lib.lesson(lesson_id)
        if len(lesson["segments"]) < request.app.state.settings.auto_notes_min_segments:
            return {"started": False, "reason": "too_short", "segments": len(lesson["segments"])}
        r = request.app.state.notes.start(lesson_id, origin="auto")
        return {"started": not r["existing"], **r}

    # ------------------------------------------------ v0.6 knowledge base
    @app.get("/api/knowledge/search")
    async def knowledge_search(request: Request, q: str = "", limit: int = 10):
        if not q.strip() or len(q) > 300:
            return _error(422, "bad_query", "q must be 1-300 characters")
        return {"hits": request.app.state.knowledge.search(q, max(1, min(30, limit)))}

    @app.post("/api/knowledge/ask")
    async def knowledge_ask(body: KnowledgeAsk, request: Request):
        return await request.app.state.knowledge.ask(body.question, include_general=body.include_general)

    @app.get("/api/knowledge/documents")
    async def knowledge_documents(request: Request):
        return {"documents": request.app.state.library.documents()}

    @app.post("/api/knowledge/documents")
    async def knowledge_add_document(body: DocumentIn, request: Request):
        import base64
        import binascii
        if body.kind == "pdf":
            try:
                data = base64.b64decode(body.pdf_b64 or "", validate=True)
            except (binascii.Error, ValueError):
                return _error(422, "invalid_pdf", "pdf_b64 is not valid base64")
            if not data.startswith(b"%PDF-"):
                return _error(422, "invalid_pdf", "not a PDF file")
            try:
                text = await asyncio.to_thread(pdf_to_text, data)
            except RuntimeError as e:
                return _error(422, "invalid_pdf", str(e))
        else:
            text = body.text or ""
        try:
            return request.app.state.knowledge.add_document(body.title, body.kind, text)
        except FileExistsError as e:
            return _error(409, "duplicate_document", str(e))
        except ValueError as e:
            return _error(422, "empty_document", str(e))

    @app.delete("/api/knowledge/documents/{doc_id}")
    async def knowledge_delete_document(doc_id: int, request: Request):
        return {"deleted": request.app.state.library.delete_document(doc_id)}

    # ------------------------------------------------------- v0.7 study
    @app.post("/api/study/lessons/{lesson_id}/cards")
    async def study_make_cards(lesson_id: int, request: Request):
        _lesson_or_404(request, lesson_id)
        try:
            return request.app.state.study.make_cards(lesson_id)
        except LookupError as e:
            return _error(409, "no_notes", str(e))

    @app.get("/api/study/due")
    async def study_due(request: Request, limit: int = 20, lesson_id: int | None = None):
        return {"cards": request.app.state.library.due_cards(time.time(), max(1, min(100, limit)), lesson_id)}

    @app.post("/api/study/cards/{card_id}/review")
    async def study_review(card_id: int, body: ReviewIn, request: Request):
        try:
            return request.app.state.study.review(card_id, body.rating)
        except KeyError:
            raise StarletteHTTPException(404, "card not found") from None

    @app.post("/api/study/lessons/{lesson_id}/quiz")
    async def study_make_quiz(lesson_id: int, request: Request):
        _lesson_or_404(request, lesson_id)
        try:
            return await request.app.state.study.make_quiz(lesson_id, request.app.state.notes._terms())
        except LookupError as e:
            return _error(409, "no_transcript", str(e))

    @app.get("/api/study/quizzes/{quiz_id}")
    async def study_quiz(quiz_id: int, request: Request):
        q = request.app.state.library.quiz(quiz_id)
        if q is None:
            raise StarletteHTTPException(404, "quiz not found")
        return q

    @app.post("/api/study/quizzes/{quiz_id}/answers")
    async def study_answer(quiz_id: int, body: QuizAnswerIn, request: Request):
        try:
            return request.app.state.study.answer(quiz_id, body.item, choice=body.choice, self_correct=body.self_correct)
        except KeyError:
            raise StarletteHTTPException(404, "quiz item not found") from None
        except ValueError as e:
            return _error(422, "bad_answer", str(e))

    @app.post("/api/study/lessons/{lesson_id}/self")
    async def study_self(lesson_id: int, body: SelfAssessmentIn, request: Request):
        _lesson_or_404(request, lesson_id)
        request.app.state.library.set_self_assessment(lesson_id, body.rating)
        return request.app.state.study.status(lesson_id)

    @app.get("/api/study/lessons/{lesson_id}/cards")
    async def study_cards(lesson_id: int, request: Request):
        _lesson_or_404(request, lesson_id)
        return {"cards": request.app.state.library.cards(lesson_id)}

    @app.get("/api/study/plan")
    async def study_plan(request: Request, tz_offset_min: int = 0, days: int = 7):
        if not -840 <= tz_offset_min <= 840:
            return _error(422, "bad_tz", "tz_offset_min must be within ±14 h")
        return request.app.state.study.plan(tz_offset_min, max(1, min(31, days)))

    @app.get("/api/study/history")
    async def study_history(request: Request, limit: int = 100):
        rows = request.app.state.library.review_history(max(1, min(500, limit)))
        for r in rows:
            r["log"] = json.loads(r.pop("log_json") or "{}")
        return {"reviews": rows}

    @app.get("/api/study/wrong")
    async def study_wrong(request: Request, limit: int = 50):
        return {"answers": request.app.state.library.wrong_answers(max(1, min(200, limit)))}

    @app.get("/api/study/terms")
    async def study_terms(request: Request):
        return {"terms": request.app.state.library.learned_terms()}

    @app.get("/api/study/lessons/{lesson_id}/status")
    async def study_status(lesson_id: int, request: Request):
        _lesson_or_404(request, lesson_id)
        return request.app.state.study.status(lesson_id)

    @app.post("/api/activity")
    async def activity(body: Activity, request: Request):
        request.app.state.notes.viewer_activity(body.state)
        if body.state == "playing":
            request.app.state.translator.last_live_at = time.time()
        return {"ok": True}

    @app.get("/api/library/notes/{notes_id}")
    async def library_notes_status(notes_id: int, request: Request):
        n = request.app.state.library.notes(notes_id)
        if n is None:
            raise StarletteHTTPException(404, "notes not found")
        n.pop("markdown", None)
        n["progress"] = NotesGenerator.public_progress(n.get("progress"))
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

    # ------------------------------------------------- v0.3 speech recognition
    @app.get("/api/asr/status")
    async def asr_status(request: Request):
        svc: AsrService = request.app.state.asr
        st = svc.engine.status()
        st["sessions"] = {k: v.stats for k, v in svc.sessions.items()}
        return st

    @app.post("/api/asr/sessions")
    async def asr_start(body: AsrStart, request: Request):
        svc: AsrService = request.app.state.asr
        await svc.engine.ensure(body.model, body.device)
        sess = svc.create_session(body.latency)
        e = svc.engine
        return {"session_id": sess.id, "model": e.model_name, "device": e.device,
                "compute_type": e.compute_type, "admission": e.admission_reason}

    @app.post("/api/asr/sessions/{sid}/chunk")
    async def asr_chunk(sid: str, body: AsrChunk, request: Request):
        import base64
        import binascii
        svc: AsrService = request.app.state.asr
        sess = svc.sessions.get(sid)
        if sess is None:
            raise StarletteHTTPException(404, "asr session not found")
        try:
            pcm = base64.b64decode(body.pcm16_b64, validate=True)
        except (binascii.Error, ValueError):
            return _error(422, "invalid_audio", "pcm16_b64 is not valid base64")
        if len(pcm) % 2:
            return _error(422, "invalid_audio", "odd number of PCM bytes")
        if not body.paused:
            request.app.state.translator.last_live_at = time.time()  # user is watching
        t0 = time.perf_counter()
        out = await svc.process(sess, pcm, media_end=body.media_time_end, rate=body.playback_rate,
                                paused=body.paused, final=body.final)
        out["processing_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["seq"] = body.seq
        return out

    @app.delete("/api/asr/sessions/{sid}")
    async def asr_stop(sid: str, request: Request):
        return {"stopped": request.app.state.asr.sessions.pop(sid, None) is not None}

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
