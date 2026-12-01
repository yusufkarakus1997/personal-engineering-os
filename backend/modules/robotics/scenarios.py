"""Trajectory-tracking scenarios (V1.3): a unicycle robot follows a reference path
with pure pursuit (optional reactive obstacle avoidance) under disturbances.

Everything is a simplified kinematic simulation with seeded noise, meant for
learning and comparison — not a physics engine and not a safety validation of
any real robot.

Energy model (rough estimate, documented): P_mech = m·a·v + Crr·m·g·v + m·g·v·sin(grade);
P_elec = max(P_mech, 0)/eta + P_idle (no regeneration); E = Σ P_elec·dt.
"""
from __future__ import annotations

import math
import time

import numpy as np

from .control import cross_track, make_path, pure_pursuit
from .kinematics import unicycle_step, wrap

G = 9.81
SCENARIOS = {
    "flat": "Düz zemin, iyi konum ölçümü",
    "rough": "Engebeli zemin: hareket her adımda rastgele sapar",
    "slope": "Eğim (%10, +x yönünde): tırmanırken hız düşer, enerji artar",
    "sensor_noise": "Gürültülü konum sensörü (σ=0,15 m, 0,05 rad)",
    "wheel_slip": "Tekerlek kayması: uygulanan hız %10–30 eksik",
    "moving_obstacles": "Yolu kesen hareketli engeller (reaktif kaçınma açık)",
    "sensor_dropout": "Konum sensörü aralıklarla kayıp: araya odometri girer",
    "comm_delay": "Komut gecikmesi (0,3 s)",
    "odom_error": "Yalnızca hatalı odometri (%3 ölçek, yön kayması), mutlak sensör yok",
}


def _obstacles(path: np.ndarray, rng) -> list[dict]:
    obs = []
    for frac in (0.3, 0.55, 0.8):
        i = int(frac * (len(path) - 2))
        d = path[i + 1] - path[i]
        n = np.array([-d[1], d[0]]) / (np.linalg.norm(d) + 1e-12)
        side = rng.choice([-1.0, 1.0])
        speed = rng.uniform(0.3, 0.6)
        obs.append({"c": path[i].copy(), "n": n, "amp": 2.0, "phase": side * rng.uniform(0.5, 1.5), "speed": speed, "r": 0.35})
    return obs


def _obs_pos(o, t):
    # oscillates across the path: offset = amp * sin(phase + speed*t/amp)
    off = o["amp"] * math.sin(o["phase"] + o["speed"] * t / o["amp"])
    return o["c"][0] + o["n"][0] * off, o["c"][1] + o["n"][1] * off


