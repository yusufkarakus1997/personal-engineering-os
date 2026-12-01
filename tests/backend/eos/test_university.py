"""V1.1 University Intelligence: deterministic grades/GPA, planner invariants,
transcript import and the API. All data here is SYNTHETIC (no real transcript)."""
from __future__ import annotations

import base64
import datetime as dt
import random
import shutil

import pytest
from hypothesis import assume, given, settings as hsettings, strategies as st

from backend.modules.university import exams, grades, planner, transcript

pytestmark = pytest.mark.anyio

LETTERS = [  # synthetic scheme (shape of a common Turkish 4.0 table; values are test data, not a regulation)
    {"letter": "AA", "min_score": 90, "points": 4.0, "passing": True},
    {"letter": "BA", "min_score": 85, "points": 3.5, "passing": True},
    {"letter": "BB", "min_score": 80, "points": 3.0, "passing": True},
    {"letter": "CB", "min_score": 75, "points": 2.5, "passing": True},
    {"letter": "CC", "min_score": 65, "points": 2.0, "passing": True},
    {"letter": "DC", "min_score": 58, "points": 1.5, "passing": True, "conditional": True},
    {"letter": "DD", "min_score": 50, "points": 1.0, "passing": True, "conditional": True},
    {"letter": "FF", "min_score": 0, "points": 0.0, "passing": False},
]


def rec(cid, code, ects, letter, year, season, status=None, aid=None):
    status = status or ("failed" if letter == "FF" else "passed")
    return {"attempt_id": aid or cid * 10 + year % 10, "course_id": cid, "code": code, "ects": ects, "credits": ects / 2,
            "status": status, "letter": letter, "counts_in_gpa": True,
            "term": {"year": year, "season": season, "title": f"{year} {season}"}}


# --------------------------------------------------------------- course level
def test_course_score_and_required_final_exact():
    r = grades.course_score([{"name": "vize", "weight": 40, "score": 50}, {"name": "final", "weight": 60, "score": 70}])
    assert r["score"] == 62.0 and r["complete"]
    p = grades.course_score([{"name": "vize", "weight": 40, "score": 50}, {"name": "final", "weight": 60, "score": None}])
    assert p["score"] is None and p["partial_score"] == 20.0 and p["remaining_weight"] == 60.0
    with pytest.raises(grades.GradeError, match="add up to 100"):
        grades.course_score([{"name": "a", "weight": 40, "score": 1}, {"name": "b", "weight": 50, "score": 1}])
    f = grades.required_final([{"weight": 40, "score": 45}], 60, 50)
    assert f["needed_final"] == 53.34 and f["binding"] == "average" and f["achievable"]  # 53.333… rounded UP
    assert grades.required_final([{"weight": 40, "score": 45}], 60, 50, final_min=60)["binding"] == "final_min"
    assert grades.required_final([{"weight": 40, "score": 95}], 60, 30)["binding"] == "already_reached"
    bad = grades.required_final([{"weight": 40, "score": 10}], 60, 90)
    assert bad["needed_final"] == pytest.approx(143.34) and not bad["achievable"]


@hsettings(max_examples=300, deadline=None)
@given(st.integers(5, 95), st.floats(0, 100), st.floats(0, 100), st.one_of(st.none(), st.floats(0, 100)))
def test_required_final_is_minimal_and_sufficient(mid_w, mid, target, final_min):
    fw = 100 - mid_w
    res = grades.required_final([{"weight": mid_w, "score": mid}], fw, target, final_min)
    need = res["needed_final"]
    score_with = grades.dec(mid_w) * grades.dec(mid) / 100 + grades.dec(fw) * grades.dec(need) / 100
    assert score_with >= grades.dec(target) or res["binding"] == "already_reached" and score_with >= grades.dec(target)
    if final_min is not None:
        assert need >= final_min
    if res["binding"] == "average" and need >= 0.01:
        less = grades.dec(mid_w) * grades.dec(mid) / 100 + grades.dec(fw) * (grades.dec(need) - grades.dec("0.01")) / 100
        assert less < grades.dec(target)  # 0.01 lower would miss: the answer is minimal


