"""Exercise harnesses (V1.3). Imported by backend/core/sandbox_usercode.py BEFORE the
user's code runs; each harness calls the user's function inside our simulation and
scores it against fixed acceptance criteria. Runs only in the one-shot sandbox."""
from __future__ import annotations

import math
import time

import numpy as np

from . import control, estimation, kinematics, planning, scenarios

# Warm up numpy's lazily imported parts now: after the sandbox's audit hook is armed,
# new imports of e.g. `threading` (used by numpy.random) are blocked.
np.random.default_rng(0).normal()
np.linalg.eigvalsh(np.linalg.inv(np.eye(2)))
np.percentile(np.arange(3.0), 50)


class UserError(Exception):
    pass


def _fn(ns: dict, name: str):
    f = ns.get(name)
    if not callable(f):
        raise UserError(f"`{name}` fonksiyonu tanımlı değil")
    return f


def _num(v, what):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise UserError(f"{what} sayı olmalı, gelen: {type(v).__name__}") from None
    if not math.isfinite(f):
        raise UserError(f"{what} sonlu bir sayı olmalı (NaN/inf geldi)")
    return f


def _crit(name, value, threshold, ok, unit=""):
    return {"name": name, "value": None if value is None or (isinstance(value, float) and not math.isfinite(value)) else
            (round(value, 6) if isinstance(value, float) else value), "threshold": threshold, "unit": unit, "passed": bool(ok)}


def _result(criteria, extra=None):
    passed = all(c["passed"] for c in criteria)
    return {"passed": passed, "score": round(100 * sum(c["passed"] for c in criteria) / max(1, len(criteria))),
            "criteria": criteria, **(extra or {})}


def _safe(run):
    def wrapper(ns, params):
        t0 = time.process_time()
        try:
            out = run(ns, params)
        except UserError as e:
            out = {"passed": False, "score": 0, "criteria": [], "error": str(e)}
        out["cpu_s"] = round(time.process_time() - t0, 4)
        return out
    return wrapper


# ------------------------------------------------------------ 1. odometry
ODO_CMDS = [(2.0, 0.5, 0.5), (3.0, 0.3, 0.6), (1.5, -0.3, 0.3), (3.0, 0.6, 0.4), (2.0, -0.4, -0.4)]


