"""Project center API: /api/os/projects/... — dashboard computations are deterministic."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

from fastapi import APIRouter

from .spec import M

RISK_BANDS = [(15, "yüksek"), (8, "orta"), (0, "düşük")]


def _band(score: int) -> str:
    return next(lab for lim, lab in RISK_BANDS if score >= lim)


def router(ctx) -> APIRouter:
    r = APIRouter()

    def of(kind, pid):
        return ctx.entities.list(M, kind, filters={"project_id": pid}, limit=5000)

    @r.get("/{pid}/dashboard")
    async def dashboard(pid: int):
        proj = ctx.entities.get(M, "project", pid)
        today = dt.date.today().isoformat()
        reqs, tests, results = of("requirement", pid), of("test", pid), of("result", pid)
        tested_codes = {c for t in tests for c in t.get("requirement_codes") or []}
        latest: dict[str, dict] = {}
        for res in sorted(results, key=lambda x: (x.get("date") or "", x["id"])):
            latest[res.get("test_title") or ""] = res
        passed_tests = {t["title"] for t in tests if latest.get(t["title"], {}).get("result") == "pass"}
        verified_codes = {c for t in tests if t["title"] in passed_tests for c in t.get("requirement_codes") or []}
        req_rows = [{"code": q.get("code") or q["title"], "title": q["title"], "priority": q["priority"],
                     "has_test": (q.get("code") or q["title"]) in tested_codes, "verified_by_test": (q.get("code") or q["title"]) in verified_codes,
                     "sim_only": bool(q.get("code") in verified_codes and all(
                         latest.get(t["title"], {}).get("environment") == "simulation" for t in tests if q.get("code") in (t.get("requirement_codes") or [])))}
                    for q in reqs]
        risks = []
        heat = [[0] * 5 for _ in range(5)]
        for k in of("risk", pid):
            score = k["likelihood"] * k["impact"]
            if k["status"] in ("open", "mitigating"):
                heat[k["likelihood"] - 1][k["impact"] - 1] += 1
            risks.append({"id": k["id"], "title": k["title"], "score": score, "band": _band(score), "status": k["status"]})
        fmea = sorted([{"id": f["id"], "title": f["title"], "failure_mode": f["failure_mode"],
                        "rpn": f["severity"] * f["occurrence"] * f["detection"], "severity": f["severity"], "status": f["status"]}
                       for f in of("fmea", pid)], key=lambda x: -x["rpn"])
        bom = of("bom", pid)
        totals: dict[str, Decimal] = {}
        to_buy: dict[str, Decimal] = {}
        missing_cost = 0
        inv = {i["id"]: i for i in ctx.entities.list("hardware", "item", limit=100000)} if ("hardware", "item") in ctx.entities.specs else {}
        stock_issues = []
        for b in bom:
            if b.get("unit_cost") is None:
                missing_cost += 1
            else:
                cost = Decimal(str(b["unit_cost"])) * Decimal(str(b["qty"]))
                totals[b["currency"]] = totals.get(b["currency"], Decimal(0)) + cost
                if b["status"] in ("to_buy", "ordered"):
                    to_buy[b["currency"]] = to_buy.get(b["currency"], Decimal(0)) + cost
            if b.get("item_id") and b["status"] == "have":
                it = inv.get(b["item_id"])
                if it is None:
                    stock_issues.append(f"{b['title']}: envanterde kayıt yok")
                elif (it.get("quantity") or 0) < b["qty"]:
                    stock_issues.append(f"{b['title']}: envanterde {it.get('quantity')} adet, gereken {b['qty']:g}")
                elif it.get("status") == "broken":
                    stock_issues.append(f"{b['title']}: envanterde arızalı")
        ms = of("milestone", pid)
        overdue = [m["title"] for m in ms if m.get("due") and m["due"] < today and m["status"] not in ("done",)]
        prog = of("progress", pid)
        hours_self = sum(p.get("hours_self") or 0 for p in prog)
        hours_ai = sum(p.get("hours_ai_assisted") or 0 for p in prog)
        return {
            "project": proj,
            "requirements": {"total": len(reqs), "with_test": sum(x["has_test"] for x in req_rows),
                             "verified_by_test": sum(x["verified_by_test"] for x in req_rows), "rows": req_rows,
                             "note": "'Testle doğrulandı' yalnızca son sonucu 'pass' olan teste bağlı gereksinimler içindir; "
                                     "yalnızca simülasyonla doğrulananlar ayrıca işaretlenir (saha doğrulaması değildir)."},
            "tests": {"plans": len(tests), "results": len(results), "passing": len(passed_tests),
                      "failing": sorted(t for t, x in latest.items() if x.get("result") == "fail")},
            "risks": {"items": sorted(risks, key=lambda x: -x["score"]), "heatmap": heat, "open_high": sum(1 for x in risks if x["band"] == "yüksek" and x["status"] in ("open", "mitigating"))},
            "fmea": {"top": fmea[:10], "note": "RPN = şiddet × olasılık × tespit edilebilirlik; şiddet ≥ 9 olanlar RPN'den bağımsız ele alınmalıdır.",
                     "high_severity": [f["title"] for f in fmea if f["severity"] >= 9 and f["status"] == "open"]},
            "bom": {"lines": len(bom), "totals": {k: float(v) for k, v in totals.items()}, "to_buy": {k: float(v) for k, v in to_buy.items()},
                    "missing_cost": missing_cost, "stock_issues": stock_issues, "note": "Para birimleri ayrı toplanır; kur dönüşümü yapılmaz."},
            "milestones": {"total": len(ms), "done": sum(1 for m in ms if m["status"] == "done"), "overdue": overdue},
            "progress": {"weeks": len(prog), "hours_self": hours_self, "hours_ai_assisted": hours_ai,
                         "last": prog[0] if prog else None},
            "debt": {"open": sum(1 for d in of("debt", pid) if d["status"] != "done")},
            "decisions": {"accepted": sum(1 for d in of("decision", pid) if d["status"] == "accepted")},
            "safety_note": "Simülasyon ve hesap sonuçları donanım güvenlik sertifikası değildir.",
        }

    @r.get("/summary")
    async def summary():
        out = []
        for p in ctx.entities.list(M, "project", limit=500):
            ms = of("milestone", p["id"])
            nxt = sorted([m for m in ms if m["status"] != "done" and m.get("due")], key=lambda m: m["due"])
            out.append({"id": p["id"], "title": p["title"], "status": p["status"], "kind": p["kind"],
                        "next_milestone": nxt[0] if nxt else None,
                        "open_risks": sum(1 for k in of("risk", p["id"]) if k["status"] in ("open", "mitigating")),
                        "open_debt": sum(1 for d in of("debt", p["id"]) if d["status"] != "done")})
        return {"projects": out}

    return r
