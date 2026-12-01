"""Reference paths (same definitions as backend/modules/robotics/control.py::make_path)."""
import math


def make_path(kind="s_curve", n=400, scale=5.0):
    pts = []
    for i in range(n):
        s = i / (n - 1)
        if kind == "line":
            pts.append((s * 4 * scale, 0.0))
        elif kind == "circle":
            a = s * 2 * math.pi
            pts.append((scale * math.sin(a), scale * (1 - math.cos(a))))
        elif kind == "figure8":
            a = s * 2 * math.pi
            pts.append((scale * math.sin(a), scale * math.sin(a) * math.cos(a)))
        elif kind == "lane_change":
            x = s * 4 * scale
            pts.append((x, 1.5 / (1 + math.exp(-(x - 2 * scale) * 2.0 / scale * 2))))
        else:  # s_curve
            x = s * 4 * scale
            pts.append((x, scale * 0.5 * math.sin(x / scale * 1.2)))
    return pts


def cross_track(path, x, y, hint=0, window=80):
    best, bi = float("inf"), hint
    for i in range(max(0, hint - 5), min(len(path) - 1, hint + window)):
        (ax, ay), (bx, by) = path[i], path[i + 1]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
        d = math.hypot(x - (ax + t * dx), y - (ay + t * dy))
        if d < best:
            best, bi = d, i
    return best, bi


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
