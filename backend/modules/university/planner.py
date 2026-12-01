"""Graduation planner (V1.1): prerequisite graph, missing requirements and
term-by-term plans. Pure and deterministic; every result is a SCENARIO
(the user's data and rules, not an official decision)."""
from __future__ import annotations

from dataclasses import dataclass

SEASON_TR = {"fall": "Güz", "spring": "Bahar", "summer": "Yaz"}
DAY_ORDER = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def norm(code: str) -> str:
    return " ".join(str(code or "").upper().split()).replace(" ", "")


def term_label(year: int, season: str) -> str:
    return f"{year}-{year + 1} {SEASON_TR.get(season, season)}"


# ------------------------------------------------------------------- graph
def prereq_graph(courses: list[dict]) -> dict:
    by = {norm(c["code"]): c for c in courses}
    edges, unknown = [], []
    for c in courses:
        for kind in ("prerequisites", "corequisites"):
            for p in c.get(kind) or []:
                p = norm(p)
                if p not in by:
                    unknown.append({"course": c["code"], "missing": p, "kind": kind})
                    continue
                edges.append({"from": p, "to": norm(c["code"]), "kind": "prerequisite" if kind == "prerequisites" else "corequisite"})
    pre_edges = [(e["from"], e["to"]) for e in edges if e["kind"] == "prerequisite"]
    cycles = find_cycles(list(by), pre_edges)
    in_cycle = {n for cyc in cycles for n in cyc}
    level = {}

    def depth(n, stack=()):
        if n in level:
            return level[n]
        if n in in_cycle or n in stack:
            return 0
        ps = [a for a, b in pre_edges if b == n]
        level[n] = 0 if not ps else 1 + max(depth(p, (*stack, n)) for p in ps)
        return level[n]
    for n in by:
        depth(n)
    nodes = [{"code": n, "title": by[n].get("title"), "ects": by[n].get("ects"), "level": level.get(n, 0),
              "in_cycle": n in in_cycle, "id": by[n].get("id")} for n in by]
    return {"nodes": nodes, "edges": edges, "cycles": cycles, "unknown": unknown}


def find_cycles(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    """Strongly connected components with more than one node (or a self-loop), Tarjan."""
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, [])
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]

    def strong(v):  # iterative-safe enough for course catalogs (hundreds of nodes)
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in adj[v]:
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or (v, v) in edges:
                out.append(sorted(comp))
    for v in list(adj):
        if v not in index:
            strong(v)
    return out


# ---------------------------------------------------------------- missing
def missing(program: dict, courses: list[dict], passed_ids: set[int], requirements: list[dict], earned: dict,
            cgpa: float | None) -> dict:
    by_code = {norm(c["code"]): c for c in courses}
    passed_codes = {norm(c["code"]) for c in courses if c["id"] in passed_ids}
    items = []
    reqs = list(requirements)
    if program.get("total_ects_required") and not any(r["kind"] == "total_ects" for r in reqs):
        reqs.append({"title": "Toplam AKTS (program kaydı)", "kind": "total_ects", "min_ects": program["total_ects_required"],
                     "source": "program"})
    if program.get("min_cgpa") is not None and not any(r["kind"] == "min_cgpa" for r in reqs):
        reqs.append({"title": "En düşük GNO (program kaydı)", "kind": "min_cgpa", "min_value": program["min_cgpa"],
                     "source": "program"})
    for r in reqs:
        kind = r["kind"]
        item = {"title": r.get("title"), "kind": kind, "source": r.get("source") or "", "has_source": bool(r.get("source"))}
        if kind == "required_courses":
            need = [norm(c) for c in r.get("codes") or []]
            miss = [c for c in need if c not in passed_codes]
            item.update(satisfied=not miss, have=len(need) - len(miss), need=len(need), missing=miss,
                        not_in_catalog=[c for c in miss if c not in by_code])
        elif kind in ("elective_group", "category_ects"):
            if kind == "elective_group":
                pool = [c for c in courses if (c.get("elective_group") or "") == (r.get("group") or "")]
            else:
                pool = [c for c in courses if c.get("category") == r.get("category")]
            done = [c for c in pool if c["id"] in passed_ids]
            ects = sum(float(c.get("ects") or 0) for c in done)
            ok = True
            if r.get("min_ects") is not None:
                ok &= ects >= float(r["min_ects"])
            if r.get("min_count") is not None:
                ok &= len(done) >= int(r["min_count"])
            if r.get("min_credits") is not None:
                ok &= sum(float(c.get("credits") or 0) for c in done) >= float(r["min_credits"])
            item.update(satisfied=ok, have_ects=ects, have_count=len(done), need_ects=r.get("min_ects"),
                        need_count=r.get("min_count"), options=[c["code"] for c in pool if c["id"] not in passed_ids])
        elif kind == "total_ects":
            need = float(r.get("min_ects") or 0)
            item.update(satisfied=earned["ects"] >= need, have=earned["ects"], need=need, remaining=max(0.0, need - earned["ects"]))
        elif kind == "total_credits":
            need = float(r.get("min_credits") or 0)
            item.update(satisfied=earned["credits"] >= need, have=earned["credits"], need=need,
                        remaining=max(0.0, need - earned["credits"]))
        elif kind == "min_cgpa":
            need = float(r.get("min_value") or 0)
            item.update(satisfied=cgpa is not None and cgpa >= need, have=cgpa, need=need)
        items.append(item)
    return {"items": items, "all_satisfied": bool(items) and all(i.get("satisfied") for i in items),
            "label": "Kendi girdiğiniz koşullara göre hesaplandı; resmi mezuniyet onayı değildir."}


