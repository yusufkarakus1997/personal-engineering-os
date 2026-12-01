"""Engineering OS start-up/shutdown and the platform API (/api/os/...)."""
from __future__ import annotations

import asyncio
import inspect
import logging
import os
import time
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse

from .db import CORE_MODULE, MigrationError, OsDb
from .entities import PROVENANCE_TR, Entities, EntityError
from .llm import Llm, LlmCancelled, LlmUnavailable
from .platform import CORE_MIGRATIONS, Audit, Config, EventBus, Notifications, SearchIndex
from .registry import ModuleSpec, OsContext
from .sandbox import Sandbox, SandboxError
from .units import DimensionError

log = logging.getLogger("ult.os")
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def actor(request: Request) -> str:
    return (request.scope.get("state") or {}).get("ult_auth") or "unknown"


def err(status: int, code: str, message: str, details=None) -> JSONResponse:
    body = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return JSONResponse(body, status_code=status)


def os_db_path(settings) -> Path:
    return Path(settings.os_db_path) if settings.os_db_path else Path(settings.library_path).with_name("engineering_os.sqlite3")


def migration_plan(modules: list[ModuleSpec]) -> dict:
    plan = {CORE_MODULE: CORE_MIGRATIONS}
    for m in modules:
        if m.migrations:
            plan[m.name] = m.migrations
    return plan


def create_context(settings, modules: list[ModuleSpec]) -> OsContext:
    ctx = OsContext(settings=settings, db=None, entities=None, audit=None, events=None, notifications=None,
                    search=None, config=None)
    ctx.modules = {m.name: m for m in modules}
    return ctx


async def start(ctx: OsContext, app_state) -> None:
    s = ctx.settings
    db = OsDb(os_db_path(s))
    applied = db.migrate(migration_plan(list(ctx.modules.values())))
    if applied:
        log.info("os db: applied %s", ", ".join(applied))
    ctx.db = db
    ctx.audit = Audit(db)
    ctx.events = EventBus(db)
    ctx.notifications = Notifications(db)
    ctx.search = SearchIndex(db)
    ctx.config = Config(db)
    ctx.entities = Entities(db, ctx.audit, ctx.events, ctx.search)
    for m in ctx.modules.values():
        for e in m.entities:
            ctx.entities.register(e)
    ctx.sandbox = Sandbox(slots=s.compute_slots, mem_mib=s.compute_mem_mib, default_timeout=s.compute_timeout_s)
    ctx.app_state = app_state
    ctx.llm = Llm(getattr(app_state, "client", None), getattr(app_state, "translator", None),
                  aging_preemptions=s.llm_aging_preemptions, aging_s=s.llm_aging_s, protected_tokens=s.llm_protected_tokens,
                  max_total_s=s.llm_max_total_s)
    for m in ctx.modules.values():
        if m.startup:
            r = m.startup(ctx)
            if inspect.isawaitable(r):
                await r
    ctx.events.publish("core.started", {"modules": list(ctx.modules), "migrations": applied}, store=False)


async def stop(ctx: OsContext) -> None:
    for m in ctx.modules.values():
        if m.shutdown:
            try:
                r = m.shutdown(ctx)
                if inspect.isawaitable(r):
                    await r
            except Exception:
                log.exception("module %s shutdown failed", m.name)
    if ctx.sandbox:
        await ctx.sandbox.close()
    if ctx.db:
        ctx.db.close()


def _proc_rss_mib(pid: int) -> int | None:
    try:
        for ln in Path(f"/proc/{pid}/status").read_text().splitlines():
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) // 1024
    except OSError:
        return None
    return None


