"""Topic clustering over chunk embeddings, labelled with class-based TF-IDF."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np


@dataclass
class Topic:
    label: str
    keywords: list[str]
    members: list[int]
    centroid: np.ndarray
    cohesion: float


def cluster_topics(
    vectors: np.ndarray, concepts: list[list[str]], max_topics: int = 24
) -> list[Topic]:
    """Group chunks into topics.

    Average-linkage agglomerative clustering on cosine distance. The number of topics is chosen
    by silhouette, so it follows the data. `concepts[i]` lists the concept names in chunk i.
    """
    n = len(vectors)
    if n < 3:
        return []
    labels = _best_partition(vectors, max_topics)

    clusters: dict[int, list[int]] = {}
    for i, lab in enumerate(labels):
        clusters.setdefault(int(lab), []).append(i)

    tf = {k: Counter(c for i in m for c in set(concepts[i])) for k, m in clusters.items()}
    total = Counter()
    for counts in tf.values():
        total.update(counts)
    average = sum(total.values()) / max(len(clusters), 1)

    topics = []
    for k, members in clusters.items():
        if len(members) < 2:
            continue
        size = sum(tf[k].values()) or 1
        ranked = sorted(
            tf[k],
            key=lambda c: (-(tf[k][c] / size) * math.log(1 + average / total[c]), c),
        )
        if not ranked:
            continue
        centroid = vectors[members].mean(axis=0)
        centroid /= np.linalg.norm(centroid) + 1e-9
        topics.append(
            Topic(
                label=ranked[0],
                keywords=ranked[:6],
                members=members,
                centroid=centroid,
                cohesion=round(float((vectors[members] @ centroid).mean()), 4),
            )
        )
    topics.sort(key=lambda t: -len(t.members))
    return topics


def _best_partition(vectors: np.ndarray, max_topics: int) -> np.ndarray:
    from scipy.cluster.hierarchy import fcluster, linkage
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score

    n = len(vectors)
    upper = min(max_topics, n - 1, max(2, int(math.sqrt(n) * 2)))
    # One linkage tree serves every candidate k. It is quadratic in memory, so very large
    # libraries fall back to k-means.
    tree = linkage(vectors, method="average", metric="cosine") if n <= 4000 else None
    best, best_score = np.zeros(n, dtype=int), 0.02
    for k in range(2, upper + 1):
        if tree is not None:
            labels = fcluster(tree, k, criterion="maxclust")
        else:
            labels = KMeans(k, n_init=1, random_state=0).fit_predict(vectors)
        if not 1 < len(set(labels)) < n:
            continue
        score = silhouette_score(
            vectors, labels, metric="cosine", sample_size=min(n, 1000), random_state=0
        )
        if score > best_score:
            best, best_score = labels, score
    return best
