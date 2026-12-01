"""Path planning on occupancy grids (V1.3): A*, Dijkstra, RRT, frontier exploration.

Grid convention: numpy uint8 array [row, col], 1 = obstacle, 0 = free.
Cells are (row, col) tuples. 8-connected moves cost 1 (straight) or sqrt(2)
(diagonal; no corner cutting). The octile heuristic is admissible, so A* returns
the same path cost as Dijkstra.
"""
from __future__ import annotations

import heapq
import math

import numpy as np

SQ2 = math.sqrt(2.0)
MOVES8 = [(-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0), (-1, -1, SQ2), (-1, 1, SQ2), (1, -1, SQ2), (1, 1, SQ2)]
MOVES4 = MOVES8[:4]


def make_map(kind: str, width: int, height: int, seed: int = 0, density: float = 0.2) -> np.ndarray:
    rng = np.random.default_rng(seed)
    g = np.zeros((height, width), dtype=np.uint8)
    g[0, :] = g[-1, :] = 1
    g[:, 0] = g[:, -1] = 1
    if kind == "open":
        pass
    elif kind == "random":
        g[1:-1, 1:-1] = (rng.random((height - 2, width - 2)) < density).astype(np.uint8)
    elif kind == "rooms":
        mid_r, mid_c = height // 2, width // 2
        g[mid_r, :] = 1
        g[:, mid_c] = 1
        for r0, r1 in ((1, mid_r), (mid_r + 1, height - 1)):  # doors in the vertical wall
            g[(r0 + r1) // 2, mid_c] = 0
        for c0, c1 in ((1, mid_c), (mid_c + 1, width - 1)):  # doors in the horizontal wall
            g[mid_r, (c0 + c1) // 2] = 0
        for _ in range(max(1, (width * height) // 120)):
            r, c = rng.integers(2, height - 3), rng.integers(2, width - 3)
            g[r:r + 2, c:c + 2] = 1
    elif kind == "maze":
        for c in range(4, width - 2, 4):  # staggered walls with gaps
            g[1:-1, c] = 1
            gap = int(rng.integers(2, height - 3))
            g[gap - 1:gap + 2, c] = 0
    elif kind == "corridor":
        g[1:-1, 1:-1] = 1
        r = height // 2
        g[r - 1:r + 2, 1:-1] = 0
        g[2:-2, width // 3] = 0
        g[2:-2, 2 * width // 3] = 0
    else:
        raise ValueError(f"unknown map kind {kind!r}")
    return g


def clear_cells(g: np.ndarray, *cells) -> None:
    for r, c in cells:
        g[max(1, r - 1):r + 2, max(1, c - 1):c + 2] = 0


def _neighbors(g: np.ndarray, r: int, c: int, moves):
    h, w = g.shape
    for dr, dc, cost in moves:
        nr, nc = r + dr, c + dc
        if not (0 <= nr < h and 0 <= nc < w) or g[nr, nc]:
            continue
        if dr and dc and (g[r + dr, c] or g[r, c + dc]):  # no corner cutting
            continue
        yield nr, nc, cost


def octile(a, b) -> float:
    dr, dc = abs(a[0] - b[0]), abs(a[1] - b[1])
    return (dr + dc) + (SQ2 - 2) * min(dr, dc)


def _search(g, start, goal, heuristic, diagonal=True) -> dict:
    start, goal = tuple(start), tuple(goal)
    if g[start] or g[goal]:
        return {"path": None, "cost": None, "expanded": 0, "reason": "start or goal is inside an obstacle"}
    moves = MOVES8 if diagonal else MOVES4
    dist = {start: 0.0}
    parent = {}
    pq = [(heuristic(start, goal), 0.0, start)]
    closed = set()
    expanded = 0
    while pq:
        _, d, u = heapq.heappop(pq)
        if u in closed:
            continue
        closed.add(u)
        expanded += 1
        if u == goal:
            path = [u]
            while u in parent:
                u = parent[u]
                path.append(u)
            return {"path": path[::-1], "cost": d, "expanded": expanded}
        for nr, nc, cost in _neighbors(g, u[0], u[1], moves):
            v = (nr, nc)
            nd = d + cost
            if nd < dist.get(v, math.inf) - 1e-12:
                dist[v] = nd
                parent[v] = u
                heapq.heappush(pq, (nd + heuristic(v, goal), nd, v))
    return {"path": None, "cost": None, "expanded": expanded, "reason": "no path"}


def astar(g, start, goal, diagonal=True) -> dict:
    h = octile if diagonal else (lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1]))
    return _search(g, start, goal, h, diagonal)


def dijkstra(g, start, goal, diagonal=True) -> dict:
    return _search(g, start, goal, lambda a, b: 0.0, diagonal)


def bfs_length(g, start, goal) -> int | None:
    """Shortest 4-connected path length in moves (reference for exercises)."""
    from collections import deque
    start, goal = tuple(start), tuple(goal)
    if g[start] or g[goal]:
        return None
    seen = {start: 0}
    q = deque([start])
    while q:
        u = q.popleft()
        if u == goal:
            return seen[u]
        for nr, nc, _ in _neighbors(g, u[0], u[1], MOVES4):
            if (nr, nc) not in seen:
                seen[(nr, nc)] = seen[u] + 1
                q.append((nr, nc))
    return None


# --------------------------------------------------------------------- RRT
def segment_free(g: np.ndarray, a, b, step: float = 0.25) -> bool:
    """Continuous coordinates in cell units (x = col + 0.5, y = row + 0.5)."""
    n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step) + 1)
    for t in np.linspace(0.0, 1.0, n):
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        r, c = int(math.floor(y)), int(math.floor(x))
        if not (0 <= r < g.shape[0] and 0 <= c < g.shape[1]) or g[r, c]:
            return False
    return True


def rrt(g, start, goal, seed=0, max_iter=3000, step=1.5, goal_bias=0.1, goal_tol=1.0) -> dict:
    """Basic RRT in continuous space; start/goal given as cells. Not optimal (compare length with A*)."""
    rng = np.random.default_rng(seed)
    s = (start[1] + 0.5, start[0] + 0.5)
    gl = (goal[1] + 0.5, goal[0] + 0.5)
    nodes = [s]
    parent = [-1]
    h, w = g.shape
    for it in range(max_iter):
        q = gl if rng.random() < goal_bias else (rng.uniform(0, w), rng.uniform(0, h))
        arr = np.asarray(nodes)
        i = int(np.argmin((arr[:, 0] - q[0]) ** 2 + (arr[:, 1] - q[1]) ** 2))
        near = nodes[i]
        d = math.hypot(q[0] - near[0], q[1] - near[1])
        if d < 1e-9:
            continue
        new = q if d <= step else (near[0] + (q[0] - near[0]) * step / d, near[1] + (q[1] - near[1]) * step / d)
        if not segment_free(g, near, new):
            continue
        nodes.append(new)
        parent.append(i)
        if math.hypot(new[0] - gl[0], new[1] - gl[1]) <= goal_tol and segment_free(g, new, gl):
            nodes.append(gl)
            parent.append(len(nodes) - 2)
            path = []
            k = len(nodes) - 1
            while k != -1:
                path.append(nodes[k])
                k = parent[k]
            path = path[::-1]
            length = sum(math.hypot(path[j + 1][0] - path[j][0], path[j + 1][1] - path[j][1]) for j in range(len(path) - 1))
            return {"path": [[p[0], p[1]] for p in path], "length": length, "nodes": len(nodes), "iterations": it + 1,
                    "tree": [[nodes[k][0], nodes[k][1], nodes[parent[k]][0], nodes[parent[k]][1]] for k in range(1, len(nodes))][:1500]}
    return {"path": None, "length": None, "nodes": len(nodes), "iterations": max_iter, "reason": "iteration limit"}


def path_length_cells(path) -> float:
    return sum(math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1]) for i in range(len(path) - 1))