# -------------------------------------------------------------------- plan
def _overlap(a: dict, b: dict) -> bool:
    return a["day"] == b["day"] and a["start"] < b["end"] and b["start"] < a["end"]


def slot_conflicts(courses: list[dict]) -> list[dict]:
    out = []
    for i, a in enumerate(courses):
        for b in courses[i + 1:]:
            for sa in a.get("slots") or []:
                for sb in b.get("slots") or []:
                    if _overlap(sa, sb):
                        out.append({"a": a["code"], "b": b["code"], "day": sa["day"],
                                    "a_time": f"{sa['start']}-{sa['end']}", "b_time": f"{sb['start']}-{sb['end']}"})
    return out


@dataclass
class PlanParams:
    start_year: int
    start_season: str = "fall"
    credit_limit: float = 30
    allow_summer: bool = False
    summer_limit: float = 15
    max_terms: int = 16
    weight: str = "ects"
    term_limits: dict | None = None  # "2026-fall" -> limit


def _seasons(start_year: int, start_season: str, allow_summer: bool):
    order = ["fall", "spring", "summer"] if allow_summer else ["fall", "spring"]
    year, i = start_year, order.index(start_season) if start_season in order else 0
    while True:
        yield year, order[i]
        i += 1
        if i == len(order):
            i, year = 0, year + 1


