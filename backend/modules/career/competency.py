"""Competency evidence (V1.9). Deterministic, transparent formula; every point links to a record.
The score is an EVIDENCE ESTIMATE, not an engineering qualification or certification."""
from __future__ import annotations

import re

COMPETENCIES = {
    "robotics": ("Robotik", ["robot", "robotics", "robotik", "kinematik", "kinematics", "odometry", "odometri", "mobile", "manipulator", "diff", "ackermann", "pure pursuit"]),
    "ros2": ("ROS 2", ["ros", "ros2", "ros 2", "rclpy", "rclcpp", "nav2", "gazebo", "launch", "tf2", "colcon", "moveit"]),
    "cpp": ("C++", ["c++", "cpp", "rclcpp", "stl", "cmake"]),
    "python": ("Python", ["python", "numpy", "rclpy", "pandas", "pytest"]),
    "embedded": ("Embedded systems", ["embedded", "gömülü", "microcontroller", "mikrodenetleyici", "stm32", "arduino", "esp32", "freertos", "uart", "i2c", "spi", "can bus", "canbus", "can-bus", "pwm", "firmware"]),
    "linux": ("Linux", ["linux", "ubuntu", "bash", "systemd", "kernel", "shell"]),
    "math": ("Matematik", ["math", "matematik", "lineer cebir", "linear algebra", "calculus", "kalkülüs", "diferansiyel", "differential", "olasılık", "probability", "istatistik", "statistics", "integral", "türev", "laplace", "fourier"]),
    "control": ("Kontrol teorisi", ["control", "kontrol", "pid", "transfer", "bode", "nyquist", "state-space", "durum uzayı", "lqr", "mpc", "stability", "kararlılık"]),
    "vision": ("Computer vision", ["vision", "görü", "opencv", "camera", "kamera", "image", "görüntü", "detection", "segmentation", "yolo", "calibration", "kalibrasyon"]),
    "slam": ("SLAM", ["slam", "mapping", "haritalama", "occupancy", "localization", "lokalizasyon", "frontier", "lidar"]),
    "fusion": ("Sensor fusion", ["fusion", "füzyon", "kalman", "ekf", "ukf", "imu", "gps", "sensor fusion", "sensör füzyonu", "particle filter"]),
    "system_design": ("System design", ["architecture", "mimari", "system design", "sistem tasarımı", "requirements", "gereksinim", "interface", "arayüz"]),
    "testing": ("Testing", ["test", "testing", "pytest", "gtest", "unit test", "integration", "ci", "verification", "doğrulama"]),
    "safety": ("Safety engineering", ["safety", "güvenlik", "fmea", "hazard", "tehlike", "risk", "emniyet", "iso 13849", "iec 61508"]),
}
EXTRA_SKILLS = ["docker", "git", "cuda", "pytorch", "tensorflow", "opencv", "nav2", "moveit", "gazebo", "isaac", "matlab", "simulink", "solidworks",
                "kicad", "altium", "stm32", "freertos", "zephyr", "can bus", "ethercat", "modbus", "mqtt", "grpc", "react", "typescript", "rust", "go",
                "kubernetes", "aws", "azure", "pcl", "eigen", "ceres", "g2o", "orb-slam", "cartographer", "rtabmap", "yolo", "jetson", "raspberry pi"]
RUBRIC_MAP = {"math": "math", "algorithm": "python", "architecture": "system_design", "code_reading": "python", "debugging": "testing",
              "control": "control", "kinematics": "robotics", "power": "embedded", "sensors": "fusion", "safety": "safety",
              "experiment": "testing", "reporting": "system_design"}
HARNESS_MAP = {"odometry": "robotics", "pid": "control", "pure_pursuit": "robotics", "astar": "robotics", "ekf": "fusion", "ik_2link": "robotics"}
CAPS = {"learning": 15, "quiz": 15, "independent": 25, "applied": 20, "simulation": 10, "projects": 20}
WEIGHTS = {"learning": 1.5, "quiz": 0.5, "independent": 5, "applied": 5, "simulation": 2, "projects": 5}
NOTE = ("Kanıt puanı bir tahmindir: kayıtlı çalışmalarınızdan şeffaf bir formülle hesaplanır (izleme süresi sayılmaz). "
        "Mühendislik yeterliliği, diploma ya da sertifika değildir.")


def matches(text: str, comp: str) -> bool:
    t = f" {str(text or '').lower()} "
    # word-bounded, but a version number may follow (C++17, python3, ros2)
    return any(re.search(rf"(?<![\w+]){re.escape(k)}(?![A-Za-z_+])", t) for k in COMPETENCIES[comp][1])