def test_letter_lookup_boundaries():
    assert grades.letter_for(90, LETTERS)["letter"] == "AA"
    assert grades.letter_for(89.99, LETTERS)["letter"] == "BA"
    assert grades.letter_for(0, LETTERS)["letter"] == "FF"


# ---------------------------------------------------------------------- GPA
def test_gpa_terms_cumulative_and_repeat_policies():
    recs = [rec(1, "MAT101", 6, "FF", 2024, "fall"), rec(2, "FIZ101", 4, "AA", 2024, "fall"),
            rec(1, "MAT101", 6, "CC", 2024, "spring"), rec(3, "BIL102", 5, "BB", 2024, "spring")]
    g = grades.gpa(recs, LETTERS)
    t1, t2 = g["terms"]
    assert t1["gpa"] == 1.6 and t1["cgpa"] == 1.6  # (0*6 + 4*4) / 10
    assert t2["gpa"] == 2.45  # (2*6 + 3*5) / 11 = 2.4545…
    assert t2["cgpa"] == g["cgpa"] == 2.87  # last attempt of MAT101 (CC): 43/15
    assert g["earned"] == {"courses": 3, "ects": 15.0, "credits": 7.5, "course_ids": [1, 2, 3]}
    # best policy differs only when the earlier attempt is better
    recs2 = [rec(1, "MAT101", 6, "BB", 2024, "fall"), rec(1, "MAT101", 6, "CC", 2024, "spring")]
    assert grades.gpa(recs2, LETTERS, repeat_policy="last")["cgpa"] == 2.0
    assert grades.gpa(recs2, LETTERS, repeat_policy="best")["cgpa"] == 3.0
    # exempt counts as earned credit, not in GPA; a letter outside the table (e.g. pass/fail "G") is left out
    # of the GPA and reported, while the user's status "passed" still earns the credit
    recs3 = recs + [rec(4, "TDL101", 2, None, 2024, "fall", status="exempt"), rec(5, "X", 3, "ZZ", 2024, "fall")]
    g3 = grades.gpa(recs3, LETTERS)
    assert g3["cgpa"] == 2.87 and g3["earned"]["ects"] == 20.0 and any("ZZ" in i for i in g3["issues"])


def test_conditional_letters_follow_the_user_rule():
    recs = [rec(1, "A", 6, "DD", 2024, "fall"), rec(2, "B", 6, "CC", 2024, "fall")]  # cgpa 1.5
    g = grades.gpa(recs, LETTERS, conditional_min_gpa=2.0)
    assert g["conditional"][0]["code"] == "A" and g["conditional"][0]["passes"] is False
    assert g["earned"]["courses"] == 1  # DD does not pass under this rule
    ok = grades.gpa(recs + [rec(3, "C", 12, "AA", 2024, "fall")], LETTERS, conditional_min_gpa=2.0)
    assert ok["conditional"][0]["passes"] is True and ok["earned"]["courses"] == 3


@hsettings(max_examples=150, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 8), st.sampled_from([r["letter"] for r in LETTERS]), st.integers(1, 10),
                          st.integers(2020, 2024), st.sampled_from(["fall", "spring"])), min_size=1, max_size=25),
       st.integers(0, 10_000))
def test_gpa_properties(rows, seed):
    recs = [rec(cid, f"C{cid}", ects, letter, y, s, aid=i + 1) for i, (cid, letter, ects, y, s) in enumerate(rows)]
    g = grades.gpa(recs, LETTERS)
    if g["cgpa"] is not None:
        assert 0.0 <= g["cgpa"] <= 4.0
    shuffled = recs[:]
    random.Random(seed).shuffle(shuffled)
    assert grades.gpa(shuffled, LETTERS)["cgpa"] == g["cgpa"]  # order independent
    scaled = [{**r, "ects": r["ects"] * 3} for r in recs]
    assert grades.gpa(scaled, LETTERS)["cgpa"] == g["cgpa"]  # weight scale invariant
    for t in g["terms"]:
        assert 0.0 <= t["gpa"] <= 4.0


