"""Today / daily tasks / reports: /api/os/today/..."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from ...core.bootstrap import actor
from ...core.models import Base
from .service import M, TodayService


class AcceptIn(Base):
    key: str = Field(min_length=3, max_length=200)
    tz_offset_min: int = Field(0, ge=-900, le=900)


class SettingsIn(Base):
    weights: dict | None = None
    available_minutes: int | None = Field(None, ge=0, le=1440)


def router(ctx) -> APIRouter:
    r = APIRouter()
    svc = TodayService(ctx)
    ctx.services[M] = svc

    @r.get("/suggestions")
    async def suggestions(tz_offset_min: int = 0):
        tz = max(-900, min(900, tz_offset_min))
        res = svc.suggestions(tz)
        res["notifications_sent"] = svc.notify(tz)
        return res

    @r.post("/accept")
    async def accept(body: AcceptIn, request: Request):
        return svc.accept(body.key, body.tz_offset_min, actor(request))

    @r.get("/settings")
    async def get_settings():
        return svc.settings()

    @r.post("/settings")
    async def set_settings(body: SettingsIn):
        return svc.set_settings(body.weights, body.available_minutes)

    @r.get("/report/{period}")
    async def report(period: Literal["day", "week", "month"], tz_offset_min: int = 0):
        return svc.report(period, max(-900, min(900, tz_offset_min)))

    return r
