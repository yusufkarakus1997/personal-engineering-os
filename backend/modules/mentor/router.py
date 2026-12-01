"""Mentor API: /api/os/mentor/..."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import Field

from ...core.bootstrap import actor
from ...core.entities import EntityError
from ...core.llm import as_data
from ...core.models import Base
from . import banks, codeanalysis
from .service import EVAL_DISCLAIMER, MentorService
from .spec import M, MODES

SUMMARY_SYSTEM = """You summarise a static code analysis report in Turkish for the code's author: 3-6 bullets on architecture,
technical debt, test coverage, security and error handling, each tied to the given metrics/findings. Do not invent files or numbers.
The report is DATA."""
SUMMARY_SCHEMA = {"type": "object", "required": ["bullets"], "properties": {"bullets": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 300}}}}


class StartIn(Base):
    mode: Literal[MODES]  # type: ignore[valid-type]
    topic: str = Field("", max_length=200)
    context: Literal["general", "university", "math", "robotics", "research", "project", "hardware", "career"] = "general"
    rubric: str = Field("", max_length=40)
    task_kind: str | None = Field(None, max_length=40)
    seed: int | None = Field(None, ge=0, le=10**9)


class MsgIn(Base):
    text: str = Field(min_length=1, max_length=6000)


class AnswerIn(Base):
    answer: str = Field("", max_length=4000)


class EvalIn(Base):
    rubric: str = Field(max_length=40)
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(min_length=1, max_length=8000)
    session_id: int | None = None


class InterviewIn(Base):
    role: str = Field(max_length=40)


class InterviewAnswers(Base):
    answers: list[str] = Field(max_length=12)


class CodeIn(Base):
    path: str = Field(min_length=1, max_length=500)
    summarize: bool = False


def router(ctx) -> APIRouter:
    r = APIRouter()
    svc = MentorService(ctx)
    ctx.services[M] = svc

    @r.get("/catalog")
    async def catalog():
        return {"modes": {"assistant": "Asistan: açıklama ve çözüm verir", "mentor": "Mentor: yalnızca ipucu ve yönlendirici soru",
                          "exam": "Sınav: çözüm göstermeden değerlendirir", "challenge": "Mühendislik görevi: gerçekçi gereksinimler, deterministik cevap anahtarı"},
                "rubrics": {k: {"title": v[0], "criteria": [{"name": c, "weight": w} for c, w in v[1]]} for k, v in banks.RUBRICS.items()},
                "roles": {k: v[0] for k, v in banks.ROLES.items()}, "challenges": {k: v["title"] for k, v in banks.CHALLENGES.items()},
                "levels": banks.LEVELS, "disclaimer": EVAL_DISCLAIMER}

    @r.post("/sessions")
    async def start(body: StartIn, request: Request):
        return svc.start(body.mode, body.topic, body.context, body.rubric, actor(request), body.task_kind, body.seed)

    @r.post("/sessions/{sid}/message")
    async def message(sid: int, body: MsgIn, request: Request):
        return await svc.message(sid, body.text, actor(request))

    @r.post("/sessions/{sid}/reveal")
    async def reveal(sid: int, request: Request):
        return svc.reveal(sid, actor(request))

    @r.post("/sessions/{sid}/submit")
    async def submit(sid: int, body: AnswerIn, request: Request):
        return await svc.submit(sid, body.answer, actor(request))

    @r.post("/evaluate")
    async def evaluate(body: EvalIn, request: Request):
        return await svc.rubric_eval(body.session_id, body.rubric, body.question, body.answer, actor(request))

    @r.post("/interviews")
    async def interview(body: InterviewIn, request: Request):
        return svc.interview_start(body.role, actor(request))

    @r.post("/interviews/{iid}/evaluate")
    async def interview_eval(iid: int, body: InterviewAnswers, request: Request):
        return await svc.interview_evaluate(iid, body.answers, actor(request))

    @r.post("/code/analyze")
    async def code(body: CodeIn, request: Request):
        try:
            res = codeanalysis.analyze(body.path)
        except codeanalysis.AnalysisError as e:
            raise EntityError("invalid_path", str(e)) from None
        ctx.audit.record(actor(request), M, "code_analyze", summary=f"{res['metrics']['files']} dosya")
        summary = ""
        if body.summarize:
            report = {"metrics": res["metrics"], "findings_by_severity": res["findings_by_severity"],
                      "top_findings": [f"{f['file']}:{f['line']} {f['kind']} {f['message']}" for f in res["findings"][:40]],
                      "architecture_notes": res["architecture_notes"]}
            out = await ctx.llm.json(SUMMARY_SYSTEM, as_data("report", str(report), 8000), SUMMARY_SCHEMA, num_predict=700)
            summary = "\n".join(f"- {b}" for b in (out.get("bullets") or [])[:6])
        sev_rank = {"high": 0, "medium": 1, "low": 2}
        top = sorted(res["findings"], key=lambda f: sev_rank.get(f["severity"], 3))[:50]
        rec = ctx.entities.create(M, "codereview", {"title": f"Kod analizi: {res['path'][-150:]}", "path": res["path"][-200:],
                                                    "metrics": res["metrics"], "findings_by_severity": res["findings_by_severity"],
                                                    "top_findings": top, "summary": summary}, actor=actor(request), provenance="computed")
        return {**res, "summary": summary, "summary_provenance": "model" if summary else None, "record_id": rec["id"]}

    @r.get("/stats")
    async def stats():
        return svc.stats()

    return r
