"""FSRS-4.5 spaced-repetition scheduler (v0.7.0), pure Python, no dependencies.

Free Spaced Repetition Scheduler, open algorithm (open-spaced-repetition/fsrs4anki,
MIT). Formulas of version 4.5 with its published default weights:

  R(t, S)  = (1 + F·t/S)^C,  C = −0.5, F = 19/81          (R(S, S) = 0.9)
  S0(G)    = w[G−1]                                         first review
  D0(G)    = w4 − (G−3)·w5,  clamped to [1, 10]
  D'(D,G)  = w7·D0(3) + (1−w7)·(D − w6·(G−3)),  clamped     mean reversion
  success  S' = S·(e^w8 · (11−D) · S^−w9 · (e^(w10·(1−R)) − 1) · h · b + 1)
             h = w15 if G = Hard, b = w16 if G = Easy
  lapse    S' = w11 · D^−w12 · ((S+1)^w13 − 1) · e^(w14·(1−R))
  interval I = S/F · (r^(1/C) − 1)   (r = desired retention; I = S at r = 0.9)

Ratings: 1 Again, 2 Hard, 3 Good, 4 Easy. Times are in days.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

W = (0.4872, 1.4003, 3.7145, 13.8206, 5.1618, 1.2298, 0.8975, 0.031, 1.6474, 0.1367,
     1.0461, 2.1072, 0.0793, 0.3246, 1.587, 0.2272, 2.8755)
DECAY = -0.5
FACTOR = 19 / 81
AGAIN, HARD, GOOD, EASY = 1, 2, 3, 4
MAX_INTERVAL_DAYS = 365.0


def _clamp_d(d: float) -> float:
    return min(10.0, max(1.0, d))


def retrievability(elapsed_days: float, stability: float) -> float:
    if stability <= 0:
        return 0.0
    return (1 + FACTOR * max(0.0, elapsed_days) / stability) ** DECAY


def init_difficulty(g: int, w=W) -> float:
    return _clamp_d(w[4] - (g - 3) * w[5])


def next_difficulty(d: float, g: int, w=W) -> float:
    return _clamp_d(w[7] * init_difficulty(GOOD, w) + (1 - w[7]) * (d - w[6] * (g - 3)))


def stability_after_success(d: float, s: float, r: float, g: int, w=W) -> float:
    hard = w[15] if g == HARD else 1.0
    easy = w[16] if g == EASY else 1.0
    return s * (math.exp(w[8]) * (11 - d) * s ** (-w[9]) * (math.exp(w[10] * (1 - r)) - 1) * hard * easy + 1)


def stability_after_lapse(d: float, s: float, r: float, w=W) -> float:
    return w[11] * d ** (-w[12]) * ((s + 1) ** w[13] - 1) * math.exp(w[14] * (1 - r))


def interval_days(s: float, retention: float = 0.9) -> float:
    return min(MAX_INTERVAL_DAYS, max(1.0, s / FACTOR * (retention ** (1 / DECAY) - 1)))


@dataclass
class CardState:
    stability: float = 0.0
    difficulty: float = 0.0
    reps: int = 0
    lapses: int = 0
    last_review: float | None = None  # unix seconds
    due: float | None = None


def review(card: CardState, rating: int, now: float, retention: float = 0.9) -> tuple[CardState, dict]:
    """Apply one rating; returns (new state, log entry). Pure function."""
    if rating not in (AGAIN, HARD, GOOD, EASY):
        raise ValueError("rating must be 1..4")
    if card.reps == 0 or card.last_review is None:
        s, d, r, elapsed = W[rating - 1], init_difficulty(rating), 1.0, 0.0
    else:
        elapsed = max(0.0, (now - card.last_review) / 86400)
        r = retrievability(elapsed, card.stability)
        d = next_difficulty(card.difficulty, rating)
        s = stability_after_lapse(card.difficulty, card.stability, r) if rating == AGAIN \
            else stability_after_success(card.difficulty, card.stability, r, rating)
    ivl = interval_days(s, retention) if rating != AGAIN else min(1.0, interval_days(s, retention))
    new = CardState(stability=s, difficulty=d, reps=card.reps + 1, lapses=card.lapses + (rating == AGAIN),
                    last_review=now, due=now + ivl * 86400)
    return new, {"rating": rating, "elapsed_days": round(elapsed, 3), "retrievability": round(r, 4),
                 "stability": round(s, 4), "difficulty": round(d, 4), "interval_days": round(ivl, 2)}