def install(app: FastAPI, ctx: OsContext) -> None:
    """Exception handlers + platform routes + every module router."""

    @app.exception_handler(EntityError)
    async def _entity_error(request: Request, exc: EntityError):
        return err(exc.status, exc.code, str(exc), exc.details)

    @app.exception_handler(SandboxError)
    async def _sandbox_error(request: Request, exc: SandboxError):
        status = {"timeout": 504, "worker_crashed": 503, "forbidden": 403, "memory_limit": 422}.get(exc.code, 422)
        return err(status, f"compute_{exc.code}", str(exc))

    @app.exception_handler(DimensionError)
    async def _dim_error(request: Request, exc: DimensionError):
        return err(422, "dimension_mismatch", str(exc))

    @app.exception_handler(LlmCancelled)
    async def _llm_cancelled(request: Request, exc: LlmCancelled):
        return err(409, "cancelled", "Model görevi kullanıcı tarafından iptal edildi.")

    @app.exception_handler(LlmUnavailable)
    async def _llm_busy(request: Request, exc: LlmUnavailable):
        return err(503, "model_busy", str(exc))

    @app.exception_handler(MigrationError)
    async def _mig_error(request: Request, exc: MigrationError):
        return err(500, "migration_error", str(exc))

    r = APIRouter(prefix="/api/os")

    @r.get("/modules")
    async def modules():
        versions = ctx.db.versions()
        out = []
        for m in ctx.modules.values():
            out.append({"name": m.name, "title": m.title, "version": m.version, "description": m.description,
                        "schema_version": versions.get(m.name, 0),
                        "kinds": [{"kind": e.kind, "label": e.label, "refs": e.refs, "list_columns": list(e.list_columns),
                                   "count": ctx.entities.count(m.name, e.kind)} for e in m.entities]})
        return {"modules": out, "core_schema_version": versions.get(CORE_MODULE, 0), "provenance": PROVENANCE_TR}

    @r.get("/{module}/schema")
    async def schema(module: str):
        if module not in ctx.modules:
            raise EntityError("unknown_module", f"unknown module {module}", status=404)
        return {"module": module, "kinds": {e.kind: {"label": e.label, "refs": e.refs, "list_columns": list(e.list_columns),
                                                     "schema": e.json_schema()} for e in ctx.entities.kinds(module)}}

    # ------------------------------------------------ generic entities
    def _module(module: str):
        if module not in ctx.modules:
            raise EntityError("unknown_module", f"unknown module {module}", status=404)

    @r.get("/{module}/e/{kind}")
    async def list_entities(module: str, kind: str, request: Request, limit: int = 500, offset: int = 0):
        _module(module)
        spec = ctx.entities.spec(module, kind)
        filters = {}
        for f in spec.ref_fields:
            v = request.query_params.get(f)
            if v is not None:
                if v in ("", "null"):
                    filters[f] = None
                elif v.isdigit() and len(v) < 16:
                    filters[f] = int(v)
                else:
                    raise EntityError("invalid_filter", f"{f} must be an integer id")
        if "provenance" in request.query_params:
            filters["provenance"] = request.query_params["provenance"]
        return {"items": ctx.entities.list(module, kind, filters=filters, limit=max(1, min(limit, 5000)), offset=max(0, offset))}

    @r.post("/{module}/e/{kind}")
    async def create_entity(module: str, kind: str, request: Request):
        _module(module)
        payload = await request.json()
        if not isinstance(payload, dict):
            raise EntityError("invalid_entity", "JSON object expected")
        prov = payload.pop("provenance", None)
        if prov not in (None, "user", "source", "scenario"):  # API callers cannot claim computed/model/imported
            raise EntityError("invalid_provenance", "provenance can be user, source or scenario here")
        return ctx.entities.create(module, kind, payload, actor=actor(request), provenance=prov)

    @r.get("/{module}/e/{kind}/{eid}")
    async def get_entity(module: str, kind: str, eid: int):
        _module(module)
        return ctx.entities.get(module, kind, eid)

    @r.put("/{module}/e/{kind}/{eid}")
    async def update_entity(module: str, kind: str, eid: int, request: Request):
        _module(module)
        patch = await request.json()
        if not isinstance(patch, dict):
            raise EntityError("invalid_entity", "JSON object expected")
        if patch.get("provenance") not in (None, "user", "source", "scenario"):
            raise EntityError("invalid_provenance", "provenance can be user, source or scenario here")
        return ctx.entities.update(module, kind, eid, patch, actor=actor(request))

    @r.delete("/{module}/e/{kind}/{eid}")
    async def delete_entity(module: str, kind: str, eid: int, request: Request):
        _module(module)
        return {"deleted": ctx.entities.delete(module, kind, eid, actor=actor(request))}

    @r.get("/{module}/export")
    async def export_module(module: str, request: Request):
        _module(module)
        ctx.audit.record(actor(request), module, "export")
        return ctx.entities.export(module, ctx.db.versions().get(module))

    @r.post("/{module}/import")
    async def import_module(module: str, request: Request):
        _module(module)
        doc = await request.json()
        ctx.db.backup(f"pre-import-{module}")
        return ctx.entities.import_(module, doc, actor=actor(request))

    @r.post("/{module}/import-csv")
    async def import_csv(module: str, request: Request):
        """v2.0.1: CSV rows -> records of one kind. Lists use ';', objects/arrays of objects use JSON text.
        Every row is validated first; then one transaction (all or nothing), provenance=imported, backup before."""
        _module(module)
        body = await request.json()
        if not isinstance(body, dict):
            raise EntityError("invalid_csv", "JSON object expected")
        kind, text, parent = body.get("kind"), body.get("csv"), body.get("parent") or {}
        spec = ctx.entities.spec(module, str(kind or ""))
        if not isinstance(text, str) or not text.strip():
            raise EntityError("invalid_csv", "csv text required")
        import csv as _csv
        import io as _io
        import json as _json
        rows = [r for r in _csv.DictReader(_io.StringIO(text.lstrip("\ufeff"))) if any((v or "").strip() for v in r.values())]
        if not rows or len(rows) > 5000:
            raise EntityError("invalid_csv", "1..5000 data rows required (first line = column names)")
        schema = spec.json_schema()
        props = schema.get("properties", {})

        def ftype(name):
            p = props.get(name) or {}
            if "anyOf" in p:
                p = next((x for x in p["anyOf"] if x.get("type") != "null"), p)
            if "$ref" in p:
                return "object"
            return p.get("type", "string"), p.get("items", {})

        unknown = [c for c in rows[0].keys() if c and c not in props]
        if unknown:
            raise EntityError("invalid_csv", f"unknown columns for {kind}: {unknown}", {"allowed": sorted(props)})
        payloads, errors = [], []
        for n, row in enumerate(rows, start=2):
            pl = {k: v for k, v in parent.items() if k in spec.ref_fields}
            for k, v in row.items():
                if not k or v is None or str(v).strip() == "":
                    continue
                v = str(v).strip()
                t = ftype(k)
                typ, items = (t, {}) if isinstance(t, str) else t
                try:
                    if typ == "integer":
                        pl[k] = int(v)
                    elif typ == "number":
                        pl[k] = float(v.replace(",", "."))
                    elif typ == "boolean":
                        pl[k] = v.lower() in ("1", "true", "evet", "yes", "e", "x")
                    elif typ == "array" and (items.get("type") == "string" or (items.get("anyOf") or [{}])[0].get("type") == "string"
                                             or "enum" in items or items.get("type") == "integer"):
                        parts = [x.strip() for x in v.split(";") if x.strip()]
                        pl[k] = [int(x) for x in parts] if items.get("type") == "integer" else parts
                    elif typ in ("array", "object"):
                        pl[k] = _json.loads(v)
                    else:
                        pl[k] = v
                except ValueError:
                    errors.append(f"satır {n}: {k} = {v!r} uygun değil ({typ})")
            payloads.append((n, pl))
        for n, pl in payloads:
            try:
                spec.model.model_validate(pl)
            except Exception as e:  # noqa: BLE001
                errors.append(f"satır {n}: {str(e).splitlines()[1] if len(str(e).splitlines()) > 1 else str(e)[:160]}")
        if errors:
            raise EntityError("invalid_csv", f"CSV doğrulanamadı; hiçbir satır eklenmedi ({len(errors)} hata)", errors[:30])
        ctx.db.backup(f"pre-csv-{module}-{kind}")
        try:
            with ctx.db.tx() as con:
                for _, pl in payloads:
                    ctx.entities.create(module, kind, pl, actor=actor(request), provenance="imported", con=con)
        except EntityError:
            raise
        return {"imported": len(payloads), "kind": kind, "provenance": "imported"}

    # ------------------------------------------------ platform services
    @r.get("/search")
    async def search(q: str, limit: int = 20, include_library: bool = True):
        q = q[:300]
        hits = [{**h, "source": "os"} for h in ctx.search.search(q, max(1, min(limit, 100)))]
        lib = []
        if include_library and getattr(ctx.app_state, "knowledge", None) is not None:
            try:
                lib = [{"module": "library", "kind": h.get("kind", "lesson"), "title": h.get("source_title"),
                        "snippet": h.get("text", "")[:240], "t_label": h.get("t_label"), "lesson_id": h.get("lesson_id"),
                        "document_id": h.get("document_id"), "source": "library"}
                       for h in ctx.app_state.knowledge.search(q, min(limit, 10))]
            except Exception:
                log.exception("library search failed")
        return {"query": q, "items": hits, "library": lib}

    @r.get("/llm/jobs")
    async def llm_jobs():
        """Progress of model calls (v2.0.1): state, tokens, preemptions by live captions, waiting time."""
        return {"jobs": ctx.llm.list_jobs() if ctx.llm else [], "stats": ctx.llm.stats if ctx.llm else {},
                "policy": "Canlı altyazı önce gelir; kesilen OS üretimi kaldığı yerden sürer. Uzun bekleyen işe kısa, kesilemez dilimler verilir."}

    @r.post("/llm/jobs/{jid}/cancel")
    async def llm_cancel(jid: int, request: Request):
        ok = ctx.llm.cancel(jid) if ctx.llm else False
        if ok:
            ctx.audit.record(actor(request), "core", "llm_cancel", entity_id=jid)
        return {"cancelled": ok}

    @r.get("/sandbox/isolation")
    async def sandbox_isolation(refresh: bool = False):
        return await ctx.sandbox.isolation_status(refresh)

    @r.get("/audit")
    async def audit(limit: int = 100, module: str | None = None):
        return {"items": ctx.audit.recent(max(1, min(limit, 1000)), module)}

    @r.get("/errors")
    async def errors(include_resolved: bool = False):
        return {"items": ctx.audit.errors(include_resolved)}

    @r.post("/errors/{eid}/resolve")
    async def resolve_error(eid: int):
        return {"resolved": ctx.db.execute("UPDATE error_reports SET resolved=1 WHERE id=?", (eid,)).rowcount}

    @r.get("/events")
    async def events(limit: int = 100, module: str | None = None, since: float | None = None):
        return {"items": ctx.events.recent(max(1, min(limit, 1000)), since, module)}

    @r.get("/notifications")
    async def notifications(unread_only: bool = False):
        return {"items": ctx.notifications.list(unread_only), "unread": ctx.notifications.unread()}

    @r.post("/notifications/read")
    async def notifications_read(request: Request):
        body = await request.json()
        ids = [int(i) for i in (body.get("ids") or [])][:500] if isinstance(body, dict) else []
        return {"marked": ctx.notifications.mark_read(ids or None)}

    @r.get("/resources")
    async def resources(request: Request):
        st = request.app.state
        load = [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
        mem = {}
        for ln in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = ln.partition(":")
            if k in ("MemTotal", "MemAvailable"):
                mem[k] = int(v.split()[0]) // 1024
        gate = st.translator.gate
        sbx = ctx.sandbox.status()
        return {
            "cpu": {"count": os.cpu_count(), "loadavg": load},
            "memory_mib": mem,
            "backend_rss_mib": _proc_rss_mib(os.getpid()),
            "compute": {**sbx, "worker_rss_mib": [_proc_rss_mib(p) for p in sbx.get("worker_pids", [])]},
            "model_gate": {"busy": gate.busy, "slots": gate.slots, "waiting": gate.waiting_by_priority(),
                           "preemptions": gate.preemptions},
            "llm": ctx.llm.stats if ctx.llm else {},
            "policy": ["Canlı altyazı > etkileşimli model çağrıları > arka plan işleri (önalımlı).",
                       f"Deterministik hesaplar ayrı işçi süreçte: {sbx['slots']} yuva, {sbx['mem_limit_mib']} MiB sınır, nice 10.",
                       "ROS 2/Gazebo yalnızca kullanıcı başlatınca, süre sınırlı ve ayrı ROS_DOMAIN_ID ile."],
            "ts": time.time(),
        }

    @r.get("/db")
    async def db_info():
        return {"path": ctx.db.path.name, "bytes": ctx.db.size_bytes(), "versions": ctx.db.versions(),
                "integrity": ctx.db.integrity(), "backups": ctx.db.backups()[:20],
                "migrations": {m: ctx.db.applied(m) for m in ctx.db.versions()}}

    @r.post("/db/backup")
    async def db_backup(request: Request):
        p = ctx.db.backup("manual")
        ctx.audit.record(actor(request), "core", "backup", summary=p.name)
        return {"backup": p.name}

    @r.get("/backups")
    async def project_backups():
        root = PROJECT_ROOT / "backups"
        files = sorted(root.glob("*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True) if root.exists() else []
        return {"project": [{"name": p.name, "bytes": p.stat().st_size, "mtime": p.stat().st_mtime} for p in files[:50]],
                "os_db": ctx.db.backups()[:20],
                "commands": {"backup": "./backup.sh <etiket>", "list": "./backup.sh --list",
                             "restore_dry_run": "./backup.sh --restore backups/<dosya>",
                             "restore": "./backup.sh --restore backups/<dosya> --yes",
                             "os_rollback": "./os_db.sh rollback <modül> <sürüm>"}}

    @r.post("/backup/full")
    async def full_backup(request: Request):
        """User-initiated full snapshot via ./backup.sh (code + consistent DB copies). Restore stays CLI-only."""
        import subprocess
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        try:
            proc = await asyncio.to_thread(subprocess.run, ["bash", str(PROJECT_ROOT / "backup.sh"), "studio"], cwd=str(PROJECT_ROOT),
                                           env=env, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return err(504, "backup_timeout", "yedek 300 sn içinde bitmedi")
        tail = [ln for ln in (proc.stdout or "").splitlines() if ln.strip()][-3:]
        ctx.audit.record(actor(request), "core", "full_backup", summary=tail[-1][:150] if tail else "")
        if proc.returncode != 0:
            return err(500, "backup_failed", (proc.stderr or "backup.sh başarısız")[-300:])
        return {"ok": True, "output": tail}

    app.include_router(r)
    for m in ctx.modules.values():
        if m.router:
            app.include_router(m.router(ctx), prefix=f"/api/os/{m.name}")


async def run_compute(ctx: OsContext, task: str, args: dict, timeout: float | None = None) -> dict:
    return await ctx.sandbox.run(task, args, timeout)


__all__ = ["create_context", "start", "stop", "install", "actor", "err", "run_compute", "SandboxError", "asyncio"]