def test_what_if_only_changes_planned_attempts():
    recs = [rec(1, "A", 6, "BB", 2024, "fall"), {**rec(2, "B", 6, None, 2025, "fall"), "status": "enrolled", "letter": None}]
    res = grades.what_if(recs, [{"course_id": 2, "letter": "AA"}], LETTERS)
    assert res["before"] == 3.0 and res["after"] == 3.5 and res["label"] == "scenario"
    with pytest.raises(grades.GradeError):
        grades.what_if(recs, [{"course_id": 2, "letter": "Q"}], LETTERS)


# ------------------------------------------------------------------ planner
def course(i, code, ects=6, pre=(), offered=("fall", "spring"), slots=(), cat="compulsory", coreq=()):
    return {"id": i, "code": code, "title": code, "ects": ects, "credits": ects / 2, "prerequisites": list(pre),
            "corequisites": list(coreq), "offered_in": list(offered), "slots": list(slots), "category": cat}


def test_graph_cycles_and_levels():
    cs = [course(1, "A"), course(2, "B", pre=["A"]), course(3, "C", pre=["B"]), course(4, "X", pre=["Y"]),
          course(5, "Y", pre=["X"]), course(6, "Z", pre=["NOPE"])]
    g = planner.prereq_graph(cs)
    assert g["cycles"] == [["X", "Y"]]
    assert {n["code"]: n["level"] for n in g["nodes"]}["C"] == 2
    assert g["unknown"][0]["missing"] == "NOPE"
    p = planner.plan(cs, set(), {1, 2, 3, 4, 5, 6}, planner.PlanParams(2025))
    reasons = {u["code"]: u["reason"] for u in p["unscheduled"]}
    assert "döngü" in reasons["X"] and "katalogda yok" in reasons["Z"]
    assert [c["code"] for t in p["terms"] for c in t["courses"]] == ["A", "B", "C"]


def test_plan_slots_seasons_and_summer_scenario():
    mon = {"day": "mon", "start": "09:00", "end": "11:00"}
    mon2 = {"day": "mon", "start": "10:00", "end": "12:00"}
    cs = [course(1, "A", slots=[mon]), course(2, "B", slots=[mon2]), course(3, "C", pre=["A"], offered=["spring", "summer"]),
          course(4, "D", pre=["C"])]
    p = planner.plan(cs, set(), {1, 2, 3, 4}, planner.PlanParams(2025, credit_limit=30))
    first = [c["code"] for c in p["terms"][0]["courses"]]
    assert "A" in first and "B" not in first  # time conflict
    assert planner.slot_conflicts([cs[0], cs[1]])[0]["day"] == "mon"
    seq = [(t["season"], [c["code"] for c in t["courses"]]) for t in p["terms"]]
    assert seq[1] == ("spring", ["B", "C"]) or seq[1] == ("spring", ["C", "B"])
    # summer school shortens the plan only when courses are offered in summer
    all3 = ["fall", "spring", "summer"]
    cs2 = [course(1, "A", offered=all3), course(2, "B", offered=all3), course(3, "C", offered=all3)]
    summer = planner.plan(cs2, set(), {1, 2, 3}, planner.PlanParams(2025, credit_limit=6, allow_summer=True))
    no_summer = planner.plan(cs2, set(), {1, 2, 3}, planner.PlanParams(2025, credit_limit=6))
    assert summer["complete"] and no_summer["complete"]
    assert summer["graduation_term"] == "2025-2026 Yaz" and no_summer["graduation_term"] == "2026-2027 Güz"
    # a summer with nothing offered is skipped in the result, not counted as progress
    p_s = planner.plan(cs, set(), {1, 2, 3, 4}, planner.PlanParams(2025, credit_limit=6, allow_summer=True))
    assert p_s["complete"] and p_s["regular_terms_used"] == 4
    assert planner.years_between(2025, "fall", 2028, "spring") == 4.0


