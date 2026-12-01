"""University API: /api/os/university/..."""
from __future__ import annotations

import base64
import binascii
import re

from fastapi import APIRouter, Request
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.models import Base, Short
from ...knowledge import pdf_to_text
from . import grades, transcript
from .service import UniversityService
from .spec import M


class ComponentIn(Base):
    name: Short = ""
    weight: float = Field(gt=0, le=100)
    score: float | None = Field(None, ge=0, le=100)


class CourseScoreIn(Base):
    components: list[ComponentIn] = Field(min_length=1, max_length=20)


class RequiredFinalIn(Base):
    known: list[ComponentIn] = Field(default_factory=list, max_length=20)
    final_weight: float = Field(gt=0, le=100)
    target: float = Field(ge=0, le=100)
    final_min: float | None = Field(None, ge=0, le=100)


class WhatIfItem(Base):
    course_id: int
    letter: str = Field(min_length=1, max_length=4)


class WhatIfIn(Base):
    program_id: int
    hypothetical: list[WhatIfItem] = Field(min_length=1, max_length=60)


class PlanIn(Base):
    program_id: int
    start_year: int | None = Field(None, ge=1950, le=2100)
    start_season: str | None = Field(None, pattern="^(fall|spring|summer)$")
    credit_limit: float | None = Field(None, ge=1, le=120)
    allow_summer: bool = False
    summer_limit: float | None = Field(None, ge=0, le=60)
    max_terms: int | None = Field(None, ge=1, le=24)
    load_delta: float = Field(6, ge=0, le=40)
    compare: bool = True
    exempt_course_ids: list[int] = Field(default_factory=list, max_length=300)
    include_course_ids: list[int] = Field(default_factory=list, max_length=300)
    exclude_course_ids: list[int] = Field(default_factory=list, max_length=300)
    save_as: Short = ""  # store the result as a scenario record


class TranscriptIn(Base):
    text: str | None = Field(None, max_length=400_000)
    pdf_base64: str | None = Field(None, max_length=8 * 1024 * 1024)


class TranscriptRow(Base):
    code: str = Field(min_length=2, max_length=20)
    title: str = Field(min_length=1, max_length=200)
    ects: float | None = Field(None, ge=0, le=60)
    credits: float | None = Field(None, ge=0, le=30)
    letter: str | None = Field(None, max_length=4)
    status: str = Field("passed", pattern="^(passed|failed|withdrawn|exempt|transfer|incomplete|enrolled|planned)$")
    term_year: int | None = Field(None, ge=1950, le=2100)
    term_season: str | None = Field(None, pattern="^(fall|spring|summer)$")


class TranscriptCommitIn(Base):
    program_id: int
    rows: list[TranscriptRow] = Field(min_length=1, max_length=400)
    source: Short = "transcript import"


