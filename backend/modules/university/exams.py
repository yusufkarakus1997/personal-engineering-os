"""Exam study planner (V1.1): days left, weak topics, daily goals.
Deterministic; every suggestion carries the reasons it was made."""
from __future__ import annotations

import datetime as dt

STATUS_GAP = {"not_started": 1.0, "learning": 0.7, "review": 0.4, "confident": 0.0}
STATUS_TR = {"not_started": "başlanmadı", "learning": "öğreniliyor", "review": "tekrar", "confident": "emin"}
KIND_TR = {"midterm": "Vize", "final": "Final", "makeup": "Bütünleme", "quiz": "Quiz", "project": "Proje", "homework": "Ödev",
           "lab": "Lab", "other": "Sınav"}


def readiness(topics: list[dict]) -> dict:
    total = sum(float(t.get("weight") or 1) for t in topics)
    if not total:
        return {"topics": 0, "readiness": None, "gap": 0.0}
    gap = sum(float(t.get("weight") or 1) * STATUS_GAP.get(t.get("status"), 1.0) for t in topics)
    return {"topics": len(topics), "readiness": round(1 - gap / total, 3), "gap": gap / total,
            "confident": sum(1 for t in topics if t.get("status") == "confident")}


def plan(exams: list[dict], topics: list[dict], courses: dict[int, dict], today: dt.date, *, days: int = 14,
         daily_minutes: int = 120, signals: dict[int, dict] | None = None, block: int = 15) -> dict:
    """Allocate daily study minutes to upcoming exams.
    score(exam, day) = importance × gap × (1 / days until the exam), with importance from the exam weight
    (default 20 %) and a boost for due flashcards / wrong quiz answers of linked lessons."""
    signals = signals or {}
    upcoming = []
    for e in exams:
        if not e.get("date") or e.get("score") is not None:
            continue
        d = dt.date.fromisoformat(e["date"])
        if d < today:
            continue
        ts = [t for t in topics if t["course_id"] == e["course_id"]]
        if e.get("topics"):
            names = {x.lower() for x in e["topics"]}
            sel = [t for t in ts if t["title"].lower() in names]
            ts = sel or ts
        r = readiness(ts)
        sig = signals.get(e["course_id"], {})
        upcoming.append({"exam": e, "date": d, "days_left": (d - today).days, "topics": ts, "readiness": r, "signals": sig,
                         "course": courses.get(e["course_id"], {})})
    upcoming.sort(key=lambda x: x["date"])
    schedule = []
    for i in range(days):
        day = today + dt.timedelta(days=i)
        cands = []
        for u in upcoming:
            until = (u["date"] - day).days
            if until < 0:
                continue
            gap = u["readiness"]["gap"] if u["readiness"]["topics"] else 0.5
            importance = (float(u["exam"].get("weight") or 20) / 100)
            boost = 1 + 0.05 * min(10, u["signals"].get("due_cards", 0)) + 0.05 * min(10, u["signals"].get("wrong_answers", 0))
            score = importance * max(gap, 0.1) * boost / (until + 1)
            cands.append((score, until, u))
        total = sum(s for s, _, _ in cands)
        items = []
        if total > 0:
            remaining = daily_minutes
            for score, until, u in sorted(cands, key=lambda x: -x[0]):
                mins = int(round(daily_minutes * score / total / block)) * block
                mins = min(mins, remaining)
                if mins < block:
                    continue
                remaining -= mins
                weak = sorted([t for t in u["topics"] if t.get("status") != "confident"],
                              key=lambda t: (-STATUS_GAP.get(t.get("status"), 1), -float(t.get("weight") or 1)))[:3]
                reasons = [f"{KIND_TR.get(u['exam'].get('kind'), 'Sınav')} {u['date'].isoformat()}: {until} gün kaldı"
                           if until else "Sınav bugün: kısa tekrar"]
                if u["readiness"]["topics"]:
                    reasons.append(f"hazırlık %{round((u['readiness']['readiness'] or 0) * 100)} "
                                   f"({u['readiness']['confident']}/{u['readiness']['topics']} konu 'emin')")
                else:
                    reasons.append("bu ders için konu girilmemiş (hazırlık bilinmiyor)")
                if u["exam"].get("weight"):
                    reasons.append(f"ağırlık %{u['exam']['weight']:g}")
                if u["signals"].get("due_cards"):
                    reasons.append(f"{u['signals']['due_cards']} kart tekrar bekliyor")
                if u["signals"].get("wrong_answers"):
                    reasons.append(f"{u['signals']['wrong_answers']} yanlış quiz cevabı")
                items.append({"exam_id": u["exam"]["id"], "course_id": u["exam"]["course_id"],
                              "course": u["course"].get("code") or u["course"].get("title"), "exam": u["exam"]["title"],
                              "minutes": mins, "topics": [{"id": t["id"], "title": t["title"], "status": STATUS_TR.get(t.get("status"))}
                                                          for t in weak], "reasons": reasons})
        schedule.append({"date": day.isoformat(), "items": items, "minutes": sum(x["minutes"] for x in items)})
    summary = [{"exam_id": u["exam"]["id"], "title": u["exam"]["title"], "course": u["course"].get("code"),
                "kind": u["exam"].get("kind"), "date": u["date"].isoformat(), "days_left": u["days_left"],
                "readiness": u["readiness"]["readiness"], "topics": u["readiness"]["topics"],
                "weak_topics": [t["title"] for t in u["topics"] if t.get("status") in ("not_started", "learning")][:8],
                **{k: v for k, v in u["signals"].items() if k in ("due_cards", "wrong_answers")}} for u in upcoming]
    return {"today": today.isoformat(), "daily_minutes": daily_minutes, "upcoming": summary, "schedule": schedule,
            "method": "puan = önem (sınav ağırlığı) × eksik konu oranı × (1 + kart/yanlış etkisi) / (kalan gün + 1); "
                      "dakikalar puanla orantılı, 15 dk bloklar."}


def history(sessions: list[dict], courses: dict[int, dict]) -> dict:
    by_course: dict[int, dict] = {}
    by_week: dict[str, int] = {}
    for s in sessions:
        c = by_course.setdefault(s["course_id"], {"course": courses.get(s["course_id"], {}).get("code"), "minutes": 0,
                                                  "sessions": 0, "self": 0, "ai_assisted": 0})
        c["minutes"] += s["minutes"]
        c["sessions"] += 1
        c["ai_assisted" if s.get("mode") == "ai_assisted" else "self"] += s["minutes"]
        d = dt.date.fromisoformat(s["date"])
        wk = f"{d.isocalendar().year}-W{d.isocalendar().week:02d}"
        by_week[wk] = by_week.get(wk, 0) + s["minutes"]
    return {"by_course": sorted(by_course.values(), key=lambda x: -x["minutes"]),
            "by_week": [{"week": k, "minutes": v} for k, v in sorted(by_week.items())]}