@hsettings(max_examples=120, deadline=None)
@given(st.integers(2, 10), st.integers(0, 10_000), st.integers(10, 30))
def test_plan_invariants_on_random_catalogs(n, seed, limit):
    rnd = random.Random(seed)
    cs = []
    for i in range(n):
        pre = [f"C{j}" for j in range(i) if rnd.random() < 0.3]
        offered = rnd.choice([["fall"], ["spring"], ["fall", "spring"]])
        cs.append(course(i + 1, f"C{i}", ects=rnd.randint(1, 10), pre=pre, offered=offered))
    done = {c["id"] for c in cs if rnd.random() < 0.2 and not c["prerequisites"]}
    take = {c["id"] for c in cs}
    p = planner.plan(cs, done, take, planner.PlanParams(2025, credit_limit=limit, max_terms=24))
    assert p["complete"], p["unscheduled"]
    when = {}
    for idx, t in enumerate(p["terms"]):
        assert t["load"] <= t["limit"] + 1e-9
        for c in t["courses"]:
            when[c["code"]] = idx
    by = {c["code"]: c for c in cs}
    for code, idx in when.items():
        assert p["terms"][idx]["season"] in by[code]["offered_in"]
        for pre in by[code]["prerequisites"]:
            assert by[pre]["id"] in done or when[pre] < idx  # strictly earlier term
    assert set(when) == {c["code"] for c in cs if c["id"] not in done}


# --------------------------------------------------------------- transcript
SYNTH_TRANSCRIPT = """SENTETİK TRANSKRİPT (test verisi)
2023-2024 Güz
MAT101   Matematik I              4   6   BA   3.50
FİZ101   Fizik I                  3   5   CC
BİL 102  Programlamaya Giriş      3   5   FF
2023-2024 Bahar
MAT102   Matematik II             4   6   AA
BİL102   Programlamaya Giriş      3   5   CB
TDL101   Türk Dili                2   2   EX
Genel Ortalama: 2.91
"""


def test_transcript_parse_synthetic():
    res = transcript.parse(SYNTH_TRANSCRIPT)
    rows = res["rows"]
    assert len(rows) == 6
    assert rows[0]["code"] == "MAT101" and rows[0]["ects"] == 6 and rows[0]["credits"] == 4 and rows[0]["letter"] == "BA"
    assert rows[0]["term"]["season"] == "fall" and rows[3]["term"]["season"] == "spring"
    assert rows[2]["code"] == "BİL102" and rows[2]["status"] == "failed"
    assert rows[5]["status"] == "exempt"


# ---------------------------------------------------------------------- exams
def test_exam_plan_allocates_with_reasons():
    today = dt.date(2026, 12, 1)
    ex = [{"id": 1, "course_id": 10, "title": "Vize", "kind": "midterm", "date": "2026-12-04", "weight": 40, "topics": []},
          {"id": 2, "course_id": 11, "title": "Final", "kind": "final", "date": "2026-12-20", "weight": 60, "topics": []},
          {"id": 3, "course_id": 10, "title": "Geçmiş", "kind": "quiz", "date": "2026-11-01", "weight": 5, "topics": []}]
    tp = [{"id": 1, "course_id": 10, "title": "Türev", "status": "not_started", "weight": 2},
          {"id": 2, "course_id": 10, "title": "İntegral", "status": "confident", "weight": 1},
          {"id": 3, "course_id": 11, "title": "Kalman", "status": "learning", "weight": 1}]
    res = exams.plan(ex, tp, {10: {"code": "MAT"}, 11: {"code": "ROB"}}, today, days=7, daily_minutes=120,
                     signals={10: {"due_cards": 4, "wrong_answers": 2}})
    assert [u["exam_id"] for u in res["upcoming"]] == [1, 2]  # past exam ignored
    day0 = res["schedule"][0]
    assert day0["minutes"] <= 120 and day0["items"][0]["exam_id"] == 1  # nearest, least ready first
    assert any("kart" in r for r in day0["items"][0]["reasons"])
    assert day0["items"][0]["topics"][0]["title"] == "Türev"
    after = res["schedule"][4]  # 2026-12-05: midterm over
    assert all(i["exam_id"] == 2 for i in after["items"])