# --------------------------------------------------------- frontier exploration
def visible_cells(g: np.ndarray, pos, rng_cells: int, n_rays: int = 72):
    """Cells seen from pos (row, col) by ray casting up to rng_cells (stops at obstacles, which are seen)."""
    seen = set()
    r0, c0 = pos[0] + 0.5, pos[1] + 0.5
    for k in range(n_rays):
        a = 2 * math.pi * k / n_rays
        dr, dc = math.sin(a), math.cos(a)
        t = 0.0
        while t <= rng_cells:
            r, c = int(math.floor(r0 + dr * t)), int(math.floor(c0 + dc * t))
            if not (0 <= r < g.shape[0] and 0 <= c < g.shape[1]):
                break
            seen.add((r, c))
            if g[r, c]:
                break
            t += 0.5
    return seen


def frontier_exploration(g: np.ndarray, start, sensor_range: int = 6, max_steps: int = 60) -> dict:
    """Greedy frontier exploration: go (A* on known-free cells) to the nearest frontier, sense, repeat.
    known: -1 unknown, 0 free, 1 occupied."""
    known = -np.ones_like(g, dtype=np.int8)
    pos = tuple(start)
    total = 0.0
    traj = [list(pos)]
    free_total = int((g == 0).sum())
    coverage = []
    for step in range(max_steps):
        for (r, c) in visible_cells(g, pos, sensor_range):
            known[r, c] = g[r, c]
        cov = float(((known == 0) & (g == 0)).sum()) / max(1, free_total)
        coverage.append(round(cov, 4))
        # frontier: known free cell with an unknown 4-neighbour
        fr = []
        for r, c in zip(*np.nonzero(known == 0)):
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < g.shape[0] and 0 <= cc < g.shape[1] and known[rr, cc] == -1:
                    fr.append((int(r), int(c)))
                    break
        if not fr:
            break
        nav = (known != 0).astype(np.uint8)  # plan only through known-free cells
        fr.sort(key=lambda f: octile(pos, f))
        moved = False
        for f in fr[:25]:
            res = astar(nav, pos, f)
            if res["path"] and len(res["path"]) > 1:
                total += res["cost"]
                traj.extend([list(p) for p in res["path"][1:]])
                pos = f
                moved = True
                break
        if not moved:
            break
    return {"coverage": coverage, "final_coverage": coverage[-1] if coverage else 0.0, "path_length": total,
            "steps": len(coverage), "trajectory": traj, "known": known.tolist()}
