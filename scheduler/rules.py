"""Dispatching rules (EDD, SPT, CR, SMART) for operation prioritization."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import config


@dataclass(frozen=True)
class Candidate:
    """An eligible operation awaiting machine assignment."""

    job_id: str
    op_seq: int
    machine_type: str
    duration_hours: float
    priority: int
    deadline_h: float
    remaining_h: float


def _min_max_norm(values: list[float]) -> list[float]:
    """Normalize values to [0.0, 1.0], returning 0.0 if all values are equal."""
    if not values:
        return []
    low = min(values)
    high = max(values)
    span = high - low
    if span == 0.0:
        return [0.0 for _ in values]
    return [(v - low) / span for v in values]


def _order_edd(candidates: list[Candidate], now: float) -> list[Candidate]:
    del now
    return sorted(candidates, key=lambda c: (c.deadline_h, c.job_id, c.op_seq))


def _order_spt(candidates: list[Candidate], now: float) -> list[Candidate]:
    del now
    return sorted(candidates, key=lambda c: (c.duration_hours, c.job_id, c.op_seq))


def _order_cr(candidates: list[Candidate], now: float) -> list[Candidate]:
    return sorted(
        candidates,
        key=lambda c: ((c.deadline_h - now) / c.remaining_h, c.job_id, c.op_seq),
    )


def _order_smart(candidates: list[Candidate], now: float) -> list[Candidate]:
    weights = config.SMART_WEIGHTS
    slacks = [c.deadline_h - now - c.remaining_h for c in candidates]
    remainings = [c.remaining_h for c in candidates]
    slack_norms = _min_max_norm(slacks)
    rem_norms = _min_max_norm(remainings)

    scored: list[tuple[float, str, int, Candidate]] = []
    for c, s_norm, r_norm in zip(candidates, slack_norms, rem_norms):
        p_norm = (c.priority - 1) / 2.0
        score = (
            weights["priority"] * p_norm
            + weights["slack"] * s_norm
            + weights["remaining"] * r_norm
        )
        scored.append((score, c.job_id, c.op_seq, c))

    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored]


_RULE_DISPATCH: dict[str, Callable[[list[Candidate], float], list[Candidate]]] = {
    "EDD": _order_edd,
    "SPT": _order_spt,
    "CR": _order_cr,
    "SMART": _order_smart,
}


def order_candidates(
    rule_name: str,
    candidates: list[Candidate],
    now: float,
) -> list[Candidate]:
    """Order candidate operations from most urgent to least urgent."""
    if rule_name not in _RULE_DISPATCH:
        raise ValueError(
            f"Unknown rule '{rule_name}'. Expected one of: "
            f"{', '.join(config.RULE_NAMES)}."
        )
    return _RULE_DISPATCH[rule_name](candidates, now)