def router(ctx) -> APIRouter:
    r = APIRouter()
    svc = UniversityService(ctx)
    ctx.services[M] = svc

    @r.get("/overview")
    async def overview():
        return svc.overview()

    @r.post("/grades/course-score")
    async def course_score(body: CourseScoreIn):
        return {**grades.course_score([c.model_dump() for c in body.components]), "provenance": "computed"}

    @r.post("/grades/required-final")
    async def required_final(body: RequiredFinalIn):
        return {**grades.required_final([c.model_dump() for c in body.known], body.final_weight, body.target, body.final_min),
                "provenance": "computed"}

    @r.get("/programs/{pid}/gpa")
    async def gpa(pid: int):
        return {**svc.gpa(pid), "provenance": "computed"}

    @r.post("/gpa/what-if")
    async def what_if(body: WhatIfIn):
        return svc.what_if(body.program_id, [h.model_dump() for h in body.hypothetical])

    @r.get("/programs/{pid}/missing")
    async def missing(pid: int):
        return svc.missing(pid)

    @r.get("/programs/{pid}/graph")
    async def graph(pid: int):
        return svc.graph(pid)

    @r.get("/programs/{pid}/conflicts")
    async def conflicts(pid: int, term_id: int):
        from .planner import slot_conflicts
        cids = {a["course_id"] for a in ctx.entities.list(M, "attempt", filters={"term_id": term_id}, limit=200)}
        courses = [c for c in svc.courses(pid) if c["id"] in cids]
        return {"conflicts": slot_conflicts(courses), "courses": len(courses)}

    @r.post("/plan")
    async def plan(body: PlanIn, request: Request):
        res = svc.plan(body.program_id, body.model_dump())
        if body.save_as:
            base = res["scenarios"][0]
            ctx.entities.create(M, "scenario", {
                "title": body.save_as, "program_id": body.program_id,
                "kind": "exemption" if body.exempt_course_ids else ("summer" if body.allow_summer else "load"),
                "assumptions": res["label"], "params": body.model_dump(exclude={"save_as"}),
                "result": {"terms_used": base["terms_used"], "graduation_term": base["graduation_term"],
                           "unscheduled": base["unscheduled"]}}, actor=actor(request), provenance="scenario")
        return res

    @r.get("/exams/plan")
    async def exam_plan(days: int = 14, daily_minutes: int = 120, tz_offset_min: int = 0):
        return svc.exam_plan(max(1, min(days, 60)), max(15, min(daily_minutes, 900)), max(-900, min(tz_offset_min, 900)))

    @r.get("/study/history")
    async def study_history():
        from .exams import history
        sessions = ctx.entities.list(M, "study", limit=5000)
        courses = {c["id"]: c for c in ctx.entities.list(M, "course", limit=5000)}
        return history(sessions, courses)

    @r.post("/transcript/parse")
    async def transcript_parse(body: TranscriptIn):
        text = body.text or ""
        if body.pdf_base64:
            try:
                data = base64.b64decode(body.pdf_base64, validate=True)
            except (binascii.Error, ValueError):
                raise EntityError("invalid_pdf", "pdf_base64 is not valid base64") from None
            if not data.startswith(b"%PDF-"):
                raise EntityError("invalid_pdf", "not a PDF file")
            try:
                text = pdf_to_text(data, timeout=60)
            except RuntimeError as e:
                raise EntityError("invalid_pdf", str(e)) from None
        if not text.strip():
            raise EntityError("empty", "no text to parse")
        return transcript.parse(text)

    @r.post("/transcript/commit")
    async def transcript_commit(body: TranscriptCommitIn, request: Request):
        """Store reviewed rows: missing courses and terms are created; attempts are
        provenance=imported and verified=false until the user confirms each one."""
        svc.program(body.program_id)
        who = actor(request)
        courses = {re.sub(r"\s|-", "", c["code"]).upper(): c for c in svc.courses(body.program_id)}
        terms = {(t["year"], t["season"]): t for t in svc.terms(body.program_id).values()}
        created = {"courses": 0, "terms": 0, "attempts": 0}
        ctx.db.backup("pre-transcript-commit")
        for row in body.rows:
            key = re.sub(r"\s|-", "", row.code).upper()
            c = courses.get(key)
            if c is None:
                c = ctx.entities.create(M, "course", {"title": row.title, "program_id": body.program_id, "code": row.code,
                                                      "ects": row.ects or 0, "credits": row.credits or 0,
                                                      "source": body.source}, actor=who, provenance="imported")
                courses[key] = c
                created["courses"] += 1
            tid = None
            if row.term_year and row.term_season:
                t = terms.get((row.term_year, row.term_season))
                if t is None:
                    season_tr = {"fall": "Güz", "spring": "Bahar", "summer": "Yaz"}[row.term_season]
                    t = ctx.entities.create(M, "term", {"title": f"{row.term_year}-{row.term_year + 1} {season_tr}",
                                                        "program_id": body.program_id, "year": row.term_year,
                                                        "season": row.term_season, "status": "completed"},
                                            actor=who, provenance="imported")
                    terms[(row.term_year, row.term_season)] = t
                    created["terms"] += 1
                tid = t["id"]
            ctx.entities.create(M, "attempt", {"title": f"{row.code} {row.term_year or ''} {row.term_season or ''}".strip(),
                                               "course_id": c["id"], "term_id": tid, "status": row.status,
                                               "letter": row.letter, "verified": False, "source": body.source},
                                actor=who, provenance="imported")
            created["attempts"] += 1
        return {"created": created, "note": "İçe aktarılan kayıtlar 'doğrulanmadı' durumunda; kontrol edip onaylayın."}

    @r.post("/attempts/{aid}/verify")
    async def verify_attempt(aid: int, request: Request):
        return ctx.entities.update(M, "attempt", aid, {"verified": True, "provenance": "user"}, actor=actor(request))

    return r
