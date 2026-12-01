"""Reinforcement-learning basics (V1.3): tabular Q-learning on a small gridworld.
A teaching demo, not a robot controller."""
from __future__ import annotations

import numpy as np

from .planning import bfs_length

ACTIONS = [(-1, 0), (1, 0), (0, -1), (0, 1)]
ARROWS = "↑↓←→"


def default_world(width=8, height=6) -> dict:
    walls = [(r, 3) for r in range(0, height - 2)] + [(height - 3, c) for c in range(5, width)]
    pits = [(height - 1, 4)]
    return {"width": width, "height": height, "walls": walls, "pits": pits, "start": (height - 1, 0), "goal": (0, width - 1)}


def q_learning(world: dict | None = None, episodes=400, alpha=0.5, gamma=0.95, epsilon=0.2, max_steps=200, seed=0,
               step_reward=-0.04, goal_reward=1.0, pit_reward=-1.0, slip=0.0) -> dict:
    w = world or default_world()
    H, W = w["height"], w["width"]
    walls = {tuple(x) for x in w["walls"]}
    pits = {tuple(x) for x in w["pits"]}
    start, goal = tuple(w["start"]), tuple(w["goal"])
    rng = np.random.default_rng(seed)
    Q = np.zeros((H, W, 4))

    def move(s, a):
        if slip and rng.random() < slip:
            a = int(rng.integers(4))
        r, c = s[0] + ACTIONS[a][0], s[1] + ACTIONS[a][1]
        if not (0 <= r < H and 0 <= c < W) or (r, c) in walls:
            return s
        return (r, c)

    returns, lengths, successes = [], [], []
    for ep in range(episodes):
        s, total, steps, ok = start, 0.0, 0, False
        eps = max(0.01, epsilon * (1 - ep / max(1, episodes)))
        for steps in range(1, max_steps + 1):
            a = int(rng.integers(4)) if rng.random() < eps else int(np.argmax(Q[s[0], s[1]]))
            s2 = move(s, a)
            if s2 == goal:
                r, done, ok = goal_reward, True, True
            elif s2 in pits:
                r, done = pit_reward, True
            else:
                r, done = step_reward, False
            target = r if done else r + gamma * np.max(Q[s2[0], s2[1]])
            Q[s[0], s[1], a] += alpha * (target - Q[s[0], s[1], a])
            total += r
            s = s2
            if done:
                break
        returns.append(round(total, 4))
        lengths.append(steps)
        successes.append(ok)
    # greedy rollout
    s, path = start, [list(start)]
    for _ in range(H * W):
        if s == goal or s in pits:
            break
        s = move(s, int(np.argmax(Q[s[0], s[1]]))) if not slip else _det_move(s, int(np.argmax(Q[s[0], s[1]])), H, W, walls)
        path.append(list(s))
    grid = np.zeros((H, W), dtype=np.uint8)
    for r, c in walls:
        grid[r, c] = 1
    for r, c in pits:  # BFS reference must avoid pits too
        grid[r, c] = 1
    shortest = bfs_length(grid, start, goal)
    policy = ["".join("#" if (r, c) in walls else "G" if (r, c) == goal else "X" if (r, c) in pits else ARROWS[int(np.argmax(Q[r, c]))]
                      for c in range(W)) for r in range(H)]
    window = max(1, episodes // 10)
    return {"returns": returns, "lengths": lengths,
            "success_rate_last": float(np.mean(successes[-window:])), "greedy_path": path,
            "greedy_reaches_goal": tuple(path[-1]) == goal, "greedy_steps": len(path) - 1, "shortest_steps": shortest,
            "policy": policy, "world": {**w, "walls": [list(x) for x in walls], "pits": [list(x) for x in pits]}}


def _det_move(s, a, H, W, walls):
    r, c = s[0] + ACTIONS[a][0], s[1] + ACTIONS[a][1]
    if not (0 <= r < H and 0 <= c < W) or (r, c) in walls:
        return s
    return (r, c)
