"""Sandbox entry points for the robotics lab (run inside backend/core/sandbox_worker.py).

TASKS = {name: fn(args) -> JSON-safe dict}. Arguments were validated (ranges) by
the router; values are clamped again here so a direct call stays bounded.
NaN/inf never leave this module (the worker serialises with allow_nan=False)."""
from __future__ import annotations

import math
import time

import numpy as np

from . import control, estimation, kinematics, planning, rl, scenarios


def clean(o):
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return round(f, 6) if math.isfinite(f) else None
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def _c(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return default if not math.isfinite(v) else max(lo, min(hi, v))


def _i(v, lo, hi, default):
    return int(_c(v, lo, hi, default))


def timed(fn):
    def run(args):
        t0, c0 = time.perf_counter(), time.process_time()
        out = fn(args or {})
        out["compute"] = {"wall_ms": (time.perf_counter() - t0) * 1000, "cpu_ms": (time.process_time() - c0) * 1000}
        return clean(out)
    return run


@timed
def t_kinematics(a):
    model = "ackermann" if a.get("model") == "ackermann" else "diff"
    dt = _c(a.get("dt"), 0.005, 0.5, 0.02)
    cmds = []
    for c in (a.get("commands") or [])[:20]:
        if model == "diff":
            cmds.append({"duration": _c(c.get("duration"), 0.01, 60, 1), "v_left": _c(c.get("v_left"), -5, 5, 0.5),
                         "v_right": _c(c.get("v_right"), -5, 5, 0.5)})
        else:
            cmds.append({"duration": _c(c.get("duration"), 0.01, 60, 1), "v": _c(c.get("v"), -5, 5, 1),
                         "steer": _c(c.get("steer"), -0.7, 0.7, 0.2)})
    if sum(c["duration"] for c in cmds) / dt > 50_000:
        raise ValueError("too many integration steps (reduce durations or increase dt)")
    params = {"wheel_base": _c(a.get("wheel_base"), 0.05, 5, 0.4), "wheelbase": _c(a.get("wheelbase"), 0.1, 6, 1.0)}
    traj = kinematics.integrate(model, cmds, dt, params)
    radii = []
    for c in cmds:
        r = (kinematics.diff_drive_radius(c["v_left"], c["v_right"], params["wheel_base"]) if model == "diff"
             else kinematics.ackermann_radius(params["wheelbase"], c["steer"]))
        radii.append(r)
    stride = max(1, len(traj) // 400)
    return {"model": model, "trajectory": [[p[0], p[1]] for p in traj[::stride]], "final_pose": list(traj[-1]),
            "turning_radii": radii, "formula": ("R = L/2·(vR+vL)/(vR−vL), ω = (vR−vL)/L" if model == "diff" else "R = L / tan(δ), ω = v·tan(δ)/L")}


@timed
def t_arm(a):
    l1, l2 = _c(a.get("l1"), 0.05, 5, 1.0), _c(a.get("l2"), 0.05, 5, 0.7)
    if a.get("mode") == "fk":
        q1, q2 = _c(a.get("q1"), -10, 10, 0.5), _c(a.get("q2"), -10, 10, 0.5)
        return {"mode": "fk", **kinematics.fk_2link(l1, l2, q1, q2), "q1": q1, "q2": q2, "l1": l1, "l2": l2}
    x, y = _c(a.get("x"), -20, 20, 1.0), _c(a.get("y"), -20, 20, 0.5)
    out = {"mode": "ik", "target": [x, y], "l1": l1, "l2": l2, "workspace": kinematics.workspace_2link(l1, l2), "solutions": []}
    for elbow in ("down", "up"):
        try:
            q1, q2 = kinematics.ik_2link(l1, l2, x, y, elbow)
        except ValueError:
            out["reachable"] = False
            return out
        fk = kinematics.fk_2link(l1, l2, q1, q2)
        out["solutions"].append({"elbow": elbow, "q1": q1, "q2": q2, "fk_check_error": math.hypot(fk["x"] - x, fk["y"] - y),
                                 "elbow_xy": fk["elbow"]})
    out["reachable"] = True
    return out


def _grid(a):
    w, h = _i(a.get("width"), 8, 60, 30), _i(a.get("height"), 8, 60, 20)
    g = planning.make_map(a.get("map") or "rooms", w, h, _i(a.get("seed"), 0, 10**6, 0), _c(a.get("density"), 0, 0.45, 0.2))
    start = (_i(a.get("start_r"), 1, h - 2, h - 3), _i(a.get("start_c"), 1, w - 2, 2))
    goal = (_i(a.get("goal_r"), 1, h - 2, 2), _i(a.get("goal_c"), 1, w - 2, w - 3))
    planning.clear_cells(g, start, goal)
    return g, start, goal


@timed
def t_plan(a):
    g, s, gl = _grid(a)
    out = {"grid": ["".join("#" if v else "." for v in row) for row in g], "start": list(s), "goal": list(gl)}
    algos = a.get("algorithms") or ["astar", "dijkstra", "rrt"]
    for name in algos[:3]:
        t0 = time.perf_counter()
        if name == "astar":
            r = planning.astar(g, s, gl)
        elif name == "dijkstra":
            r = planning.dijkstra(g, s, gl)
        elif name == "rrt":
            r = planning.rrt(g, s, gl, seed=_i(a.get("seed"), 0, 10**6, 0), max_iter=_i(a.get("rrt_iter"), 100, 5000, 3000))
        else:
            continue
        r["ms"] = (time.perf_counter() - t0) * 1000
        if name != "rrt" and r["path"]:
            r["length"] = r["cost"]
            r["path"] = [list(p) for p in r["path"]]
        out[name] = r
    return out


@timed
def t_explore(a):
    g, s, _ = _grid({**a, "map": a.get("map") or "rooms"})
    r = planning.frontier_exploration(g, s, _i(a.get("sensor_range"), 2, 15, 6), _i(a.get("max_steps"), 1, 150, 60))
    r["grid"] = ["".join("#" if v else "." for v in row) for row in g]
    return r


@timed
def t_kf(a):
    return estimation.kf_constant_velocity(_i(a.get("steps"), 10, 2000, 200), _c(a.get("dt"), 0.01, 1, 0.1),
                                           _c(a.get("q"), 1e-4, 10, 0.05), _c(a.get("r"), 0.01, 10, 0.5), _i(a.get("seed"), 0, 10**6, 0))


@timed
def t_ekf(a):
    d0, d1 = _i(a.get("dropout_start"), 0, 2000, 0), _i(a.get("dropout_end"), 0, 2000, 0)
    r = estimation.ekf_localization(_i(a.get("steps"), 10, 1500, 300), _c(a.get("dt"), 0.01, 0.5, 0.1), _c(a.get("v"), 0, 3, 1.0),
                                    _c(a.get("w"), -2, 2, 0.2), (_c(a.get("odo_v"), 0, 2, 0.1), _c(a.get("odo_w"), 0, 1, 0.05)),
                                    (_c(a.get("meas_r"), 0.001, 3, 0.2), _c(a.get("meas_b"), 0.001, 1, 0.03)),
                                    _c(a.get("max_range"), 1, 50, 12), None, _i(a.get("seed"), 0, 10**6, 0), (d0, d1))
    stride = max(1, len(r["truth"]) // 300)
    for k in ("truth", "ekf", "dead_reckoning", "cov_trace"):
        r[k] = r[k][::stride]
    return r


@timed
def t_fusion(a):
    return estimation.heading_fusion(_i(a.get("steps"), 50, 3000, 600), 0.05, _c(a.get("gyro_bias"), -0.5, 0.5, 0.02),
                                     _c(a.get("gyro_noise"), 0, 1, 0.01), _c(a.get("compass_noise"), 0.001, 1, 0.15),
                                     _c(a.get("alpha"), 0.5, 0.9999, 0.98), _i(a.get("seed"), 0, 10**6, 0))


@timed
def t_mapping(a):
    res = 0.25
    g, _, _ = _grid({**a, "width": a.get("width") or 40, "height": a.get("height") or 30})
    h, w = g.shape
    n = _i(a.get("poses"), 1, 60, 16)
    poses = []
    for k in range(n):  # a loop through the free interior (known poses)
        ang = 2 * math.pi * k / n
        cx, cy = w * res / 2 + w * res * 0.3 * math.cos(ang), h * res / 2 + h * res * 0.3 * math.sin(ang)
        c, r = int(cx / res), int(cy / res)
        if g[r, c]:
            continue
        poses.append((cx, cy, ang + math.pi / 2))
    out = estimation.occupancy_mapping(g, poses, res, _i(a.get("beams"), 8, 180, 72), _c(a.get("max_range"), 1, 15, 6),
                                       _c(a.get("noise"), 0, 1, 0.02), _i(a.get("seed"), 0, 10**6, 0))
    out["grid"] = ["".join("#" if v else "." for v in row) for row in g]
    out["poses"] = [[p[0] / res, p[1] / res] for p in poses]
    out["note"] = "Bilinen konumlarla haritalama (log-odds). Tam SLAM değildir: konum kestirimi yapılmaz."
    return out


@timed
def t_lidar(a):
    g, _, _ = _grid(a)
    res = 0.25
    pose = (_c(a.get("x"), 0, 15, 2.0), _c(a.get("y"), 0, 15, 2.0), _c(a.get("theta"), -7, 7, 0.0))
    rng = np.random.default_rng(_i(a.get("seed"), 0, 10**6, 0))
    ranges, angles = estimation.lidar_scan(g, pose, _i(a.get("beams"), 4, 360, 72), _c(a.get("max_range"), 0.5, 15, 6),
                                           res, _c(a.get("noise"), 0, 1, 0.02), rng)
    pts = [[pose[0] + r * math.cos(pose[2] + an), pose[1] + r * math.sin(pose[2] + an)] for r, an in zip(ranges, angles)]
    return {"ranges": ranges, "angles": angles, "points": pts, "pose": list(pose), "grid": ["".join("#" if v else "." for v in row) for row in g],
            "resolution": res}


@timed
def t_pid(a):
    plant = a.get("plant") if a.get("plant") in ("first_order", "second_order", "integrator") else "second_order"
    return control.pid_sim(_c(a.get("kp"), 0, 1000, 2.0), _c(a.get("ki"), 0, 1000, 1.0), _c(a.get("kd"), 0, 100, 0.1), plant,
                           _c(a.get("setpoint"), -100, 100, 1.0), _c(a.get("dt"), 0.001, 0.1, 0.01), _c(a.get("T"), 0.1, 60, 5.0),
                           (_c(a.get("u_max"), 0.01, 1e4, 10) if a.get("u_max") is not None else None),
                           {"wn": _c(a.get("wn"), 0.1, 50, 4), "zeta": _c(a.get("zeta"), 0, 5, 0.3), "tau": _c(a.get("tau"), 0.01, 20, 0.5),
                            "K": _c(a.get("K"), 0.01, 100, 1)})


def _track_kw(a):
    return {"v": _c(a.get("v"), 0.1, 3.0, 0.8), "lookahead": _c(a.get("lookahead"), 0.2, 5, 1.0), "dt": 0.05,
            "max_time": _c(a.get("max_time"), 5, 120, 60), "mass": _c(a.get("mass"), 0.5, 500, 20)}


def _path(a):
    return a.get("path") if a.get("path") in ("line", "circle", "figure8", "s_curve", "lane_change") else "s_curve"


@timed
def t_track(a):
    sc = a.get("scenario") if a.get("scenario") in scenarios.SCENARIOS else "flat"
    return scenarios.run_scenario(_path(a), sc, _i(a.get("trials"), 1, 10, 3), _i(a.get("seed"), 0, 10**6, 0), **_track_kw(a))


@timed
def t_suite(a):
    names = [s for s in (a.get("scenarios") or list(scenarios.SCENARIOS)) if s in scenarios.SCENARIOS]
    kw = _track_kw(a)
    kw["max_time"] = min(kw["max_time"], 60)
    return scenarios.run_suite(_path(a), _i(a.get("trials"), 1, 5, 2), _i(a.get("seed"), 0, 10**6, 0), names, **kw)


@timed
def t_rl(a):
    r = rl.q_learning(None, _i(a.get("episodes"), 10, 3000, 400), _c(a.get("alpha"), 0.01, 1, 0.5), _c(a.get("gamma"), 0, 0.999, 0.95),
                      _c(a.get("epsilon"), 0, 1, 0.2), 200, _i(a.get("seed"), 0, 10**6, 0), slip=_c(a.get("slip"), 0, 0.5, 0.0))
    stride = max(1, len(r["returns"]) // 300)
    r["returns"] = r["returns"][::stride]
    r["lengths"] = r["lengths"][::stride]
    r["stride"] = stride
    return r


TASKS = {"kinematics": t_kinematics, "arm": t_arm, "plan": t_plan, "explore": t_explore, "kf": t_kf, "ekf": t_ekf,
         "fusion": t_fusion, "mapping": t_mapping, "lidar": t_lidar, "pid": t_pid, "track": t_track, "suite": t_suite, "rl": t_rl}
