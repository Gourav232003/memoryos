"""Ranking metrics. `gains` is the relevance (0 or 1) of each ranked result."""

import math


def precision_at(gains: list[int], k: int) -> float:
    return sum(gains[:k]) / k


def recall_at(gains: list[int], k: int, relevant: int) -> float:
    return sum(gains[:k]) / relevant if relevant else 0.0


def reciprocal_rank(gains: list[int]) -> float:
    return next((1 / i for i, g in enumerate(gains, start=1) if g), 0.0)


def ndcg_at(gains: list[int], k: int, relevant: int) -> float:
    dcg = sum(g / math.log2(i + 1) for i, g in enumerate(gains[:k], start=1))
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, relevant) + 1))
    return dcg / ideal if ideal else 0.0


def mean(values) -> float:
    values = list(values)
    return round(sum(values) / len(values), 4) if values else 0.0


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(p * len(ordered)))], 1)
