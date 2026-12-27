"""Transparent scoring formulas for memories."""

from __future__ import annotations

import math
from collections.abc import Iterable

IMPORTANCE_WEIGHTS = {"salience": 0.40, "breadth": 0.20, "centrality": 0.20, "usage": 0.20}
HALF_LIFE_DAYS = 90.0


def importance(
    salience: float,
    supporting_documents: int,
    centrality: float,
    access_count: int,
    days_since_use: float,
    pinned: bool = False,
) -> float:
    """How much a memory matters, in [0, 1].

    Breadth and usage saturate; usage decays with a half-life of 90 days. A pinned memory never
    drops below 0.9.
    """
    breadth = 1 - math.exp(-(max(supporting_documents, 1) - 1) / 1.5)
    decay = 0.5 ** (max(days_since_use, 0.0) / HALF_LIFE_DAYS)
    usage = (1 - math.exp(-access_count / 4)) * decay
    score = (
        IMPORTANCE_WEIGHTS["salience"] * _clamp(salience)
        + IMPORTANCE_WEIGHTS["breadth"] * breadth
        + IMPORTANCE_WEIGHTS["centrality"] * _clamp(centrality)
        + IMPORTANCE_WEIGHTS["usage"] * usage
    )
    return round(max(score, 0.9) if pinned else _clamp(score), 4)


def confidence(
    support_by_document: Iterable[Iterable[float]],
    contradiction_scores: Iterable[float] = (),
    user_asserted: bool = False,
) -> float:
    """How strongly the evidence supports a memory, in [0, 1].

    Independent documents combine by noisy-OR. Repeats inside one document are strongly
    correlated, so only the best excerpt counts in full and each further one adds a tenth of
    its remaining weight. Open contradictions then discount the total.
    """
    doubt = 1.0
    for scores in support_by_document:
        ordered = sorted((_clamp(s) for s in scores), reverse=True)
        if not ordered:
            continue
        p = ordered[0]
        for extra in ordered[1:]:
            p += (1 - p) * extra * 0.1
        doubt *= 1 - p
    if user_asserted:
        doubt *= 0.2
    score = 1 - doubt
    for c in contradiction_scores:
        score *= 1 - 0.5 * _clamp(c)
    return round(min(_clamp(score), 0.99), 4)


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, float(x)))
