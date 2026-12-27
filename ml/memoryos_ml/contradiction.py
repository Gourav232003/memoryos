"""Contradiction detection with natural language inference.

An NLI model alone fires on unrelated sentences, because it was trained on pairs that describe
the same scene. Pairs are therefore filtered first: they must be semantically close and share
grammatical subjects ("Dropout prevents X" says nothing against "Regularisation reduces X").
Both directions must then agree.
"""

from __future__ import annotations

import re

import numpy as np

MIN_SIMILARITY = 0.55
THRESHOLD = 0.80

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _content(tokens) -> set[str]:
    return {t.lemma_.lower() for t in tokens if t.is_alpha and not t.is_stop and len(t) > 1}


def _subject_words(doc) -> set[str]:
    words: set[str] = set()
    for t in doc:
        if t.dep_ in {"nsubj", "nsubjpass"} and t.head.dep_ in {"ROOT", "conj", "ccomp"}:
            words |= _content(t.subtree)
    return words


def comparable(doc_a, doc_b) -> bool:
    """True when each statement's subject is something the other statement talks about."""
    subj_a, subj_b = _subject_words(doc_a), _subject_words(doc_b)
    if not subj_a or not subj_b:
        # Fragments and first-person statements: fall back to general overlap.
        a, b = _content(doc_a), _content(doc_b)
        return len(a & b) >= 0.75 * max(1, min(len(a), len(b)))
    return len(subj_a & subj_b) >= 0.5 * min(len(subj_a), len(subj_b))


def contradiction_scores(nli, pairs: list[tuple[str, str]]) -> np.ndarray:
    """Score in [0, 1] per pair: the weaker of the two directions, softened by their mean."""
    if not pairs:
        return np.zeros(0, dtype=np.float32)
    probs = nli(pairs + [(b, a) for a, b in pairs])[:, 0]
    forward, backward = probs[: len(pairs)], probs[len(pairs) :]
    return 0.5 * np.minimum(forward, backward) + 0.25 * (forward + backward)


def explain(a: str, b: str) -> str:
    """A short, factual description of where the two statements differ."""
    nums_a, nums_b = set(_NUMBER.findall(a)), set(_NUMBER.findall(b))
    if nums_a != nums_b and nums_a and nums_b:
        return f"Different figures: {', '.join(sorted(nums_a))} against {', '.join(sorted(nums_b))}"
    neg = re.compile(r"\b(not|no|never|cannot|without|n't)\b|n't\b", re.I)
    if bool(neg.search(a)) != bool(neg.search(b)):
        return "One statement negates the other"
    return "The statements cannot both be true"
