"""Personalised concept recommendation.

The interest profile is a recency-weighted mean of what the user has read and asked. Concepts
are scored by how close they are to that profile, how connected they are to what is already
known, and how little has been explored, then diversified with maximal marginal relevance.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

HALF_LIFE_DAYS = 21.0


@dataclass(frozen=True)
class ConceptFeatures:
    id: str
    vector: np.ndarray
    depth: float  # 0 = barely covered, 1 = well covered
    connectivity: float  # share of graph neighbours that are well covered


@dataclass(frozen=True)
class Recommendation:
    id: str
    score: float
    interest: float
    novelty: float
    connectivity: float


def interest_profile(vectors: np.ndarray, ages_days: np.ndarray, weights: np.ndarray) -> np.ndarray:
    decayed = weights * np.power(0.5, np.maximum(ages_days, 0) / HALF_LIFE_DAYS)
    profile = (vectors * decayed[:, None]).sum(axis=0)
    norm = np.linalg.norm(profile)
    return profile / norm if norm > 0 else profile


def recommend(
    profile: np.ndarray, concepts: list[ConceptFeatures], k: int = 8, diversity: float = 0.3
) -> list[Recommendation]:
    if not concepts:
        return []
    matrix = np.stack([c.vector for c in concepts])
    interest = np.clip(matrix @ profile, 0, 1)
    novelty = np.array([1 - c.depth for c in concepts])
    connect = np.array([c.connectivity for c in concepts])
    score = 0.5 * interest + 0.3 * novelty + 0.2 * connect

    chosen: list[int] = []
    remaining = list(range(len(concepts)))
    while remaining and len(chosen) < k:
        if chosen:
            overlap = (matrix[remaining] @ matrix[chosen].T).max(axis=1)
        else:
            overlap = np.zeros(len(remaining))
        mmr = (1 - diversity) * score[remaining] - diversity * overlap
        pick = remaining[int(np.argmax(mmr))]
        chosen.append(pick)
        remaining.remove(pick)
    return [
        Recommendation(
            concepts[i].id,
            round(float(score[i]), 4),
            round(float(interest[i]), 4),
            round(float(novelty[i]), 4),
            round(float(connect[i]), 4),
        )
        for i in chosen
    ]
