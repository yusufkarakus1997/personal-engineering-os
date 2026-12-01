"""Mobile-robot and arm kinematics (V1.3). Pure numpy/math, no I/O."""
from __future__ import annotations

import math


def wrap(a: float) -> float:
    """Angle to [-pi, pi)."""
    return (a + math.pi) % (2 * math.pi) - math.pi


def unicycle_step(x: float, y: float, th: float, v: float, w: float, dt: float) -> tuple[float, float, float]:
    """Exact integration of (v, w) held constant for dt (circular arc)."""
    if abs(w) < 1e-9:
        return x + v * math.cos(th) * dt, y + v * math.sin(th) * dt, th
    r = v / w
    th2 = th + w * dt
    return x + r * (math.sin(th2) - math.sin(th)), y - r * (math.cos(th2) - math.cos(th)), wrap(th2)


def diff_drive_twist(v_left: float, v_right: float, wheel_base: float) -> tuple[float, float]:
    """Wheel surface speeds -> body (v, w)."""
    return (v_right + v_left) / 2.0, (v_right - v_left) / wheel_base


def diff_drive_step(x, y, th, v_left, v_right, wheel_base, dt):
    v, w = diff_drive_twist(v_left, v_right, wheel_base)
    return unicycle_step(x, y, th, v, w, dt)


def diff_drive_radius(v_left: float, v_right: float, wheel_base: float) -> float | None:
    """Instantaneous turning radius R = L/2 * (vr+vl)/(vr-vl); None for straight motion."""
    if abs(v_right - v_left) < 1e-12:
        return None
    return wheel_base / 2.0 * (v_right + v_left) / (v_right - v_left)


def ackermann_step(x, y, th, v, steer, wheelbase, dt):
    """Bicycle model (rear-axle reference): w = v * tan(steer) / L."""
    return unicycle_step(x, y, th, v, v * math.tan(steer) / wheelbase, dt)


def ackermann_radius(wheelbase: float, steer: float) -> float | None:
    if abs(math.tan(steer)) < 1e-12:
        return None
    return wheelbase / math.tan(steer)


def integrate(model: str, commands: list[dict], dt: float, params: dict) -> list[tuple[float, float, float]]:
    """Trajectory for a command list [{duration, ...}] with model 'diff' or 'ackermann'."""
    x = y = th = 0.0
    out = [(x, y, th)]
    for c in commands:
        n = max(1, int(round(float(c["duration"]) / dt)))
        for _ in range(n):
            if model == "diff":
                x, y, th = diff_drive_step(x, y, th, c["v_left"], c["v_right"], params["wheel_base"], dt)
            else:
                x, y, th = ackermann_step(x, y, th, c["v"], c["steer"], params["wheelbase"], dt)
            out.append((x, y, th))
    return out


# ---------------------------------------------------------------- 2-link arm
def fk_2link(l1: float, l2: float, q1: float, q2: float) -> dict:
    ex, ey = l1 * math.cos(q1), l1 * math.sin(q1)
    return {"x": ex + l2 * math.cos(q1 + q2), "y": ey + l2 * math.sin(q1 + q2), "elbow": [ex, ey]}


def ik_2link(l1: float, l2: float, x: float, y: float, elbow: str = "down") -> tuple[float, float]:
    """Closed-form inverse kinematics. Raises ValueError if (x, y) is unreachable."""
    c2 = (x * x + y * y - l1 * l1 - l2 * l2) / (2 * l1 * l2)
    if c2 > 1 + 1e-12 or c2 < -1 - 1e-12:
        raise ValueError("target out of reach")
    c2 = max(-1.0, min(1.0, c2))
    s2 = math.sqrt(1 - c2 * c2) * (1 if elbow == "down" else -1)
    q2 = math.atan2(s2, c2)
    q1 = math.atan2(y, x) - math.atan2(l2 * s2, l1 + l2 * c2)
    return wrap(q1), q2


def workspace_2link(l1: float, l2: float) -> dict:
    return {"r_min": abs(l1 - l2), "r_max": l1 + l2}
