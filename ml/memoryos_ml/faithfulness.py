"""Checking an answer against its sources, sentence by sentence."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .chunking import split_sentences

SUPPORT_THRESHOLD = 0.5


@dataclass(frozen=True)
class SentenceCheck:
    text: str
    supported: bool
    score: float
    source: int | None  # index into the sources, best match


def strip_markers(text: str) -> str:
    return re.sub(r"\s*\[\d+(?:\s*,\s*\d+)*\]", "", text).strip()


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _numbers_covered(claim: str, source: str) -> bool:
    nums = set(re.findall(r"\d+(?:[.,]\d+)*", claim))
    return all(n in source for n in nums)


def _windows(source: str) -> list[str]:
    """Single sentences and adjacent pairs: NLI models are trained on short premises."""
    sents = [source[s:e] for s, e in split_sentences(source)]
    return sents + [f"{a} {b}" for a, b in zip(sents, sents[1:], strict=False)]


def check_answer(nli, answer: str, sources: list[str]) -> list[SentenceCheck]:
    """Entailment of each answer sentence by its best-matching source window.

    A verbatim quotation passes without the model. A claim containing a figure absent from the
    source fails regardless of the model, which is weak on numbers.
    """
    lines = [ln for ln in answer.splitlines() if ln.strip()]
    sentences = [strip_markers(ln[s:e]) for ln in lines for s, e in split_sentences(ln)]
    sentences = [re.sub(r"^([-*•]|\d+[.)])\s+", "", s) for s in sentences]
    sentences = [s for s in sentences if len(s.split()) >= 3]
    windows = [(i, w) for i, src in enumerate(sources) for w in _windows(src)]
    window_tokens = [_tokens(w) for _, w in windows]
    squashed = [re.sub(r"\s+", " ", s) for s in sources]

    results: list[SentenceCheck | None] = [None] * len(sentences)
    pairs, owners = [], []
    for si, sent in enumerate(sentences):
        exact = next((i for i, s in enumerate(squashed) if sent.rstrip(".") in s), None)
        if exact is not None:
            results[si] = SentenceCheck(sent, True, 1.0, exact)
            continue
        toks = _tokens(sent)
        ranked = sorted(
            range(len(windows)),
            key=lambda w: -len(toks & window_tokens[w]) / (len(toks) or 1),
        )[:8]
        for w in ranked:
            pairs.append((windows[w][1], sent))
            owners.append((si, w))
    if pairs:
        probs = nli(pairs)[:, 1]
        best: dict[int, tuple[float, int]] = {}
        for (si, w), p in zip(owners, probs, strict=True):
            score = float(p) if _numbers_covered(sentences[si], windows[w][1]) else 0.0
            if si not in best or score > best[si][0]:
                best[si] = (score, windows[w][0])
        for si, (score, src) in best.items():
            results[si] = SentenceCheck(
                sentences[si], score >= SUPPORT_THRESHOLD, round(score, 4), src
            )
    return [
        r if r is not None else SentenceCheck(sentences[i], False, 0.0, None)
        for i, r in enumerate(results)
    ]