# ------------------------------------------------------------------------ API
async def _seed(api):
    async def post(kind, body):
        r = await api.post(f"/api/os/university/e/{kind}", json=body)
        assert r.status_code == 200, r.text
        return r.json()
    prog = await post("program", {"title": "Mekatronik (sentetik)", "university": "Test Üniversitesi", "start_year": 2024,
                                  "total_ects_required": 30, "min_cgpa": 2.0, "max_years": 7, "max_years_source": "test"})
    await post("grading", {"title": "Harf tablosu (sentetik)", "program_id": prog["id"], "letters": LETTERS,
                           "conditional_min_gpa": 2.0, "source": "Sentetik yönetmelik md. 1"})
    t1 = await post("term", {"title": "2024-2025 Güz", "program_id": prog["id"], "year": 2024, "season": "fall", "status": "completed"})
    c1 = await post("course", {"title": "Matematik I", "program_id": prog["id"], "code": "MAT101", "ects": 6, "credits": 4})
    c2 = await post("course", {"title": "Matematik II", "program_id": prog["id"], "code": "MAT102", "ects": 6, "credits": 4,
                               "prerequisites": ["MAT101"]})
    c3 = await post("course", {"title": "Dinamik", "program_id": prog["id"], "code": "MKT201", "ects": 6, "credits": 3,
                               "prerequisites": ["MAT102"], "offered_in": ["fall"]})
    await post("attempt", {"title": "MAT101 2024 Güz", "course_id": c1["id"], "term_id": t1["id"], "status": "passed",
                           "letter": "BB", "verified": True})
    await post("requirement", {"title": "Zorunlu dersler", "program_id": prog["id"], "kind": "required_courses",
                               "codes": ["MAT101", "MAT102", "MKT201"], "source": "sentetik"})
    return prog, (c1, c2, c3), t1