def collect(ctx) -> dict:
    """Evidence items per competency from every module (read-only)."""
    ev: dict[str, dict[str, list]] = {c: {k: [] for k in (*CAPS, "assisted", "self")} for c in COMPETENCIES}
    e = ctx.entities
    has = lambda m, k: (m, k) in e.specs  # noqa: E731
    lib = ctx.library
    if lib is not None:
        try:
            lessons = lib.lessons()
            notes_done = {l["id"] for l in lessons if l.get("notes_status") == "done"}
            for l in lessons:
                for c in COMPETENCIES:
                    if matches(l.get("title"), c) and l["id"] in notes_done:
                        ev[c]["learning"].append({"kind": "lesson", "id": l["id"], "title": l.get("title")})
        except Exception:  # noqa: BLE001
            pass
        try:
            for c in COMPETENCIES:
                for l in [x for x in ev[c]["learning"]]:
                    answers = lib.quiz_answers(l["id"])
                    correct = sum(1 for a in answers if a.get("correct"))
                    if correct:
                        ev[c]["quiz"].extend({"kind": "quiz", "id": l["id"], "title": f"{l['title']} quiz"} for _ in range(int(correct)))
        except Exception:  # noqa: BLE001
            pass
    if has("mathlab", "attempt"):
        probs = {p["id"]: p for p in e.list("mathlab", "problem", limit=10000)}
        for a in e.list("mathlab", "attempt", limit=10000):
            if not a.get("correct"):
                continue
            topic = (probs.get(a.get("problem_id")) or {}).get("topic", "")
            comps = [c for c in COMPETENCIES if matches(f"{topic} {a['title']}", c)] or ["math"]
            for c in comps:
                ev[c]["independent" if a["mode"] == "independent" else "assisted"].append({"kind": "math_attempt", "id": a["id"], "title": a["title"]})
    if has("mentor", "evaluation"):
        for x in e.list("mentor", "evaluation", limit=10000):
            c = RUBRIC_MAP.get(x["rubric"])
            if not c or not (x.get("correct") or (x.get("total") or 0) >= 60):
                continue
            ev[c]["independent" if x.get("independent") else "assisted"].append({"kind": "mentor", "id": x["id"], "title": x["title"],
                                                                                 "evaluator": x["evaluator"]})
    if has("robotics", "run"):
        for r in e.list("robotics", "run", limit=10000):
            if r["kind"] == "exercise" and r.get("passed"):
                c = HARNESS_MAP.get(r.get("task"), "robotics")
                ev[c]["assisted" if r.get("ai_assisted") else "applied"].append({"kind": "exercise", "id": r["id"], "title": r["title"]})
                if r.get("task") in ("ekf", "pure_pursuit", "pid"):
                    ev["python"]["assisted" if r.get("ai_assisted") else "applied"].append({"kind": "exercise", "id": r["id"], "title": r["title"]})
            elif r["kind"] in ("sim", "ros_run", "gazebo") and r.get("passed") is not False:
                for c in COMPETENCIES:
                    if matches(f"{r['title']} {r.get('task', '')}", c) or (r["kind"] != "sim" and c == "ros2"):
                        ev[c]["simulation"].append({"kind": r["kind"], "id": r["id"], "title": r["title"]})
    if has("projects", "project"):
        for p in e.list("projects", "project", limit=1000):
            text = f"{p['title']} {p.get('description', '')} {' '.join(p.get('tags') or [])} {p.get('kind', '')}"
            results = e.list("projects", "result", filters={"project_id": p["id"]}, limit=5000)
            passing = sum(1 for x in results if x["result"] == "pass")
            for c in COMPETENCIES:
                if matches(text, c):
                    ev[c]["projects"].append({"kind": "project", "id": p["id"], "title": p["title"], "passing_tests": passing})
    if has("career", "selfassessment"):
        for s in e.list("career", "selfassessment", limit=1000):
            if s["competency"] in ev:
                ev[s["competency"]]["self"].append({"kind": "self", "id": s["id"], "level": s["level"], "title": s["title"]})
    return ev


def score(ev: dict) -> dict:
    out = {}
    for c, (label, _) in COMPETENCIES.items():
        parts = {}
        for k, cap in CAPS.items():
            n = len(ev[c][k])
            pts = min(cap, n * WEIGHTS[k])
            if k == "projects":  # projects with passing tests count double (capped)
                pts = min(cap, sum(WEIGHTS[k] * (2 if x.get("passing_tests") else 1) for x in ev[c][k]))
            parts[k] = {"count": n, "points": round(pts, 1), "cap": cap}
        total = round(min(100.0, sum(p["points"] for p in parts.values())), 1)
        self_lv = [x["level"] for x in ev[c]["self"]]
        out[c] = {"label": label, "evidence_score": total, "parts": parts, "assisted_count": len(ev[c]["assisted"]),
                  "self_level": max(self_lv) if self_lv else None,
                  "band": "güçlü kanıt" if total >= 60 else "orta kanıt" if total >= 25 else "zayıf/az kanıt" if total > 0 else "kanıt yok"}
    return out


def posting_requirements(text: str) -> dict:
    t = str(text or "")
    comps = [c for c in COMPETENCIES if matches(t, c)]
    low = f" {t.lower()} "
    extra = [s for s in EXTRA_SKILLS if re.search(rf"(?<![\w+]){re.escape(s)}(?![\w+])", low)]
    return {"competencies": comps, "skills": extra}
