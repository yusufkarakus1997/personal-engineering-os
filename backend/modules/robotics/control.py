"""Control (V1.3): PID on standard plants, pure pursuit, reference paths and
cross-track error. Deterministic."""
from __future__ import annotations

import math

import numpy as np


# --------------------------------------------------------------------- PID
def pid_step(error, prev_error, integral, dt, kp, ki, kd, i_limit=None):
    integral = integral + error * dt
    if i_limit is not None:
        integral = max(-i_limit, min(i_limit, integral))
    deriv = (error - prev_error) / dt
    return kp * error + ki * integral + kd * deriv, integral


def plant_step(kind: str, state: list, u: float, dt: float, p: dict) -> list:
    """first_order: tau*y' + y = K u.  second_order: y'' + 2 z wn y' + wn^2 y = K wn^2 u (dc motor-like)."""
    if kind == "first_order":
        y = state[0] + dt * (p.get("K", 1.0) * u - state[0]) / p.get("tau", 0.5)
        return [y]
    if kind == "second_order":
        y, yd = state
        wn, z, K = p.get("wn", 4.0), p.get("zeta", 0.3), p.get("K", 1.0)
        ydd = K * wn * wn * u - 2 * z * wn * yd - wn * wn * y
        yd = yd + ydd * dt
        return [y + yd * dt, yd]
    if kind == "integrator":  # e.g. position from commanded velocity
        return [state[0] + p.get("K", 1.0) * u * dt]
    raise ValueError(f"unknown plant {kind!r}")


def step_metrics(t, y, setpoint, band=0.02) -> dict:
    y = np.asarray(y, dtype=float)
    t = np.asarray(t, dtype=float)
    sp = float(setpoint)
    if not np.all(np.isfinite(y)):
        return {"stable": False}
    out = {"stable": bool(abs(y[-1]) < 1e6)}
    peak = float(y.max()) if sp >= 0 else float(y.min())
    out["overshoot_pct"] = max(0.0, (peak - sp) / abs(sp) * 100) if sp else 0.0
    try:
        t10 = t[np.argmax(y >= 0.1 * sp)] if sp > 0 else None
        t90 = t[np.argmax(y >= 0.9 * sp)] if sp > 0 and np.any(y >= 0.9 * sp) else None
        out["rise_time_s"] = float(t90 - t10) if t90 is not None and t10 is not None else None
    except ValueError:
        out["rise_time_s"] = None
    outside = np.nonzero(np.abs(y - sp) > band * abs(sp if sp else 1))[0]
    out["settling_time_s"] = (float(t[outside[-1] + 1]) if outside.size and outside[-1] + 1 < len(t) else
                              (None if outside.size else 0.0))
    out["steady_state_error"] = float(sp - y[-1])
    out["iae"] = float(np.sum(np.abs(sp - y)) * (t[1] - t[0] if len(t) > 1 else 0))
    return out


def pid_sim(kp, ki, kd, plant="second_order", setpoint=1.0, dt=0.01, T=5.0, u_max=None, plant_params=None,
            controller=None) -> dict:
    p = plant_params or {}
    state = [0.0, 0.0] if plant == "second_order" else [0.0]
    integral, prev = 0.0, setpoint - state[0]
    n = int(round(T / dt))
    t, y, u_hist = [], [], []
    for k in range(n):
        e = setpoint - state[0]
        if controller is not None:
            u, integral = controller(e, prev, integral, dt, kp, ki, kd)
        else:
            u, integral = pid_step(e, prev, integral, dt, kp, ki, kd)
        u = float(u)
        if u_max is not None:
            u_sat = max(-u_max, min(u_max, u))
            if u_sat != u and ki:  # simple anti-windup: undo the integration step while saturated
                integral -= e * dt
            u = u_sat
        prev = e
        state = plant_step(plant, state, u, dt, p)
        t.append(round((k + 1) * dt, 6))
        y.append(state[0])
        u_hist.append(u)
        if not math.isfinite(state[0]) or abs(state[0]) > 1e6:
            break
    m = step_metrics(t, y, setpoint)
    stride = max(1, len(t) // 400)
    return {"t": t[::stride], "y": [v if math.isfinite(v) else None for v in y[::stride]], "u": u_hist[::stride], "metrics": m}


# --------------------------------------------------------------- reference paths
def make_path(kind: str, n: int = 400, scale: float = 5.0) -> np.ndarray:
    s = np.linspace(0, 1, n)
    if kind == "line":
        return np.stack([s * 4 * scale, np.zeros(n)], axis=1)
    if kind == "circle":
        a = s * 2 * math.pi
        return np.stack([scale * np.sin(a), scale * (1 - np.cos(a))], axis=1)
    if kind == "figure8":
        a = s * 2 * math.pi
        return np.stack([scale * np.sin(a), scale * np.sin(a) * np.cos(a)], axis=1)
    if kind == "s_curve":
        x = s * 4 * scale
        return np.stack([x, scale * 0.5 * np.sin(x / scale * 1.2)], axis=1)
    if kind == "lane_change":
        x = s * 4 * scale
        return np.stack([x, 1.5 / (1 + np.exp(-(x - 2 * scale) * 2.0 / scale * 2))], axis=1)
    raise ValueError(f"unknown path {kind!r}")


def cross_track(path: np.ndarray, x: float, y: float, hint: int = 0, window: int = 80) -> tuple[float, int]:
    """Distance from (x, y) to the polyline (searching near the previous index)."""
    lo, hi = max(0, hint - 5), min(len(path) - 1, hint + window)
    best, bi = math.inf, hint
    for i in range(lo, hi):
        ax, ay = path[i]
        bx, by = path[i + 1]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
        d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
        if d < best:
            best, bi = d, i
    return best, bi


def pure_pursuit(x, y, th, path: np.ndarray, lookahead: float, v: float, hint: int = 0) -> tuple[float, int]:
    """Angular velocity w = 2 v sin(alpha) / Ld toward the first path point >= Ld ahead (from the closest point)."""
    _, i = cross_track(path, x, y, hint)
    j = i
    while j < len(path) - 1 and math.hypot(path[j][0] - x, path[j][1] - y) < lookahead:
        j += 1
    tx, ty = path[j]
    alpha = math.atan2(ty - y, tx - x) - th
    alpha = (alpha + math.pi) % (2 * math.pi) - math.pi
    ld = max(1e-6, math.hypot(tx - x, ty - y))
    return 2 * v * math.sin(alpha) / ld, i
