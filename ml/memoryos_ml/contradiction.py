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
    return {
        t.lemma_.lower()
        for t in tokens
        if (t.is_alpha or t.like_num) and not t.is_stop and not t.is_punct
    }


def _subject_words(doc) -> set[str]:
    words: set[str] = set()
    for t in doc:
        if t.dep_ in {"nsubj", "nsubjpass"} and t.head.dep_ in {"ROOT", "conj", "ccomp"}:
            words |= _content(t.subtree)
    return words


def _prefixes(doc) -> set[str]:
    """Hyphenated modifiers of the subject that turn it into something else."""
    return {
        t.lower_
        for t in doc[:-1]
        if t.nbor(1).text == "-"
        and any(a.dep_ in {"nsubj", "nsubjpass"} for a in (t, *t.ancestors))
    }


def comparable(doc_a, doc_b) -> bool:
    """True when both statements are about the same thing.

    Subjects must overlap, and must not each carry a distinguishing word the other lacks:
    "light roasts" and "dark roasts" are siblings, not the same subject. Statements built from
    the same words ("A has more X than B", "B has more X than A") always qualify.
    """
    words_a, words_b = _content(doc_a), _content(doc_b)
    if words_a and len(words_a & words_b) >= 0.8 * len(words_a | words_b):
        return True
    subj_a, subj_b = _subject_words(doc_a), _subject_words(doc_b)
    if not subj_a or not subj_b:
        # Fragments and first-person statements: fall back to general overlap.
        return len(words_a & words_b) >= 0.75 * max(1, min(len(words_a), len(words_b)))
    if subj_a - subj_b and subj_b - subj_a:
        return False
    # "Mini-batch gradient descent" is not "batch gradient descent".
    if _prefixes(doc_a) != _prefixes(doc_b):
        return False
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
    only_a, only_b = sorted(nums_a - nums_b), sorted(nums_b - nums_a)
    if only_a and only_b:
        return f"Different figures: {', '.join(only_a)} against {', '.join(only_b)}"
    neg = re.compile(r"\b(not|no|never|cannot|without|n't)\b|n't\b", re.I)
    if bool(neg.search(a)) != bool(neg.search(b)):
        return "One statement negates the other"
    return "The statements cannot both be true"