def plan(courses: list[dict], done_ids: set[int], take_ids: set[int], p: PlanParams) -> dict:
    """Greedy list scheduling: longest dependency chain first; respects
    prerequisites (passed in an EARLIER term), corequisites (same term or
    earlier), offered seasons, credit limits and time-slot conflicts."""
    by_code = {norm(c["code"]): c for c in courses}
    done = {norm(c["code"]) for c in courses if c["id"] in done_ids}
    todo = {norm(c["code"]): c for c in courses if c["id"] in take_ids and c["id"] not in done_ids}
    graph = prereq_graph(courses)
    cyc = {n for cy in graph["cycles"] for n in cy}
    unscheduled = []
    for code in list(todo):
        c = todo[code]
        miss = [norm(x) for x in c.get("prerequisites") or [] if norm(x) not in by_code]
        if code in cyc:
            unscheduled.append({"code": code, "reason": "Ön koşul döngüsünde (katalog verisini düzeltin)"})
            todo.pop(code)
        elif miss:
            unscheduled.append({"code": code, "reason": f"Ön koşul katalogda yok: {', '.join(miss)}"})
            todo.pop(code)
        elif not (c.get("offered_in") or []):
            unscheduled.append({"code": code, "reason": "Hiçbir dönemde açılmıyor (offered_in boş)"})
            todo.pop(code)
    # priority: number of courses that (transitively) depend on this one
    dependents: dict[str, set[str]] = {n: set() for n in by_code}
    pre = {n: {norm(x) for x in by_code[n].get("prerequisites") or [] if norm(x) in by_code} for n in by_code}

    def collect(n, acc, stack=()):
        for m, ps in pre.items():
            if n in ps and m not in acc and m not in stack:
                acc.add(m)
                collect(m, acc, (*stack, n))
        return acc
    for n in by_code:
        if n not in cyc:
            dependents[n] = collect(n, set())

    def prio(code):
        c = todo[code]
        return (-len(dependents.get(code, ())), c.get("suggested_term") or 99, code)

    def w(c):
        return float(c.get(p.weight) or 0)

    terms = []
    idle_regular = 0
    gen = _seasons(p.start_year, p.start_season, p.allow_summer)
    while todo and len(terms) < p.max_terms:
        year, season = next(gen)
        key = f"{year}-{season}"
        limit = (p.term_limits or {}).get(key, p.summer_limit if season == "summer" else p.credit_limit)
        chosen: list[dict] = []
        load = 0.0
        progress = True
        while progress:
            progress = False
            for code in sorted(todo, key=prio):
                c = todo[code]
                if any(x is c for x in chosen):
                    continue
                if season not in (c.get("offered_in") or []):
                    continue
                if not all(norm(x) in done for x in c.get("prerequisites") or []):
                    continue
                chosen_codes = {norm(x["code"]) for x in chosen}
                if not all(norm(x) in done or norm(x) in chosen_codes for x in c.get("corequisites") or []):
                    continue
                if load + w(c) > limit + 1e-9:
                    continue
                if slot_conflicts(chosen + [c]):
                    continue
                chosen.append(c)
                load += w(c)
                progress = True
        terms.append({"year": year, "season": season, "label": term_label(year, season), "limit": limit,
                      "load": load, "courses": [{"id": c["id"], "code": c["code"], "title": c["title"], "ects": c.get("ects"),
                                                 "credits": c.get("credits")} for c in chosen]})
        for c in chosen:
            done.add(norm(c["code"]))
            todo.pop(norm(c["code"]), None)
        if season != "summer":
            idle_regular = 0 if chosen else idle_regular + 1
            if idle_regular >= 3:  # nothing schedulable any more
                break
    for code, c in sorted(todo.items()):
        lim_one = w(c) > max(p.credit_limit, p.summer_limit if p.allow_summer else 0)
        reason = ("Tek başına dönem kredi sınırını aşıyor" if lim_one else
                  "Ön koşullar plan süresinde tamamlanamadı" if any(norm(x) not in done for x in c.get("prerequisites") or [])
                  else "Açıldığı dönemlere/kredi sınırına sığmadı (plan dönem sınırı)")
        unscheduled.append({"code": code, "reason": reason})
    while terms and not terms[-1]["courses"]:
        terms.pop()
    last = terms[-1] if terms else None
    return {"terms": terms, "unscheduled": unscheduled, "terms_used": len(terms),
            "regular_terms_used": sum(1 for t in terms if t["season"] != "summer"),
            "graduation_term": last["label"] if last and not unscheduled else None,
            "complete": not unscheduled, "label": "scenario"}


def years_between(start_year: int, start_season: str, end_year: int, end_season: str) -> float:
    """Academic years from the start of (start term) to the end of (end term), regular terms = 0.5 year."""
    s = start_year * 2 + (0 if start_season == "fall" else 1)
    e = end_year * 2 + (0 if end_season == "fall" else 1)  # summer counts with its academic year's spring
    return (e - s + 1) / 2


def compare_scenarios(courses, done_ids, take_ids, base: PlanParams, variants: dict[str, dict]) -> list[dict]:
    out = []
    for name, changes in {"Temel plan": {}, **variants}.items():
        params = PlanParams(**{**base.__dict__, **changes})
        res = plan(courses, done_ids, take_ids, params)
        out.append({"name": name, "params": {k: v for k, v in params.__dict__.items() if k != "term_limits"},
                    "terms_used": res["terms_used"], "graduation_term": res["graduation_term"],
                    "unscheduled": len(res["unscheduled"]), "max_load": max((t["load"] for t in res["terms"]), default=0),
                    "plan": res})
    return out
