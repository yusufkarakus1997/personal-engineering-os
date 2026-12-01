"""Knowledge graph API: /api/os/graph/..."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.models import Base
from .service import GraphService
from .spec import M, REL_TR, REL_TYPES


class ImportIn(Base):
    lesson_ids: list[int] = Field(default_factory=list, max_length=500)


class ProposeIn(Base):
    concept_ids: list[int] = Field(default_factory=list, max_length=40)


class LinkIn(Base):
    source: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)
    type: Literal[REL_TYPES]  # type: ignore[valid-type]
    reason: str = Field("", max_length=1000)
    create_missing: bool = False


def router(ctx) -> APIRouter:
    r = APIRouter()
    svc = GraphService(ctx)
    ctx.services[M] = svc

    @r.get("/overview")
    async def overview():
        rels = svc.relations(include_rejected=True)
        by_status, by_prov = {}, {}
        for x in rels:
            by_status[x["status"]] = by_status.get(x["status"], 0) + 1
            by_prov[x["provenance"]] = by_prov.get(x["provenance"], 0) + 1
        return {"concepts": ctx.entities.count(M, "concept"), "relations": len(rels), "by_status": by_status, "by_provenance": by_prov,
                "cycles": svc.cycles(), "types": REL_TR}

    @r.get("/graph")
    async def graph(concept_id: int | None = None, depth: int = 1):
        return svc.neighborhood(concept_id, depth) if concept_id else svc.graph()

    @r.get("/cycles")
    async def cycles():
        return {"cycles": svc.cycles()}

    @r.get("/path/{cid}")
    async def path(cid: int, include_known: bool = False):
        return svc.learning_path(cid, include_known)

    @r.get("/concepts/{cid}/evidence")
    async def evidence(cid: int):
        c = ctx.entities.get(M, "concept", cid)
        rels = [x for x in svc.relations(include_rejected=True) if cid in (x["source_id"], x["target_id"])]
        return {"concept": c, "relations": rels, "learning": svc.learning_evidence(cid)}

    @r.get("/relations/{rid}/evidence")
    async def relation_evidence(rid: int):
        rel = ctx.entities.get(M, "relation", rid)
        a, b = ctx.entities.get(M, "concept", rel["source_id"]), ctx.entities.get(M, "concept", rel["target_id"])
        return {"relation": rel, "cooccurrence": svc.cooccurrence_evidence(a, b)}

    @r.post("/relations/{rid}/{decision}")
    async def decide(rid: int, decision: Literal["confirm", "reject"], request: Request):
        rel = ctx.entities.update(M, "relation", rid, {"status": "confirmed" if decision == "confirm" else "rejected"},
                                  actor=actor(request))
        cyc = svc.cycles() if decision == "confirm" and rel["type"] in ("prerequisite_of", "depends_on") else []
        return {"relation": rel, "cycles": cyc}

    @r.post("/link")
    async def link(body: LinkIn, request: Request):
        who = actor(request)
        a, b = svc.find(body.source), svc.find(body.target)
        if body.create_missing:
            a = a or svc.ensure_concept(body.source, actor=who)[0]
            b = b or svc.ensure_concept(body.target, actor=who)[0]
        if not a or not b:
            raise EntityError("not_found", "kavram bulunamadı (create_missing ile oluşturulabilir)", status=404)
        rel, new = svc.add_relation(a, b, body.type, status="confirmed", reason=body.reason, provenance="user", actor=who)
        return {"relation": rel, "created": new, "cycles": svc.cycles()}

    @r.post("/import/notes")
    async def import_notes(body: ImportIn, request: Request):
        return svc.import_from_notes(body.lesson_ids or None, actor=actor(request))

    @r.post("/propose")
    async def propose(body: ProposeIn, request: Request):
        return await svc.propose(body.concept_ids, actor=actor(request))

    @r.post("/seed")
    async def seed(request: Request):
        return svc.seed(actor=actor(request))

    @r.get("/search")
    async def search(q: str):
        hits = ctx.search.search(q[:200], 30, modules=[M])
        return {"items": hits}

    return r
