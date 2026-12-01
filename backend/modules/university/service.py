"""University service: loads the user's records and calls the pure engines."""
from __future__ import annotations

import datetime as dt
import time

from ...core.entities import EntityError
from . import exams as exams_engine
from . import grades, planner
from .spec import M

DEFAULT_LETTERS_NOTE = ("Not sistemi tanımlı değil. Üniversitenizin yönetmeliğindeki harf notu tablosunu "
                        "'Not sistemi' olarak ekleyin (kaynak maddesiyle).")


class UniversityService:
    def __init__(self, ctx):
        self.ctx = ctx

    @property
    def e(self):
        return self.ctx.entities

    def program(self, pid: int) -> dict:
        return self.e.get(M, "program", pid)

    def courses(self, pid: int) -> list[dict]:
        return self.e.list(M, "course", filters={"program_id": pid}, limit=5000)

    def terms(self, pid: int) -> dict[int, dict]:
        return {t["id"]: t for t in self.e.list(M, "term", filters={"program_id": pid}, limit=500)}

    def scheme(self, pid: int, scheme_id: int | None = None) -> dict | None:
        schemes = self.e.list(M, "grading", filters={"program_id": pid}, limit=50)
        if scheme_id:
            for s in schemes:
                if s["id"] == scheme_id:
                    return s
        return schemes[-1] if schemes else None  # oldest = default (list is id DESC)

    def records(self, pid: int) -> list[dict]:
        courses = {c["id"]: c for c in self.courses(pid)}
        terms = self.terms(pid)
        out = []
        if not courses:
            return out
        ids = ",".join(str(i) for i in courses)
        rows = self.ctx.db.q(f"SELECT id FROM uni_attempts WHERE course_id IN ({ids}) ORDER BY id")
        for r in rows:
            a = self.e.get(M, "attempt", r["id"])
            c = courses[a["course_id"]]
            t = terms.get(a.get("term_id"))
            out.append({"attempt_id": a["id"], "course_id": c["id"], "code": c["code"], "title": c["title"],
                        "ects": c.get("ects"), "credits": c.get("credits"), "status": a["status"], "letter": a.get("letter"),
                        "score": a.get("score"), "counts_in_gpa": a.get("counts_in_gpa", True), "verified": a.get("verified"),
                        "provenance": a["provenance"],
                        "term": {"year": t["year"], "season": t["season"], "title": t["title"]} if t else None})
        return out

    # ---------------------------------------------------------------- GPA
    def gpa(self, pid: int) -> dict:
        prog = self.program(pid)
        sch = self.scheme(pid)
        recs = self.records(pid)
        if sch is None:
            return {"cgpa": None, "terms": [], "issues": [DEFAULT_LETTERS_NOTE], "scheme": None,
                    "earned": grades._earned(recs, [], prog.get("gpa_weight", "ects"), "last", []), "records": len(recs)}
        res = grades.gpa(recs, sch["letters"], weight=prog.get("gpa_weight", "ects"), repeat_policy=sch["repeat_policy"],
                         conditional_min_gpa=sch.get("conditional_min_gpa"), conditional_basis=sch.get("conditional_basis", "cumulative"),
                         places=sch.get("rounding", 2))
        res["scheme"] = {"id": sch["id"], "title": sch["title"], "source": sch.get("source") or "",
                         "has_source": bool(sch.get("source"))}
        res["unverified_records"] = sum(1 for r in recs if not r.get("verified"))
        res["records"] = len(recs)
        return res

    def what_if(self, pid: int, hypothetical: list[dict]) -> dict:
        prog = self.program(pid)
        sch = self.scheme(pid)
        if sch is None:
            raise EntityError("no_grading_scheme", DEFAULT_LETTERS_NOTE)
        return grades.what_if(self.records(pid), hypothetical, sch["letters"], weight=prog.get("gpa_weight", "ects"),
                              repeat_policy=sch["repeat_policy"], conditional_min_gpa=sch.get("conditional_min_gpa"),
                              conditional_basis=sch.get("conditional_basis", "cumulative"), places=sch.get("rounding", 2))

    # ----------------------------------------------------------- planning
    def missing(self, pid: int) -> dict:
        prog = self.program(pid)
        g = self.gpa(pid)
        reqs = self.e.list(M, "requirement", filters={"program_id": pid}, limit=500)
        res = planner.missing(prog, self.courses(pid), set(g["earned"]["course_ids"]), reqs, g["earned"], g.get("cgpa"))
        res["earned"] = g["earned"]
        res["cgpa"] = g.get("cgpa")
        return res

    def plan(self, pid: int, body: dict) -> dict:
        prog = self.program(pid)
        courses = self.courses(pid)
        g = self.gpa(pid)
        done = set(g["earned"]["course_ids"])
        exempt = {int(x) for x in body.get("exempt_course_ids") or []}
        planned = {r["course_id"] for r in self.records(pid) if r["status"] in ("planned", "enrolled")}
        include = {int(x) for x in body.get("include_course_ids") or []}
        take = {c["id"] for c in courses if c.get("category") in ("compulsory", "internship", "project", "language")}
        take |= planned | include
        take -= {int(x) for x in body.get("exclude_course_ids") or []}
        today = dt.date.today()
        start_year = int(body.get("start_year") or (today.year if today.month >= 8 else today.year - 1))
        start_season = body.get("start_season") or ("fall" if today.month >= 8 or today.month == 1 else "spring")
        base = planner.PlanParams(start_year=start_year, start_season=start_season,
                                  credit_limit=float(body.get("credit_limit") or prog.get("default_credit_limit") or 30),
                                  allow_summer=bool(body.get("allow_summer", False)),
                                  summer_limit=float(body.get("summer_limit") or prog.get("summer_credit_limit") or 15),
                                  max_terms=min(24, int(body.get("max_terms") or 16)), weight=prog.get("gpa_weight", "ects"))
        variants = {}
        if body.get("compare", True):
            variants = {"Yaz okulu ile": {"allow_summer": True},
                        f"Yüksek yük (+{body.get('load_delta', 6):g})": {"credit_limit": base.credit_limit + float(body.get("load_delta", 6))},
                        f"Hafif yük (−{body.get('load_delta', 6):g})": {"credit_limit": max(1.0, base.credit_limit - float(body.get("load_delta", 6)))}}
        scen = planner.compare_scenarios(courses, done | exempt, take, base, variants)
        max_years = prog.get("max_years")
        for s in scen:
            res = s["plan"]
            if prog.get("start_year") and res["terms"]:
                last = res["terms"][-1]
                yrs = planner.years_between(prog["start_year"], prog.get("start_season", "fall"), last["year"], last["season"])
                s["years_from_start"] = yrs
                s["exceeds_max_years"] = bool(max_years and yrs > max_years)
        exempt_ects = sum(float(c.get("ects") or 0) for c in courses if c["id"] in exempt)
        return {"scenarios": scen, "exempt": {"courses": len(exempt), "ects": exempt_ects},
                "max_years": max_years, "max_years_source": prog.get("max_years_source") or "",
                "label": "SENARYO — kendi verilerinizle hesaplanan tahmindir; muafiyet/yatay geçiş/kredi kararları "
                         "resmi değildir, üniversitenizin onayı gerekir.",
                "conflicts_note": "Ders saatleri girilmişse aynı dönemde çakışan dersler birlikte planlanmaz."}

    def graph(self, pid: int) -> dict:
        g = planner.prereq_graph(self.courses(pid))
        passed = set(self.gpa(pid)["earned"]["course_ids"])
        for n in g["nodes"]:
            n["passed"] = n["id"] in passed
        return g

    # -------------------------------------------------------------- exams
    def exam_plan(self, days: int, daily_minutes: int, tz_offset_min: int = 0) -> dict:
        exams = self.e.list(M, "exam", limit=2000)
        topics = self.e.list(M, "topic", limit=5000)
        courses = {c["id"]: c for c in self.e.list(M, "course", limit=5000)}
        signals = self._signals(topics)
        today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=tz_offset_min)).date()
        return exams_engine.plan(exams, topics, courses, today, days=days, daily_minutes=daily_minutes, signals=signals)

    def _signals(self, topics: list[dict]) -> dict[int, dict]:
        """FSRS and quiz integration: due cards and wrong answers of V1 lessons linked to a course's topics."""
        lib = self.ctx.library
        out: dict[int, dict] = {}
        if lib is None:
            return out
        lessons_by_course: dict[int, set[int]] = {}
        for t in topics:
            lessons_by_course.setdefault(t["course_id"], set()).update(t.get("lesson_ids") or [])
        if not any(lessons_by_course.values()):
            return out
        now = time.time()
        due = lib.due_cards(now, limit=5000)
        wrong = lib.wrong_answers(limit=500)
        for cid, ls in lessons_by_course.items():
            if not ls:
                continue
            out[cid] = {"due_cards": sum(1 for c in due if c.get("lesson_id") in ls),
                        "wrong_answers": sum(1 for w in wrong if w.get("lesson_id") in ls), "lessons": sorted(ls)}
        return out

    def overview(self) -> dict:
        progs = self.e.list(M, "program", limit=50)
        out = []
        for p in progs:
            g = self.gpa(p["id"])
            m = self.missing(p["id"])
            out.append({"program": {k: p.get(k) for k in ("id", "title", "university", "department", "total_ects_required",
                                                           "max_years")},
                        "cgpa": g.get("cgpa"), "earned": g["earned"], "issues": g.get("issues", [])[:5],
                        "requirements": {"total": len(m["items"]), "satisfied": sum(1 for i in m["items"] if i.get("satisfied"))},
                        "unverified_records": g.get("unverified_records", 0)})
        plan = self.exam_plan(7, 120)
        return {"programs": out, "upcoming_exams": plan["upcoming"][:10]}
