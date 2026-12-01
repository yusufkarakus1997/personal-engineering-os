"""Research API: /api/os/research/..."""
from __future__ import annotations

import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.models import Base
from . import adapters
from .service import ResearchService
from .spec import M


class PaperIn(Base):
    file_name: str = Field("paper.pdf", max_length=200)
    pdf_base64: str = Field(max_length=8 * 1024 * 1024)


class AskIn(Base):
    question: str = Field(min_length=2, max_length=600)
    paper_ids: list[int] = Field(default_factory=list, max_length=200)


class SummaryIn(Base):
    section: str = Field("abstract", pattern=r"^[a-z_]{3,20}$")


class NetIn(Base):
    adapter: Literal["crossref", "arxiv", "openalex"]
    kind: Literal["doi", "query"] = "doi"  # for arXiv "doi" means an arXiv id
    value: str = Field(min_length=2, max_length=300)
    confirm: bool = False


class NetConfigIn(Base):
    enabled: bool = False
    crossref: bool = False
    arxiv: bool = False
    openalex: bool = False
    openalex_api_key: str | None = Field(None, max_length=200)


class ImportMetaIn(Base):
    item: dict


def router(ctx, transport=None) -> APIRouter:
    r = APIRouter()
    svc = ResearchService(ctx)
    ctx.services[M] = svc
    throttle = adapters.Throttle()

    def net_cfg() -> dict:
        cfg = ctx.config.get(M, "network", {}) or {}
        return {"enabled": bool(cfg.get("enabled")), "crossref": bool(cfg.get("crossref")), "arxiv": bool(cfg.get("arxiv")),
                "openalex": bool(cfg.get("openalex")), "openalex_key_set": bool(ctx.config.get(M, "openalex_api_key"))}

    @r.post("/papers")
    async def add_paper(body: PaperIn, request: Request):
        try:
            data = base64.b64decode(body.pdf_base64, validate=True)
        except (binascii.Error, ValueError):
            raise EntityError("invalid_pdf", "pdf_base64 geçersiz") from None
        return svc.import_pdf(data, body.file_name, actor=actor(request))

    @r.get("/papers/{pid}/pages")
    async def pages(pid: int, page: int | None = None):
        ps = svc.pages_of(pid)
        return {"pages": [p for p in ps if page is None or p["page"] == page]}

    @r.post("/ask")
    async def ask(body: AskIn):
        return await svc.ask(body.question, body.paper_ids or None)

    @r.post("/papers/{pid}/summarize")
    async def summarize(pid: int, body: SummaryIn, request: Request):
        return await svc.summarize(pid, body.section, actor=actor(request))

    @r.get("/projects/{pid}/gap")
    async def gap(pid: int):
        return svc.gap_assessment(pid)

    @r.get("/export/bibtex", response_class=PlainTextResponse)
    async def bibtex(project_id: int | None = None):
        ids = ctx.entities.get(M, "project", project_id).get("paper_ids") if project_id else None
        return PlainTextResponse(svc.bibtex(ids or None), media_type="text/plain; charset=utf-8")

    @r.get("/export/markdown", response_class=PlainTextResponse)
    async def md(project_id: int | None = None):
        ids = ctx.entities.get(M, "project", project_id).get("paper_ids") if project_id else None
        return PlainTextResponse(svc.markdown_bib(ids or None), media_type="text/plain; charset=utf-8")

    @r.get("/projects/{pid}/template/{kind}", response_class=PlainTextResponse)
    async def template(pid: int, kind: Literal["tubitak", "technical"]):
        return PlainTextResponse(svc.template(pid, kind), media_type="text/markdown; charset=utf-8")

    # ----------------------------------------------------- network adapters
    @r.get("/net/config")
    async def get_net():
        return {**net_cfg(), "policy": adapters.POLICY, "user_agent": adapters.USER_AGENT,
                "usage_today": {k: throttle.count(k) for k in adapters.POLICY},
                "rules": ["Varsayılan kapalı; yalnızca sizin başlattığınız tek tek istekler.",
                          "Gönderilen: yalnızca yazdığınız DOI / arXiv kimliği / arama metni. Kişisel veri, token, e-posta gönderilmez.",
                          "Crossref herkese açık havuz: DOI ≤ 4/sn, arama ≤ 1/sn (sağlayıcı: 5/sn ve 1/sn), tek bağlantı; 429'da bekler.",
                          "arXiv: 3 saniyede en fazla 1 istek, tek bağlantı.",
                          "OpenAlex: 2026-02-13'ten beri API anahtarı gerekir (ücretsiz anahtarınızı girin).",
                          "Yalnızca metadata alınır; ücretli/erişim korumalı tam metinler indirilmez."]}

    @r.post("/net/config")
    async def set_net(body: NetConfigIn, request: Request):
        if body.enabled and not ctx.settings.os_network_adapters:
            raise EntityError("disabled_by_admin", "ağ adaptörleri ayarlarda kapatılmış (ULT_OS_NETWORK_ADAPTERS=0)")
        ctx.config.set(M, "network", {"enabled": body.enabled, "crossref": body.crossref, "arxiv": body.arxiv, "openalex": body.openalex})
        if body.openalex_api_key is not None:
            ctx.config.set(M, "openalex_api_key", body.openalex_api_key.strip())
        ctx.audit.record(actor(request), M, "network_config", summary=f"enabled={body.enabled}")
        return net_cfg()

    @r.post("/net/preview")
    async def preview(body: NetIn):
        url = adapters.build_url(body.adapter, body.kind, body.value, "***" if body.adapter == "openalex" else None)
        return {"url": adapters.redact(url), "sends": {"adapter": body.adapter, "value": body.value},
                "allowed": net_cfg()["enabled"] and net_cfg()[body.adapter]}

    @r.post("/net/fetch")
    async def fetch(body: NetIn, request: Request):
        cfg = net_cfg()
        if not (ctx.settings.os_network_adapters and cfg["enabled"] and cfg[body.adapter]):
            raise EntityError("network_disabled", "ağ adaptörü kapalı: Araştırma → Ağ ayarlarından açın", status=403)
        if not body.confirm:
            raise EntityError("confirm_required", "önce önizlemeyi görüp onaylayın (confirm=true)")
        try:
            res = await adapters.fetch(body.adapter, body.kind, body.value, throttle,
                                       api_key=ctx.config.get(M, "openalex_api_key") if body.adapter == "openalex" else None,
                                       transport=getattr(ctx, "net_transport", None))
        except adapters.AdapterError as e:
            raise EntityError(e.code, str(e), status=e.status) from None
        ctx.audit.record(actor(request), M, "network_fetch", summary=f"{body.adapter}:{body.kind}")
        return res

    @r.post("/net/import")
    async def import_meta(body: ImportMetaIn, request: Request):
        it = body.item
        src = it.get("source") if it.get("source") in ("crossref", "arxiv", "openalex") else "manual"
        doi = str(it.get("doi") or "")[:200]
        if doi and any((p.get("doi") or "").lower() == doi.lower() for p in svc.papers()):
            raise EntityError("duplicate", "aynı DOI ile makale zaten var", status=409)
        return ctx.entities.create(M, "paper", {
            "title": str(it.get("title") or "")[:200] or "Adsız", "authors": [str(a)[:200] for a in (it.get("authors") or [])][:60],
            "year": it.get("year") if isinstance(it.get("year"), int) else None, "venue": str(it.get("venue") or "")[:200],
            "doi": doi, "arxiv_id": str(it.get("arxiv_id") or "")[:40], "abstract": str(it.get("abstract") or "")[:20000],
            "metadata_source": src, "retrieved_at": str(it.get("retrieved_at") or "")[:40]}, actor=actor(request), provenance="imported")

    return r
