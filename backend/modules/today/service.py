"""Daily engineering workflow (V2.0): explainable suggestions, daily tasks, reports, notifications.
Everything here is deterministic; every suggestion lists the data that produced it."""
from __future__ import annotations

import datetime as dt
import time

from ...core.entities import EntityError

M = "today"
DEFAULT_WEIGHTS = {"exam": 1.0, "review": 0.8, "milestone": 0.9, "risk": 0.7, "debt": 0.3, "career": 0.4, "concept": 0.4, "practice": 0.3}
CAT_TR = {"exam": "Sınav hazırlığı", "review": "Tekrar (FSRS)", "milestone": "Proje kilometre taşı", "risk": "Risk azaltımı",
          "debt": "Teknik borç", "career": "Yetkinlik açığı", "concept": "Kavram çalışması", "practice": "Bağımsız problem çözme"}


def _today(tz_offset_min: int) -> dt.date:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=tz_offset_min)).date()


class TodayService:
    def __init__(self, ctx):
        self.ctx = ctx

    @property
    def e(self):
        return self.ctx.entities

    def has(self, module: str, kind: str) -> bool:
        return (module, kind) in self.e.specs

    def settings(self) -> dict:
        cfg = self.ctx.config.get(M, "settings", {}) or {}
        return {"weights": {**DEFAULT_WEIGHTS, **(cfg.get("weights") or {})}, "available_minutes": int(cfg.get("available_minutes", 180))}

    def set_settings(self, weights: dict | None, minutes: int | None) -> dict:
        cur = self.settings()
        if weights:
            for k, v in weights.items():
                if k not in DEFAULT_WEIGHTS or not isinstance(v, (int, float)) or not 0 <= v <= 5:
                    raise EntityError("invalid_weight", f"ağırlık {k}: 0..5 arası olmalı")
                cur["weights"][k] = float(v)
        if minutes is not None:
            if not 0 <= minutes <= 1440:
                raise EntityError("invalid_minutes", "0..1440 dakika")
            cur["available_minutes"] = int(minutes)
        self.ctx.config.set(M, "settings", cur)
        return cur

    # ---------------------------------------------------------- suggestions
    def suggestions(self, tz_offset_min: int = 0) -> dict:
        today = _today(tz_offset_min)
        st = self.settings()
        w = st["weights"]
        out: list[dict] = []
        if self.has("university", "exam") and "university" in self.ctx.services:
            plan = self.ctx.services["university"].exam_plan(3, max(30, st["available_minutes"]), tz_offset_min)
            for it in (plan["schedule"][0]["items"] if plan["schedule"] else []):
                days = next((u["days_left"] for u in plan["upcoming"] if u["exam_id"] == it["exam_id"]), 30)
                out.append({"key": f"exam:{it['exam_id']}:{today}", "category": "exam", "module": "university", "ref": f"exam:{it['exam_id']}",
                            "title": f"{it['course']} · {it['exam']}: " + (", ".join(t["title"] for t in it["topics"]) or "genel tekrar"),
                            "minutes": it["minutes"], "urgency": 1 / (days + 1) * 3 + 0.5, "reasons": it["reasons"], "link": "#/exams",
                            "days": days})
        study = getattr(self.ctx.app_state, "study", None)
        if study is not None:
            try:
                p = study.plan(tz_offset_min)
                n = (p.get("due_now") or 0) + (p.get("later_today") or 0)
                if n:
                    out.append({"key": f"review:{today}", "category": "review", "module": "education", "ref": "cards", "title": f"Kart tekrarı: {n} kart",
                                "minutes": min(60, max(5, round(n * 0.5))), "urgency": 1.0 + min(1.0, n / 50),
                                "reasons": [f"FSRS: {p.get('due_now', 0)} kart şimdi, {p.get('later_today', 0)} kart bugün içinde vadeli"], "link": "#/review"})
            except Exception:  # noqa: BLE001
                pass
        if self.has("projects", "milestone"):
            projects = {p["id"]: p for p in self.e.list("projects", "project", limit=500)}
            for m in self.e.list("projects", "milestone", limit=5000):
                if m["status"] == "done" or not m.get("due") or projects.get(m["project_id"], {}).get("status") not in ("active", None):
                    continue
                days = (dt.date.fromisoformat(m["due"]) - today).days
                if days <= 7:
                    pt = projects.get(m["project_id"], {}).get("title", "")
                    out.append({"key": f"milestone:{m['id']}:{today}", "category": "milestone", "module": "projects", "ref": f"milestone:{m['id']}",
                                "title": f"{pt}: {m['title']}", "minutes": 60, "urgency": 2.0 if days < 0 else 1 / (days + 1) * 2 + 0.3,
                                "reasons": [f"{'gecikti: ' + str(-days) + ' gün' if days < 0 else str(days) + ' gün kaldı'} (son tarih {m['due']})"],
                                "link": f"#/projects/{m['project_id']}/milestone"})
            for k in self.e.list("projects", "risk", limit=5000):
                score = k["likelihood"] * k["impact"]
                if k["status"] in ("open", "mitigating") and score >= 15:
                    out.append({"key": f"risk:{k['id']}:{today}", "category": "risk", "module": "projects", "ref": f"risk:{k['id']}",
                                "title": f"Risk azaltımı: {k['title']}", "minutes": 30, "urgency": score / 25,
                                "reasons": [f"olasılık {k['likelihood']} × etki {k['impact']} = {score} (yüksek)", "azaltım planı: " + (k.get("mitigation") or "yok")],
                                "link": f"#/projects/{k['project_id']}/risk"})
            for d in self.e.list("projects", "debt", limit=5000):
                if d["status"] != "done" and d["impact"] == "high":
                    out.append({"key": f"debt:{d['id']}:{today}", "category": "debt", "module": "projects", "ref": f"debt:{d['id']}",
                                "title": f"Teknik borç: {d['title']}", "minutes": 45 if d["effort"] != "large" else 90, "urgency": 0.6,
                                "reasons": [f"etki yüksek, efor {d['effort']}"], "link": f"#/projects/{d['project_id']}/debt"})
        if self.has("career", "posting"):
            posts = self.e.list("career", "posting", limit=1)
            if posts and (posts[0].get("result") or {}).get("plan"):
                gap = posts[0]["result"]["plan"][0]
                out.append({"key": f"career:{posts[0]['id']}:{today}", "category": "career", "module": "career", "ref": f"posting:{posts[0]['id']}",
                            "title": f"Yetkinlik: {gap['competency']} — {(gap['steps'] or ['plan'])[0]}", "minutes": 45, "urgency": 0.5,
                            "reasons": [f"'{posts[0]['title']}' ilanı için {gap['why']}"], "link": "#/career/posting"})
        if self.has("graph", "concept"):
            learning = [c for c in self.e.list("graph", "concept", limit=5000) if c.get("mastery") == "learning"][:2]
            for c in learning:
                out.append({"key": f"concept:{c['id']}:{today}", "category": "concept", "module": "graph", "ref": f"concept:{c['id']}",
                            "title": f"Kavram: {c['title']}", "minutes": 30, "urgency": 0.5, "reasons": ["durumu 'öğreniyorum'"], "link": f"#/graph/{c['id']}"})
        if self.has("mathlab", "attempt"):
            week_ago = time.time() - 7 * 86400
            recent = [a for a in self.e.list("mathlab", "attempt", limit=200) if a["created_at"] >= week_ago and a["mode"] == "independent"]
            if not recent:
                out.append({"key": f"practice:{today}", "category": "practice", "module": "mathlab", "ref": "practice", "title": "Bağımsız problem çözme (ipucusuz)",
                            "minutes": 30, "urgency": 0.4, "reasons": ["son 7 günde bağımsız matematik denemesi yok"], "link": "#/mentor/exam"})
        existing = {t.get("suggestion_key") for t in self.e.list(M, "task", limit=2000) if t.get("date") == today.isoformat()}
        for s in out:
            s["priority"] = round(w.get(s["category"], 0.5) * s["urgency"], 3)
            s["category_tr"] = CAT_TR[s["category"]]
            s["accepted"] = s["key"] in existing
        out.sort(key=lambda s: -s["priority"])
        budget, used = st["available_minutes"], 0
        for s in out:
            s["fits_today"] = used + s["minutes"] <= budget
            if s["fits_today"]:
                used += s["minutes"]
        return {"date": today.isoformat(), "available_minutes": budget, "planned_minutes": used, "suggestions": out, "weights": w,
                "method": "öncelik = kategori ağırlığı × aciliyet; süre bütçesine sığanlar sırayla seçilir. Ağırlıkları Ayarlar'dan değiştirebilirsiniz."}

    def accept(self, key: str, tz_offset_min: int, actor: str) -> dict:
        sug = next((s for s in self.suggestions(tz_offset_min)["suggestions"] if s["key"] == key), None)
        if sug is None:
            raise EntityError("not_found", "öneri bulunamadı (güncel değil olabilir)", status=404)
        if sug["accepted"]:
            raise EntityError("duplicate", "bu öneri bugün zaten göreve dönüştürüldü", status=409)
        return self.e.create(M, "task", {"title": sug["title"][:200], "date": _today(tz_offset_min).isoformat(), "category": sug["category"],
                                         "module": sug["module"], "ref": sug["ref"], "minutes_planned": sug["minutes"], "reason": "; ".join(sug["reasons"])[:1000],
                                         "source": "suggestion", "suggestion_key": key, "link": sug.get("link") or ""}, actor=actor)

    # -------------------------------------------------------------- reports
    def report(self, period: str, tz_offset_min: int = 0) -> dict:
        today = _today(tz_offset_min)
        if period == "day":
            start = today
        elif period == "week":
            start = today - dt.timedelta(days=today.weekday())
        elif period == "month":
            start = today.replace(day=1)
        else:
            raise EntityError("invalid_period", "day | week | month")
        tasks = [t for t in self.e.list(M, "task", limit=20000) if t.get("date") and start.isoformat() <= t["date"] <= today.isoformat()]
        by_status: dict = {}
        by_cat: dict = {}
        mins = {"planned": 0, "actual_user": 0, "actual_ai": 0}
        for t in tasks:
            by_status[t["status"]] = by_status.get(t["status"], 0) + 1
            c = by_cat.setdefault(t.get("category") or "user", {"tasks": 0, "done": 0, "minutes": 0})
            c["tasks"] += 1
            c["done"] += t["status"] == "done"
            c["minutes"] += t.get("minutes_actual") or 0
            mins["planned"] += t.get("minutes_planned") or 0
            mins["actual_ai" if t.get("work_by") == "ai" else "actual_user"] += t.get("minutes_actual") or 0
        t0 = dt.datetime(start.year, start.month, start.day, tzinfo=dt.timezone.utc).timestamp() - tz_offset_min * 60
        model_records, user_evidence = {}, {}
        for (mod, kind), spec in self.e.specs.items():
            n_model = self.ctx.db.scalar(f"SELECT COUNT(*) FROM {spec.table} WHERE provenance='model' AND created_at >= ?", (t0,)) or 0
            if n_model:
                model_records[f"{mod}/{kind}"] = n_model
        if self.has("mathlab", "attempt"):
            atts = [a for a in self.e.list("mathlab", "attempt", limit=5000) if a["created_at"] >= t0]
            user_evidence["bağımsız matematik denemesi"] = sum(1 for a in atts if a["mode"] == "independent")
            user_evidence["destekli matematik denemesi"] = sum(1 for a in atts if a["mode"] != "independent")
        if self.has("robotics", "run"):
            runs = [r for r in self.e.list("robotics", "run", limit=5000) if r["created_at"] >= t0 and r["kind"] == "exercise"]
            user_evidence["alıştırma (kendi kodu)"] = sum(1 for r in runs if not r.get("ai_assisted"))
            user_evidence["alıştırma (AI destekli)"] = sum(1 for r in runs if r.get("ai_assisted"))
        if self.has("university", "study"):
            ss = [s for s in self.e.list("university", "study", limit=5000) if s.get("date") and s["date"] >= start.isoformat()]
            user_evidence["çalışma dakikası (kendi)"] = sum(s["minutes"] for s in ss if s.get("mode") != "ai_assisted")
            user_evidence["çalışma dakikası (AI destekli)"] = sum(s["minutes"] for s in ss if s.get("mode") == "ai_assisted")
        llm = self.ctx.llm.stats if self.ctx.llm else {}
        return {"period": period, "from": start.isoformat(), "to": today.isoformat(), "tasks": len(tasks), "by_status": by_status, "by_category": by_cat,
                "minutes": mins, "user_work": user_evidence, "ai_work": {"model_generated_records": model_records,
                                                                         "llm_calls_since_backend_start": llm.get("calls", 0)},
                "note": "Kullanıcı işi (sizin tamamladığınız görevler, bağımsız denemeler, kendi kodunuz) ile yapay zekâ işi "
                        "(model tarafından üretilen kayıtlar ve AI destekli işaretlenen çalışmalar) ayrı sayılır."}

    # -------------------------------------------------------- notifications
    def notify(self, tz_offset_min: int = 0) -> int:
        today = _today(tz_offset_min).isoformat()
        sent = 0

        def once(key: str, title: str, body: str, level: str, link: str):
            nonlocal sent
            k = f"notified:{key}:{today}"
            if self.ctx.config.get(M, k):
                return
            self.ctx.notifications.add(M, title, body, level=level, link=link)
            self.ctx.config.set(M, k, True)
            sent += 1
        for s in self.suggestions(tz_offset_min)["suggestions"]:
            if s["category"] == "exam" and s.get("days", 99) <= 3:
                once(s["ref"], f"Yaklaşan sınav: {s['title'][:80]}", "; ".join(s["reasons"]), "warning", "#/exams")
            elif s["category"] == "milestone" and "gecikti" in s["reasons"][0]:
                once(s["ref"], f"Gecikmiş kilometre taşı: {s['title'][:80]}", s["reasons"][0], "warning", s["link"])
            elif s["category"] == "risk":
                once(s["ref"], f"Yüksek risk: {s['title'][:80]}", s["reasons"][0], "error", s["link"])
        return sent