def run_trial(path_kind="s_curve", scenario="flat", v=0.8, lookahead=1.0, dt=0.05, max_time=60.0, seed=0, avoid=None,
              mass=20.0, crr=0.03, eta=0.7, p_idle=15.0, robot_radius=0.3, controller=None) -> dict:
    rng = np.random.default_rng(seed)
    path = make_path(path_kind)
    goal = path[-1]
    avoid = scenario == "moving_obstacles" if avoid is None else avoid
    obs = _obstacles(path, rng) if scenario == "moving_obstacles" else []
    d0 = path[1] - path[0]
    truth = [float(path[0][0]), float(path[0][1]), math.atan2(d0[1], d0[0])]
    est = list(truth)
    odo = list(truth)
    hint = 0
    delay_q = [(0.0, 0.0)] * (6 if scenario == "comm_delay" else 0)
    n = int(max_time / dt)
    T, E, ctes, track_err, lat, pos_err, head_err = [], [], [], [], [], [], []
    collisions, in_collision = 0, False
    length = energy = 0.0
    prev_v = 0.0
    reached, t_goal = False, None
    dropout = scenario == "sensor_dropout"
    cpu0 = time.process_time()
    s_ref = 0.0
    seg = np.r_[0, np.cumsum(np.hypot(*np.diff(path, axis=0).T))]
    for k in range(n):
        t = k * dt
        # ---- sensing: estimate used by the controller
        if scenario == "odom_error":
            meas = odo
        elif scenario == "sensor_noise":
            meas = [truth[0] + rng.normal(0, 0.15), truth[1] + rng.normal(0, 0.15), wrap(truth[2] + rng.normal(0, 0.05))]
        elif dropout and (int(t) % 10) >= 6:  # 4 s of every 10 s without the absolute sensor
            meas = est
        else:
            meas = [truth[0] + rng.normal(0, 0.02), truth[1] + rng.normal(0, 0.02), wrap(truth[2] + rng.normal(0, 0.005))]
        est = list(meas)
        # estimation error at sensing time (estimate and truth refer to the same instant)
        E.append(est[:])
        pos_err.append(math.hypot(est[0] - truth[0], est[1] - truth[1]))
        head_err.append(abs(wrap(est[2] - truth[2])))
        # ---- control
        c0 = time.perf_counter()
        if controller is not None:
            w_cmd = float(controller(est[0], est[1], est[2], path, lookahead, v))
            _, hint = cross_track(path, est[0], est[1], hint)
        else:
            w_cmd, hint = pure_pursuit(est[0], est[1], est[2], path, lookahead, v, hint)
        v_cmd = v
        if avoid and obs:
            for o in obs:
                ox, oy = _obs_pos(o, t)
                dx, dy = ox - est[0], oy - est[1]
                dist = math.hypot(dx, dy) - o["r"] - robot_radius
                bearing = wrap(math.atan2(dy, dx) - est[2])
                if dist < 1.5 and abs(bearing) < math.pi / 2:
                    rep = 1.2 * (1 / max(dist, 0.05) - 1 / 1.5)
                    w_cmd += -math.copysign(1.0, bearing if abs(bearing) > 1e-3 else 1.0) * rep
                    v_cmd = min(v_cmd, v * max(0.2, dist / 1.5))
        w_cmd = max(-2.5, min(2.5, w_cmd))
        lat.append((time.perf_counter() - c0) * 1e6)
        if delay_q:
            delay_q.append((v_cmd, w_cmd))
            v_cmd, w_cmd = delay_q.pop(0)
        # ---- plant (truth) with disturbances
        va, wa = v_cmd, w_cmd
        grade = 0.0
        if scenario == "rough":
            va *= 1 + rng.normal(0, 0.1)
            wa += rng.normal(0, 0.4)
        elif scenario == "sensor_dropout":  # small actuation noise: dead reckoning drifts while the sensor is gone
            va *= 1 + rng.normal(0, 0.05)
            wa += rng.normal(0, 0.08)
        elif scenario == "wheel_slip":
            va *= 1 - rng.uniform(0.1, 0.3)
            wa *= 1 - rng.uniform(0.0, 0.3)
        elif scenario == "slope":
            grade = math.atan(0.10) * math.cos(truth[2])  # +x uphill; effective grade along heading
            va *= max(0.2, 1 - 2.5 * math.sin(grade))
        old = truth[:2]
        truth = list(unicycle_step(*truth, va, wa, dt))
        step_len = math.hypot(truth[0] - old[0], truth[1] - old[1])
        length += step_len
        # ---- odometry (systematic error) and dead reckoning
        if scenario == "odom_error":
            odo = list(unicycle_step(*odo, va * 1.03, wa + 0.01, dt))
        if dropout:
            est = list(unicycle_step(*est, v_cmd, w_cmd, dt))
        # ---- energy
        a = (va - prev_v) / dt
        p_mech = mass * a * va + crr * mass * G * va + mass * G * va * math.sin(grade)
        energy += (max(p_mech, 0.0) / eta + p_idle) * dt
        prev_v = va
        # ---- metrics
        cte, _ = cross_track(path, truth[0], truth[1], hint, window=120)
        ctes.append(cte)
        s_ref = min(seg[-1], s_ref + v * dt)
        ri = int(np.searchsorted(seg, s_ref))
        rp = path[min(ri, len(path) - 1)]
        track_err.append(math.hypot(truth[0] - rp[0], truth[1] - rp[1]))
        T.append(truth[:])
        hit = False
        for o in obs:
            ox, oy = _obs_pos(o, t)
            if math.hypot(ox - truth[0], oy - truth[1]) < o["r"] + robot_radius:
                hit = True
        if hit and not in_collision:
            collisions += 1
        in_collision = hit
        if math.hypot(truth[0] - goal[0], truth[1] - goal[1]) < 0.3 and hint >= len(path) - 90:
            reached, t_goal = True, t + dt
            break
    cpu = time.process_time() - cpu0
    T, E = np.asarray(T), np.asarray(E)
    lat_arr = np.asarray(lat)
    stride = max(1, -(-len(T) // 300))  # ceil: at most 300 points
    return {
        "scenario": scenario, "path": path_kind, "seed": seed,
        "metrics": {
            "position_rmse_m": float(np.sqrt(np.mean(np.square(pos_err)))),
            "heading_err_rad": float(np.mean(head_err)),
            "cte_mean_m": float(np.mean(ctes)), "cte_rms_m": float(np.sqrt(np.mean(np.square(ctes)))),
            "cte_max_m": float(np.max(ctes)), "tracking_err_mean_m": float(np.mean(track_err)),
            "path_length_m": length, "reference_length_m": float(seg[-1]), "collisions": collisions,
            "reached_goal": reached, "time_to_goal_s": t_goal, "success": reached and collisions == 0,
            "latency_mean_us": float(lat_arr.mean()), "latency_p95_us": float(np.percentile(lat_arr, 95)),
            "cpu_time_s": cpu, "energy_wh": energy / 3600.0, "steps": len(T),
        },
        "trajectory": T[::stride, :2].round(3).tolist(), "estimate": E[::stride, :2].round(3).tolist(),
        "reference": path[::4].round(3).tolist(),
        "obstacles": [[round(c, 3) for c in _obs_pos(o, 0.0)] + [o["r"]] for o in obs],
    }


def summarize(trials: list[dict]) -> dict:
    keys = trials[0]["metrics"].keys()
    out = {}
    for k in keys:
        vals = [t["metrics"][k] for t in trials if t["metrics"][k] is not None and not isinstance(t["metrics"][k], bool)]
        if vals:
            out[k] = float(np.mean(vals))
    out["goal_success_rate"] = sum(1 for t in trials if t["metrics"]["success"]) / len(trials)
    out["reached_rate"] = sum(1 for t in trials if t["metrics"]["reached_goal"]) / len(trials)
    out["trials"] = len(trials)
    return out


def run_scenario(path_kind="s_curve", scenario="flat", trials=3, seed=0, **kw) -> dict:
    runs = [run_trial(path_kind, scenario, seed=seed + i, **kw) for i in range(trials)]
    return {"scenario": scenario, "description": SCENARIOS[scenario], "summary": summarize(runs), "first": runs[0]}


def run_suite(path_kind="s_curve", trials=2, seed=0, scenarios=None, **kw) -> dict:
    rows = []
    for sc in scenarios or list(SCENARIOS):
        r = run_scenario(path_kind, sc, trials, seed, **kw)
        rows.append({"scenario": sc, "description": SCENARIOS[sc], **r["summary"]})
    return {"path": path_kind, "rows": rows}
