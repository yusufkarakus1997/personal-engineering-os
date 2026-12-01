"""Deterministic grade arithmetic (V1.1). Decimal throughout, ROUND_HALF_UP.

No LLM is involved anywhere in this file. Every rule (weights, letter table,
pass score, final-exam minimum, repeat policy, conditional letters) comes from
the user's grading scheme."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

D = Decimal
HUNDRED = D(100)
SEASON_ORDER = {"fall": 0, "spring": 1, "summer": 2}


class GradeError(ValueError):
    code = "invalid_grades"


def dec(x) -> Decimal:
    if isinstance(x, bool) or x is None:
        raise GradeError(f"number expected, got {x!r}")
    try:
        d = D(str(x))
    except InvalidOperation:
        raise GradeError(f"number expected, got {x!r}") from None
    if not d.is_finite():
        raise GradeError("number must be finite")
    return d


def rnd(x: Decimal, places: int = 2) -> float:
    return float(x.quantize(D(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _check_weights(weights: list[Decimal], total: Decimal = HUNDRED) -> None:
    s = sum(weights, D(0))
    if s != total:
        raise GradeError(f"component weights must add up to {total}, got {s}")


# --------------------------------------------------------------- course level
def course_score(components: list[dict], places: int = 2) -> dict:
    """Weighted course score from components [{name, weight(%), score|None}]."""
    if not components:
        raise GradeError("at least one component is required")
    ws = [dec(c["weight"]) for c in components]
    _check_weights(ws)
    known = [(dec(c["weight"]), dec(c["score"])) for c in components if c.get("score") is not None]
    for _, s in known:
        if not D(0) <= s <= HUNDRED:
            raise GradeError("scores must be between 0 and 100")
    partial = sum((w * s / HUNDRED for w, s in known), D(0))
    known_w = sum((w for w, _ in known), D(0))
    complete = known_w == HUNDRED
    return {"score": rnd(partial, places) if complete else None, "partial_score": rnd(partial, places),
            "known_weight": rnd(known_w, places), "remaining_weight": rnd(HUNDRED - known_w, places), "complete": complete,
            "formula": " + ".join(f"{c['weight']}%×{c['score'] if c.get('score') is not None else '?'}" for c in components)}


def required_final(known: list[dict], final_weight, target, final_min=None, places: int = 2) -> dict:
    """Minimum final-exam score so that the course score reaches ``target``.
    ``final_min`` (e.g. 'final >= 50' rule) can bind instead of the average."""
    fw = dec(final_weight)
    if fw <= 0:
        raise GradeError("final weight must be positive")
    ws = [dec(k["weight"]) for k in known]
    _check_weights(ws + [fw])
    current = sum((dec(k["weight"]) * dec(k["score"]) / HUNDRED for k in known), D(0))
    t = dec(target)
    needed = (t - current) * HUNDRED / fw
    binding = "average"
    if needed < 0:
        needed = D(0)
        binding = "already_reached"
    if final_min is not None and dec(final_min) > needed:
        needed = dec(final_min)
        binding = "final_min"
    # round UP to the grading precision: rounding down could miss the target
    step = D(1).scaleb(-places)
    needed_up = (needed / step).to_integral_value(rounding="ROUND_CEILING") * step
    table = []
    for f in range(0, 101, 10):
        total = current + fw * D(f) / HUNDRED
        table.append({"final": f, "course_score": rnd(total, places),
                      "meets_target": total >= t and (final_min is None or D(f) >= dec(final_min))})
    return {"current_contribution": rnd(current, places), "needed_final": float(needed_up), "binding": binding,
            "achievable": needed_up <= HUNDRED, "target": float(t), "final_weight": float(fw), "table": table,
            "formula": f"gerekli final = (hedef − mevcut katkı) × 100 / final ağırlığı = ({t} − {rnd(current, places)}) × 100 / {fw}"}


def letter_for(score, letters: list[dict]) -> dict | None:
    """Row of the letter table whose min_score is the highest one <= score."""
    s = dec(score)
    rows = sorted(letters, key=lambda r: dec(r["min_score"]), reverse=True)
    for r in rows:
        if s >= dec(r["min_score"]):
            return r
    return None


def points_of(letter: str | None, letters: list[dict]) -> Decimal | None:
    if not letter:
        return None
    for r in letters:
        if r["letter"].upper() == letter.upper():
            return dec(r["points"])
    return None


def row_of(letter: str | None, letters: list[dict]) -> dict | None:
    for r in letters:
        if letter and r["letter"].upper() == letter.upper():
            return r
    return None


# --------------------------------------------------------------------- GPA
def term_key(year: int | None, season: str | None) -> tuple:
    return (year if year is not None else 9999, SEASON_ORDER.get(season or "", 3))


def gpa(records: list[dict], letters: list[dict], *, weight: str = "ects", repeat_policy: str = "last",
        conditional_min_gpa=None, conditional_basis: str = "cumulative", places: int = 2) -> dict:
    """Term GPA and cumulative GPA (CGPA).

    records: [{attempt_id, course_id, code, ects, credits, term: {year, season, title}|None, status,
               letter, counts_in_gpa}]
    * GPA attempts: status passed/failed with a letter found in the table and counts_in_gpa.
    * Term GPA uses every GPA attempt of that term.
    * CGPA after a term uses one attempt per course among attempts up to that term
      (repeat policy: the latest one, or the best one).
    * exempt/transfer: earned credit, not in GPA.
    """
    def w_of(r):
        return dec(r.get(weight) or 0)

    issues: list[str] = []
    gpa_rows = []
    for r in records:
        if r.get("status") not in ("passed", "failed") or not r.get("counts_in_gpa", True):
            continue
        p = points_of(r.get("letter"), letters)
        if p is None:
            issues.append(f"{r.get('code')}: '{r.get('letter')}' not graded with the scheme; left out of GPA")
            continue
        if w_of(r) <= 0:
            issues.append(f"{r.get('code')}: weight ({weight}) is 0; left out of GPA")
            continue
        gpa_rows.append({**r, "points": p, "tkey": term_key((r.get("term") or {}).get("year"), (r.get("term") or {}).get("season"))})
    terms = sorted({x["tkey"] for x in gpa_rows})
    out_terms = []
    for tk in terms:
        in_term = [x for x in gpa_rows if x["tkey"] == tk]
        tw = sum((w_of(x) for x in in_term), D(0))
        tg = sum((x["points"] * w_of(x) for x in in_term), D(0)) / tw
        upto = [x for x in gpa_rows if x["tkey"] <= tk]
        chosen = _choose(upto, repeat_policy)
        cw = sum((w_of(x) for x in chosen), D(0))
        cg = sum((x["points"] * w_of(x) for x in chosen), D(0)) / cw if cw else D(0)
        title = (in_term[0].get("term") or {}).get("title") or (f"{tk[0]}-{list(SEASON_ORDER)[tk[1]] if tk[1] < 3 else '?'}")
        out_terms.append({"term": title, "key": list(tk), "gpa": rnd(tg, places), "weight": rnd(tw, places),
                          "cgpa": rnd(cg, places), "cumulative_weight": rnd(cw, places),
                          "_tg": tg, "_cg": cg})
    chosen_all = _choose(gpa_rows, repeat_policy)
    cw = sum((w_of(x) for x in chosen_all), D(0))
    cgpa = sum((x["points"] * w_of(x) for x in chosen_all), D(0)) / cw if cw else None
    # conditional letters (e.g. DC/DD): pass only if the (term or cumulative) GPA reaches the threshold
    conditional = []
    if conditional_min_gpa is not None:
        thr = dec(conditional_min_gpa)
        by_term = {tuple(t["key"]): t for t in out_terms}
        for x in gpa_rows:
            row = row_of(x.get("letter"), letters)
            if row and row.get("conditional"):
                t = by_term.get(x["tkey"])
                basis_val = t["_tg"] if conditional_basis == "term" else t["_cg"]
                conditional.append({"code": x.get("code"), "letter": x.get("letter"), "term": t["term"],
                                    "basis": conditional_basis, "value": rnd(basis_val, places),
                                    "passes": basis_val >= thr})
    earned = _earned(records, letters, weight, repeat_policy, conditional)
    for t in out_terms:
        t.pop("_tg"), t.pop("_cg")
    return {"weight": weight, "repeat_policy": repeat_policy, "terms": out_terms,
            "cgpa": rnd(cgpa, places) if cgpa is not None else None, "gpa_weight_total": rnd(cw, places),
            "earned": earned, "conditional": conditional, "issues": issues}


def _choose(rows: list[dict], policy: str) -> list[dict]:
    by_course: dict = {}
    for x in rows:
        k = x.get("course_id") or x.get("code")
        cur = by_course.get(k)
        if cur is None:
            by_course[k] = x
        elif policy == "best":
            if (x["points"], x["tkey"]) > (cur["points"], cur["tkey"]):
                by_course[k] = x
        else:  # last
            if (x["tkey"], x.get("attempt_id") or 0) > (cur["tkey"], cur.get("attempt_id") or 0):
                by_course[k] = x
    return list(by_course.values())


def _earned(records, letters, weight, policy, conditional) -> dict:
    failed_conditional = {(c["code"], c["term"]) for c in conditional if not c["passes"]}
    passed_courses: dict = {}
    for r in records:
        st = r.get("status")
        ok = st in ("exempt", "transfer")
        if st == "passed":
            row = row_of(r.get("letter"), letters)
            ok = row is None or row.get("passing", True)  # no letter (pass/fail course) -> trust status
            if row is not None and row.get("conditional"):
                term_title = (r.get("term") or {}).get("title")
                ok = ok and (r.get("code"), term_title) not in failed_conditional
        if ok:
            passed_courses[r.get("course_id") or r.get("code")] = r
    ects = sum((dec(r.get("ects") or 0) for r in passed_courses.values()), D(0))
    credits = sum((dec(r.get("credits") or 0) for r in passed_courses.values()), D(0))
    return {"courses": len(passed_courses), "ects": float(ects), "credits": float(credits),
            "course_ids": sorted(k for k in passed_courses if isinstance(k, int))}


def what_if(records: list[dict], hypothetical: list[dict], letters: list[dict], **kw) -> dict:
    """GPA if the given courses end with the given letters (planned/enrolled attempts become passed/failed)."""
    hyp = {h["course_id"]: h for h in hypothetical}
    rows = []
    seen = set()
    for r in records:
        h = hyp.get(r.get("course_id"))
        if h and r.get("status") in ("planned", "enrolled", "incomplete") and r.get("course_id") not in seen:
            row = row_of(h["letter"], letters)
            if row is None:
                raise GradeError(f"unknown letter {h['letter']!r}")
            rows.append({**r, "letter": row["letter"], "status": "passed" if row.get("passing", True) else "failed"})
            seen.add(r.get("course_id"))
        else:
            rows.append(r)
    for cid, h in hyp.items():
        if cid not in seen and not any(r.get("course_id") == cid for r in records):
            raise GradeError(f"course {cid} has no planned/enrolled attempt to simulate")
    before = gpa(records, letters, **kw)
    after = gpa(rows, letters, **kw)
    return {"before": before["cgpa"], "after": after["cgpa"], "after_detail": after, "label": "scenario"}
