"""Unified assistant API: /api/os/assistant/..."""
from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.models import Base
from .service import CONTEXTS, TOOLS, AssistantService
from .spec import M


class StartIn(Base):
    context: str = Field(pattern=r"^[a-z]{3,20}$")
    title: str = Field("", max_length=200)


class AskIn(Base):
    question: str = Field(min_length=1, max_length=2000)


def router(ctx) -> APIRouter:
    r = APIRouter()
    svc = AssistantService(ctx)
    ctx.services[M] = svc

    @r.get("/contexts")
    async def contexts():
        return {"contexts": {k: {"title": v["title"], "modules": v["modules"] + (["library"] if v["library"] else []),
                                 "tools": sorted(t for t, spec in TOOLS.items() if k in spec[1])} for k, v in CONTEXTS.items()},
                "rules": ["Her oturum tek bir bağlamda çalışır; başka bağlamın verisi aramaya ve araçlara girmez.",
                          "Araçlar deterministik ve şema doğrulamalıdır; kabuk, dosya, ağ ya da robot komutu aracı yoktur.",
                          "Her cevapta modelin gördüğü kayıtlar ve çalıştırılan araçlar listelenir."]}

    @r.post("/sessions")
    async def start(body: StartIn, request: Request):
        if body.context not in CONTEXTS:
            raise EntityError("unknown_context", f"bağlamlar: {', '.join(CONTEXTS)}")
        return ctx.entities.create(M, "session", {"title": body.title or f"{CONTEXTS[body.context]['title']} oturumu", "context": body.context},
                                   actor=actor(request))

    @r.post("/sessions/{sid}/ask")
    async def ask(sid: int, body: AskIn, request: Request):
        return await svc.ask(sid, body.question, actor(request))

    return r