async def test_university_api_end_to_end(api):
    prog, (c1, c2, c3), t1 = await _seed(api)
    pid = prog["id"]
    g = (await api.get(f"/api/os/university/programs/{pid}/gpa")).json()
    assert g["cgpa"] == 3.0 and g["earned"]["ects"] == 6 and g["provenance"] == "computed"
    m = (await api.get(f"/api/os/university/programs/{pid}/missing")).json()
    req = [i for i in m["items"] if i["kind"] == "required_courses"][0]
    assert req["missing"] == ["MAT102", "MKT201"] and not m["all_satisfied"]
    p = (await api.post("/api/os/university/plan", json={"program_id": pid, "start_year": 2025, "start_season": "spring",
                                                          "save_as": "temel"})).json()
    base = p["scenarios"][0]["plan"]
    assert [[c["code"] for c in t["courses"]] for t in base["terms"]] == [["MAT102"], ["MKT201"]]
    assert "SENARYO" in p["label"] and len(p["scenarios"]) == 4
    scen = (await api.get("/api/os/university/e/scenario")).json()["items"]
    assert scen[0]["provenance"] == "scenario"
    ex = (await api.post("/api/os/university/plan", json={"program_id": pid, "start_year": 2025, "start_season": "spring",
                                                           "exempt_course_ids": [c2["id"]], "compare": False})).json()
    # MKT201 is offered only in fall: the spring term stays empty (shown, not hidden)
    assert [[c["code"] for c in t["courses"]] for t in ex["scenarios"][0]["plan"]["terms"]] == [[], ["MKT201"]]
    assert ex["exempt"]["ects"] == 6
    rf = (await api.post("/api/os/university/grades/required-final",
                         json={"known": [{"name": "vize", "weight": 40, "score": 45}], "final_weight": 60, "target": 50})).json()
    assert rf["needed_final"] == 53.34
    gr = (await api.get(f"/api/os/university/programs/{pid}/graph")).json()
    assert {e["from"] + ">" + e["to"] for e in gr["edges"]} == {"MAT101>MAT102", "MAT102>MKT201"}
    assert [n["passed"] for n in gr["nodes"] if n["code"] == "MAT101"] == [True]
    # API callers cannot claim computed/model provenance
    r = await api.post("/api/os/university/e/course", json={"title": "x", "program_id": pid, "code": "XX101", "provenance": "computed"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_provenance"
    # export / import roundtrip
    doc = (await api.get("/api/os/university/export")).json()
    imp = (await api.post("/api/os/university/import", json=doc)).json()
    assert imp["imported"]["course"] == 3 and imp["imported"]["program"] == 1
    progs = (await api.get("/api/os/university/e/program")).json()["items"]
    assert len(progs) == 2 and {p["provenance"] for p in progs} == {"user"}


async def test_transcript_commit_marks_rows_unverified(api):
    prog, *_ = await _seed(api)
    parsed = (await api.post("/api/os/university/transcript/parse", json={"text": SYNTH_TRANSCRIPT})).json()
    rows = [{"code": r["code"], "title": r["title"], "ects": r["ects"], "credits": r["credits"], "letter": r["letter"],
             "status": r["status"], "term_year": r["term"]["year"], "term_season": r["term"]["season"]} for r in parsed["rows"]]
    res = (await api.post("/api/os/university/transcript/commit", json={"program_id": prog["id"], "rows": rows})).json()
    assert res["created"]["attempts"] == 6 and res["created"]["terms"] == 2  # 2023-2024 Güz/Bahar are new
    atts = (await api.get("/api/os/university/e/attempt")).json()["items"]
    imported = [a for a in atts if a["provenance"] == "imported"]
    assert len(imported) == 6 and not any(a["verified"] for a in imported)
    v = (await api.post(f"/api/os/university/attempts/{imported[0]['id']}/verify", json={})).json()
    assert v["verified"] and v["provenance"] == "user"
    g = (await api.get(f"/api/os/university/programs/{prog['id']}/gpa")).json()
    assert g["unverified_records"] == 5


@pytest.mark.skipif(not shutil.which("google-chrome") or not shutil.which("pdftotext"), reason="needs Chrome + pdftotext")
async def test_transcript_pdf_roundtrip(api):
    from backend.notes import html_to_pdf
    html = "<!doctype html><meta charset=utf-8><pre style='font:12px monospace'>" + SYNTH_TRANSCRIPT + "</pre>"
    pdf = html_to_pdf(html)
    res = await api.post("/api/os/university/transcript/parse", json={"pdf_base64": base64.b64encode(pdf).decode()})
    assert res.status_code == 200, res.text
    codes = [r["code"] for r in res.json()["rows"]]
    assert codes[:2] == ["MAT101", "FİZ101"] and len(codes) == 6
    bad = await api.post("/api/os/university/transcript/parse", json={"pdf_base64": base64.b64encode(b"hello").decode()})
    assert bad.status_code == 422


async def test_exam_plan_links_v1_lessons(api):
    prog, (c1, *_), _ = await _seed(api)
    soon = (dt.date.today() + dt.timedelta(days=3)).isoformat()
    await api.post("/api/os/university/e/exam", json={"title": "MAT101 Vize", "course_id": c1["id"], "kind": "midterm",
                                                      "date": soon, "weight": 40})
    await api.post("/api/os/university/e/topic", json={"title": "Limit", "course_id": c1["id"], "status": "learning",
                                                       "lesson_ids": [12345]})
    res = (await api.get("/api/os/university/exams/plan?days=5&daily_minutes=60")).json()
    assert res["upcoming"][0]["days_left"] in (2, 3, 4) and res["schedule"][0]["items"]
    assert res["upcoming"][0]["weak_topics"] == ["Limit"]


async def test_os_routes_require_auth(api):
    r = await api.get("/api/os/modules", headers={"X-ULT-Token": "wrong"})
    assert r.status_code == 401
    mods = (await api.get("/api/os/modules")).json()
    assert mods["modules"][0]["name"] == "university" and mods["modules"][0]["schema_version"] == 1
    r = await api.get("/studio/modules/..%2Fapp.js")
    assert r.status_code == 404
