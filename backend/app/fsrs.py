"""FSRS-5 spaced repetition scheduler — pure functions, no dependencies.

Implements the Free Spaced Repetition Scheduler v5 algorithm.
Reference: https://github.com/open-spaced-repetition/fsrs4anki/wiki/The-Algorithm

Rating scale: 1=Again, 2=Hard, 3=Good, 4=Easy
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import exp, pow

# FSRS-5 default parameters (w0..w18)
W = [
    0.4072,
    1.1829,
    3.1262,
    15.4722,  # w0-w3: initial stability per rating
    7.2102,  # w4: difficulty baseline
    0.5316,  # w5: difficulty rating modifier
    1.0651,  # w6: difficulty mean-reversion
    0.0046,  # w7: stability after fail (base)
    1.5071,  # w8: stability after fail (D modifier)
    0.1367,  # w9: stability after fail (S modifier)
    1.0139,  # w10: stability after fail (R modifier)
    2.1059,  # w11: stability growth (base)
    0.0150,  # w12: stability growth (D modifier)
    0.2590,  # w13: stability growth (S modifier)
    2.2697,  # w14: stability growth (R modifier)
    0.2315,  # w15: hard penalty
    2.9898,  # w16: easy bonus
    0.5148,  # w17: short-term stability (STS)
    0.6468,  # w18: short-term stability rating
]

DESIRED_RETENTION = 0.9
DECAY = -0.5
FACTOR = 19 / 81  # (0.9^(1/DECAY) - 1)


@dataclass
class CardState:
    difficulty: float
    stability: float
    reps: int
    lapses: int
    last_review: datetime | None
    due: datetime


@dataclass
class ScheduleResult:
    difficulty: float
    stability: float
    interval_days: int
    due: datetime
    reps: int
    lapses: int


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def initial_difficulty(rating: int) -> float:
    d = W[4] - exp(W[5] * (rating - 1)) + 1
    return _clamp(d, 1.0, 10.0)


def initial_stability(rating: int) -> float:
    return max(W[rating - 1], 0.1)


def retrievability(elapsed_days: float, stability: float) -> float:
    if stability <= 0:
        return 0.0
    return pow(1.0 + FACTOR * elapsed_days / stability, DECAY)


def next_interval(stability: float) -> int:
    interval = stability / FACTOR * (pow(DESIRED_RETENTION, 1.0 / DECAY) - 1)
    return max(1, round(interval))


def next_difficulty(d: float, rating: int) -> float:
    delta = -(W[6] * (rating - 3))
    d_new = d + delta
    # Mean reversion toward w4
    d_new = W[7] * W[4] + (1 - W[7]) * d_new
    return _clamp(d_new, 1.0, 10.0)


def next_stability_success(d: float, s: float, r: float, rating: int) -> float:
    """Stability after a successful recall (rating >= 2)."""
    hard_penalty = W[15] if rating == 2 else 1.0
    easy_bonus = W[16] if rating == 4 else 1.0
    new_s = s * (
        1
        + exp(W[11])
        * (11 - d)
        * pow(s, -W[13])
        * (exp((1 - r) * W[14]) - 1)
        * hard_penalty
        * easy_bonus
    )
    return max(new_s, 0.1)


def next_stability_fail(d: float, s: float, r: float) -> float:
    """Stability after a lapse (rating == 1)."""
    new_s = W[11] * pow(d, -W[12]) * (pow(s + 1, W[13]) - 1) * exp((1 - r) * W[14])
    return _clamp(new_s, 0.1, s)


def schedule(state: CardState, rating: int, now: datetime | None = None) -> ScheduleResult:
    """Core scheduling: given current card state and a rating, return the new state."""
    now = now or datetime.now(UTC)
    rating = _clamp(rating, 1, 4)

    if state.reps == 0:
        d = initial_difficulty(rating)
        s = initial_stability(rating)
        lapses = 1 if rating == 1 else state.lapses
        reps = state.reps + 1
    else:
        elapsed = (now - state.last_review).total_seconds() / 86400 if state.last_review else 0
        r = retrievability(elapsed, state.stability)
        d = next_difficulty(state.difficulty, rating)

        if rating == 1:
            s = next_stability_fail(d, state.stability, r)
            lapses = state.lapses + 1
        else:
            s = next_stability_success(d, state.stability, r, rating)
            lapses = state.lapses

        reps = state.reps + 1

    interval = next_interval(s)
    due = now + timedelta(days=interval)

    return ScheduleResult(
        difficulty=round(d, 4),
        stability=round(s, 4),
        interval_days=interval,
        due=due,
        reps=reps,
        lapses=lapses,
    )


def rating_from_correctness(correct: bool, elapsed_days: float, stability: float) -> int:
    """Map a binary correct/incorrect answer to an FSRS rating (1-4).

    Uses elapsed time relative to stability to gauge difficulty:
    - Incorrect → 1 (Again)
    - Correct & overdue (reviewed well past due) → 3 (Good) — harder recall
    - Correct & on time → 3 (Good)
    - Correct & early (well before due) → 4 (Easy)
    """
    if not correct:
        return 1

    if stability <= 0:
        return 3

    ratio = elapsed_days / stability if stability > 0 else 1.0
    if ratio < 0.5:
        return 4  # Easy — recalled well before due
    return 3  # Good
