"""Selecting the sentences of a document worth remembering.

A candidate must stand alone (no dangling pronoun, a finite verb, reasonable length). The
survivors are ranked by salience: closeness to the document's meaning, entity density,
definitional or quantitative content, and position.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .entities import normalise

_DEFINITION = re.compile(
    r"\b(is|are) (a|an|the)\b|\b(refers to|is defined as|is called|are called|means|stands for)\b",
    re.I,
)
_FIRST_PERSON = re.compile(r"\b(I|I'm|I've|my|me|we|our)\b", re.I)
_PREFERENCE = re.compile(
    r"\b(I|we)\s+(really\s+|also\s+)?(prefer|like|love|hate|dislike|enjoy|want|need|plan|always|never)\b"
    r"|\bmy (favou?rite|goal|preference|exam|interview|deadline|birthday|job|project)\b",
    re.I,
)
_CAUSAL = re.compile(
    r"\b(because|therefore|causes?|leads? to|results? in|prevents?|requires?|depends? on)\b", re.I
)
_DANGLING = re.compile(
    r"^(this|that|these|those|it|they|he|she|such|here|there|however|but|and|so|then|also|thus"
    r"|instead|for example|for instance|in contrast|similarly|the (former|latter|result|other"
    r"|same|idea|key|goal|reason|problem|second|first))\b",
    re.I,
)
_YEAR = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


@dataclass
class CandidateMemory:
    text: str
    kind: str
    salience: float
    chunk: int
    entities: list[str]
    event_date: str | None
    embedding: np.ndarray | None = None


def classify(sentence) -> tuple[str, str | None]:
    """Return (kind, date expression)."""
    text = sentence.text
    if _PREFERENCE.search(text):
        return "preference", None
    dates = [e.text for e in sentence.ents if e.label_ == "DATE" and _YEAR.search(e.text)]
    if dates and any(t.tag_ == "VBD" or t.dep_ == "auxpass" for t in sentence):
        return "event", dates[0]
    if _DEFINITION.search(text) and any(t.dep_ == "attr" for t in sentence):
        return "definition", None
    return "fact", None


def is_self_contained(sentence) -> bool:
    text = sentence.text.strip()
    words = len(text.split())
    if words < 6 or words > 60 or _DANGLING.match(text) or text.endswith(("?", ":")):
        return False
    if not text.endswith((".", "!", '"', "”", ")")):
        return False
    has_subject = any(t.dep_ in {"nsubj", "nsubjpass", "csubj"} for t in sentence)
    has_verb = any(
        t.pos_ in {"VERB", "AUX"} and t.morph.get("VerbForm") != ["Ger"] for t in sentence
    )
    return has_subject and has_verb


def extract_memories(
    docs, known_entities: dict[str, float], embed, per_100_words: float = 4.0, cap: int = 60
) -> list[CandidateMemory]:
    """`known_entities` maps normalised names to their extraction score."""
    candidates: list[CandidateMemory] = []
    seen: set[str] = set()
    total_words = 0
    n_chunks = max(len(docs), 1)
    top = max(known_entities.values(), default=1.0)
    for i, doc in enumerate(docs):
        total_words += len(doc.text.split())
        for sent in doc.sents:
            text = re.sub(r"\s+", " ", sent.text).strip()
            text = re.sub(r"^([-*+•]|\d+[.)])\s+", "", text)
            key = text.lower()
            if key in seen or not is_self_contained(sent):
                continue
            seen.add(key)
            padded = f" {normalise(text)} "
            ents = [n for n in known_entities if f" {n} " in padded or f" {n}s " in padded]
            kind, date = classify(sent)
            if not ents and kind not in {"preference", "event"}:
                continue
            density = min(1.0, sum(known_entities[n] / top for n in ents) / 2)
            score = 0.35 * density
            score += {"definition": 0.2, "event": 0.15, "preference": 0.2, "fact": 0.0}[kind]
            score += 0.1 if re.search(r"\d", text) else 0.0
            score += 0.1 if _CAUSAL.search(text) else 0.0
            score += 0.05 * (1 - i / n_chunks)
            candidates.append(CandidateMemory(text, kind, score, i, ents, date))
    if not candidates:
        return []

    vectors = embed([c.text for c in candidates])
    centroid = vectors.mean(axis=0)
    centroid /= np.linalg.norm(centroid) + 1e-9
    for c, v in zip(candidates, vectors, strict=True):
        c.embedding = v
        c.salience = round(float(min(1.0, c.salience + 0.3 * max(0.0, float(v @ centroid)))), 4)

    budget = max(6, min(cap, round(total_words / 100 * per_100_words)))
    chosen: list[CandidateMemory] = []
    for c in sorted(candidates, key=lambda c: -c.salience):
        # Skip near-repeats within the same document.
        if any(float(c.embedding @ o.embedding) > 0.9 for o in chosen):
            continue
        chosen.append(c)
        if len(chosen) >= budget:
            break
    return chosen


def conversational_memories(doc) -> list[tuple[str, str]]:
    """Statements a user makes about themselves in chat: (text, kind)."""
    out = []
    for sent in doc.sents:
        text = re.sub(r"\s+", " ", sent.text).strip()
        m = re.match(r"^(please\s+)?(remember|note)( that)?[:,]?\s+(.{6,})$", text, re.I)
        if m:
            out.append((m.group(4)[0].upper() + m.group(4)[1:], "note"))
            continue
        if text.endswith("?") or len(text.split()) < 4 or not _FIRST_PERSON.search(text):
            continue
        if re.match(
            r"^(can|could|would|should|do|does|did|what|how|why|when|where|who)\b", text, re.I
        ):
            continue
        if _PREFERENCE.search(text) or re.search(
            r"\bI('m| am) (a|an|studying|learning|working|preparing|struggling|based|building)\b"
            r"|\bI (work|study|live|struggle)\b",
            text,
            re.I,
        ):
            out.append((text, "preference"))
    return out