@_safe
def h_odometry(ns, params):
    f = _fn(ns, "odometry_step")
    L, dt = 0.4, 0.02
    ref = usr = (0.0, 0.0, 0.0)
    max_err = 0.0
    traj_ref, traj_usr = [], []
    for dur, vl, vr in ODO_CMDS:
        for _ in range(int(round(dur / dt))):
            ref = kinematics.diff_drive_step(*ref, vl, vr, L, dt)
            out = f(*usr, vl, vr, L, dt)
            if not isinstance(out, (tuple, list)) or len(out) != 3:
                raise UserError("odometry_step (x, y, theta) üçlüsü döndürmeli")
            usr = tuple(_num(v, "poz") for v in out)
            max_err = max(max_err, math.hypot(usr[0] - ref[0], usr[1] - ref[1]))
            traj_ref.append(ref[:2])
            traj_usr.append(usr[:2])
    final = math.hypot(usr[0] - ref[0], usr[1] - ref[1])
    head = abs(kinematics.wrap(usr[2] - ref[2]))
    crit = [_crit("son konum hatası", final, "≤ 0,05", final <= 0.05, "m"),
            _crit("en büyük konum hatası", max_err, "≤ 0,08", max_err <= 0.08, "m"),
            _crit("son yön hatası", head, "≤ 0,02", head <= 0.02, "rad")]
    s = max(1, len(traj_ref) // 150)
    return _result(crit, {"plot": {"reference": [list(p) for p in traj_ref[::s]], "yours": [list(p) for p in traj_usr[::s]]}})


# ------------------------------------------------------------------ 2. PID
@_safe
def h_pid(ns, params):
    f = _fn(ns, "pid_step")
    kp, ki, kd = (_num(ns.get(k, 0), k) for k in ("KP", "KI", "KD"))

    def ctrl(e, prev, integral, dt, kp_, ki_, kd_):
        out = f(e, prev, integral, dt, kp_, ki_, kd_)
        if not isinstance(out, (tuple, list)) or len(out) != 2:
            raise UserError("pid_step (u, integral) ikilisi döndürmeli")
        return _num(out[0], "u"), _num(out[1], "integral")
    r = control.pid_sim(kp, ki, kd, "second_order", 1.0, 0.01, 5.0, 10.0, {"wn": 4.0, "zeta": 0.3, "K": 1.0}, controller=ctrl)
    m = r["metrics"]
    st = m.get("settling_time_s")
    crit = [_crit("kararlı", m.get("stable"), "evet", bool(m.get("stable"))),
            _crit("aşma", m.get("overshoot_pct"), "≤ 10", m.get("stable") and m.get("overshoot_pct", 1e9) <= 10, "%"),
            _crit("yerleşme süresi (%2)", st, "≤ 2,5", st is not None and st <= 2.5, "s"),
            _crit("kalıcı hata", abs(m.get("steady_state_error", 1e9)), "≤ 0,02", abs(m.get("steady_state_error", 1e9)) <= 0.02)]
    return _result(crit, {"gains": [kp, ki, kd], "plot": {"t": r["t"], "y": r["y"]}})


# ------------------------------------------------------------- 3. pure pursuit
@_safe
def h_pure_pursuit(ns, params):
    f = _fn(ns, "pure_pursuit")
    crit, plots = [], {}
    for kind in ("s_curve", "lane_change"):
        plist = [tuple(p) for p in control.make_path(kind).tolist()]

        def ctrl(x, y, th, path, ld, v, _pl=plist):
            return _num(f(x, y, th, _pl, ld, v), "w")
        r = scenarios.run_trial(kind, "flat", v=0.8, lookahead=1.0, max_time=60, seed=0, controller=ctrl)
        m = r["metrics"]
        crit += [_crit(f"{kind}: hedefe ulaştı", m["reached_goal"], "evet", m["reached_goal"]),
                 _crit(f"{kind}: ortalama yanal hata", m["cte_mean_m"], "≤ 0,15", m["cte_mean_m"] <= 0.15, "m"),
                 _crit(f"{kind}: en büyük yanal hata", m["cte_max_m"], "≤ 0,5", m["cte_max_m"] <= 0.5, "m")]
        plots[kind] = {"reference": r["reference"], "yours": r["trajectory"]}
    return _result(crit, {"plot": plots})


# -------------------------------------------------------------------- 4. A*
def _maps():
    out = []
    for kind, seed, dens, w, h in (("rooms", 1, 0.2, 24, 16), ("random", 3, 0.25, 20, 14), ("maze", 2, 0.2, 26, 12)):
        g = planning.make_map(kind, w, h, seed, dens)
        s, gl = (h - 3, 2), (2, w - 3)
        planning.clear_cells(g, s, gl)
        out.append((kind, g, s, gl))
    g = planning.make_map("open", 12, 10)
    g[:, 6] = 1  # wall splits the map: unreachable goal
    out.append(("unreachable", g, (5, 2), (5, 9)))
    return out


@_safe
def h_astar(ns, params):
    f = _fn(ns, "plan")
    valid = optimal = 0
    unreachable_ok = False
    details = []
    for name, g, s, gl in _maps():
        rows = ["".join("#" if v else "." for v in row) for row in g]
        path = f(rows, s, gl)
        ref = planning.bfs_length(g, s, gl)
        if ref is None:
            unreachable_ok = path is None or (isinstance(path, (list, tuple)) and len(path) == 0)
            details.append({"map": name, "reference": None, "yours": None if not path else len(path) - 1})
            continue
        ok = isinstance(path, (list, tuple)) and len(path) >= 1
        if ok:
            try:
                cells = [(int(p[0]), int(p[1])) for p in path]
            except (TypeError, ValueError, IndexError):
                raise UserError("yol (satır, sütun) çiftlerinden oluşmalı") from None
            ok = cells[0] == tuple(s) and cells[-1] == tuple(gl)
            for a, b in zip(cells, cells[1:]):
                if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
                    ok = False
            for r, c in cells:
                if not (0 <= r < g.shape[0] and 0 <= c < g.shape[1]) or g[r, c]:
                    ok = False
        valid += ok
        optimal += ok and len(path) - 1 == ref
        details.append({"map": name, "reference": ref, "yours": len(path) - 1 if ok else None, "valid": ok})
    n = len(_maps()) - 1
    crit = [_crit("geçerli yol", valid, f"{n}/{n}", valid == n), _crit("en kısa yol", optimal, f"{n}/{n}", optimal == n),
            _crit("ulaşılamaz hedefi bildirdi", unreachable_ok, "None/[]", unreachable_ok)]
    return _result(crit, {"maps": details})


# -------------------------------------------------------------------- 5. EKF
@_safe
def h_ekf(ns, params):
    fp, fu = _fn(ns, "ekf_predict"), _fn(ns, "ekf_update")

    def chk(out, what):
        if not isinstance(out, (tuple, list)) or len(out) != 2:
            raise UserError(f"{what} (mu, sigma) döndürmeli")
        mu, sig = np.asarray(out[0], dtype=float).reshape(3), np.asarray(out[1], dtype=float).reshape(3, 3)
        if not (np.all(np.isfinite(mu)) and np.all(np.isfinite(sig))):
            raise UserError(f"{what} NaN/inf üretti")
        return mu, sig
    r = estimation.ekf_localization(steps=300, seed=7, predict=lambda *a: chk(fp(*a), "ekf_predict"),
                                    update=lambda *a: chk(fu(*a), "ekf_update"))
    cov = np.asarray(r["final_cov"])
    sym = float(np.max(np.abs(cov - cov.T)))
    psd = bool(np.all(np.linalg.eigvalsh(0.5 * (cov + cov.T)) >= -1e-9))
    crit = [_crit("EKF konum RMSE", r["rmse_ekf"], "≤ 0,2", r["rmse_ekf"] <= 0.2, "m"),
            _crit("EKF / ölü hesap oranı", r["rmse_ekf"] / max(1e-9, r["rmse_dead_reckoning"]), "≤ 0,5",
                  r["rmse_ekf"] <= 0.5 * r["rmse_dead_reckoning"]),
            _crit("kovaryans simetrik ve pozitif yarı tanımlı", psd and sym < 1e-6, "evet", psd and sym < 1e-6)]
    s = max(1, len(r["truth"]) // 150)
    return _result(crit, {"rmse_dead_reckoning": r["rmse_dead_reckoning"],
                          "plot": {"truth": r["truth"][::s], "ekf": r["ekf"][::s], "dead_reckoning": r["dead_reckoning"][::s]}})


# ------------------------------------------------------------------- 6. IK
@_safe
def h_ik(ns, params):
    f = _fn(ns, "ik_2link")
    rng = np.random.default_rng(11)
    l1, l2 = 1.0, 0.7
    reach_ok = reach_n = unr_ok = unr_n = 0
    worst = 0.0
    for _ in range(200):
        r = rng.uniform(0, 2.0)
        a = rng.uniform(-math.pi, math.pi)
        x, y = r * math.cos(a), r * math.sin(a)
        reachable = abs(l1 - l2) + 1e-6 < r < l1 + l2 - 1e-6
        try:
            out = f(l1, l2, x, y)
        except ValueError:
            out = None
        if reachable:
            reach_n += 1
            if out is not None:
                q1, q2 = (_num(v, "açı") for v in out)
                fk = kinematics.fk_2link(l1, l2, q1, q2)
                err = math.hypot(fk["x"] - x, fk["y"] - y)
                worst = max(worst, err)
                reach_ok += err <= 1e-4
            else:
                worst = math.inf  # a reachable target without a solution
        elif r > l1 + l2 + 1e-6 or r < abs(l1 - l2) - 1e-6:
            unr_n += 1
            unr_ok += out is None
    crit = [_crit("erişilebilir hedefler (FK hatası ≤ 1e-4 m)", reach_ok, f"{reach_n}/{reach_n}", reach_ok == reach_n),
            _crit("erişilemez hedefte None", unr_ok, f"{unr_n}/{unr_n}", unr_ok == unr_n),
            _crit("en büyük FK hatası", worst, "≤ 1e-4", worst <= 1e-4, "m")]
    return _result(crit)


HARNESSES = {"odometry": h_odometry, "pid": h_pid, "pure_pursuit": h_pure_pursuit, "astar": h_astar, "ekf": h_ekf,
             "ik_2link": h_ik}
