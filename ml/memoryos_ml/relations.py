"""Relationship extraction from dependency parses.

Three sources, in descending order of confidence:
  1. copular definitions   "X is a type of Y"           -> Y includes X
  2. verbs and enumerations "X includes A, B and C"     -> X includes A | B | C
  3. sentences that mention both, when that recurs or the two are close in meaning -> related_to
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations

import numpy as np

from .entities import normalise, trim_phrase

MIN_CLOSENESS = 0.40
RELATION_TYPES = (
    "includes",
    "uses",
    "requires",
    "causes",
    "improves",
    "reduces",
    "created_by",
    "works_at",
    "part_of",
    "contrasts_with",
    "related_to",
)

_VERBS = {
    "include": "includes",
    "contain": "includes",
    "comprise": "includes",
    "encompass": "includes",
    "cover": "includes",
    "use": "uses",
    "employ": "uses",
    "apply": "uses",
    "combine": "uses",
    "leverage": "uses",
    "require": "requires",
    "need": "requires",
    "cause": "causes",
    "produce": "causes",
    "create": "causes",
    "trigger": "causes",
    "improve": "improves",
    "increase": "improves",
    "strengthen": "improves",
    "enhance": "improves",
    "reduce": "reduces",
    "prevent": "reduces",
    "decrease": "reduces",
    "lower": "reduces",
    "limit": "reduces",
}
_PREP_VERBS = {
    ("depend", "on"): "requires",
    ("rely", "on"): "requires",
    ("build", "on"): "requires",
    ("consist", "of"): "includes",
    ("lead", "to"): "causes",
    ("result", "in"): "causes",
    ("work", "at"): "works_at",
    ("work", "for"): "works_at",
    ("differ", "from"): "contrasts_with",
}
# Passive verbs with an agent: "X was developed by Y"
_AGENT_VERBS = {"develop", "create", "propose", "invent", "introduce", "write", "design", "found"}
_KIND_NOUNS = {"type", "kind", "form", "branch", "subset", "subfield", "category", "example"}


@dataclass(frozen=True)
class ExtractedRelation:
    source: str  # normalised entity name
    target: str
    type: str
    confidence: float
    sentence: str
    chunk: int


def _with_conjuncts(token):
    out = [token]
    for child in token.children:
        if child.dep_ == "conj" and (child.pos_ in {"NOUN", "PROPN"} or child.tag_ == "VBG"):
            out.extend(_with_conjuncts(child))
    return out


class _Linker:
    """Maps a noun token onto a known entity by its enclosing noun phrase."""

    def __init__(self, doc, known: set[str]):
        self.known = known
        self.by_token = {}
        for nc in doc.noun_chunks:
            for t in nc:
                self.by_token[t.i] = nc

    def link(self, token) -> str | None:
        nc = self.by_token.get(token.i)
        if nc is None:
            norm = normalise(token.text)
            return norm if norm in self.known else None
        toks = trim_phrase(nc)
        # Longest known suffix wins: "a deep neural network" -> "neural network".
        for i in range(len(toks)):
            norm = normalise(" ".join(t.text for t in toks[i:]))
            if norm in self.known:
                return norm
        return None

    def link_all(self, token) -> list[str]:
        names = [self.link(t) for t in _with_conjuncts(token)]
        return [n for n in names if n]


def _negated(verb) -> bool:
    return any(c.dep_ == "neg" for c in verb.children)


def _pobjs(prep):
    return [c for c in prep.children if c.dep_ == "pobj"]


def extract_relations(
    docs, known: set[str], vectors: dict[str, np.ndarray] | None = None, max_related: int = 40
) -> list[ExtractedRelation]:
    """`vectors` holds a unit-length embedding per entity name and is optional."""
    out: list[ExtractedRelation] = []
    pair_counts: Counter = Counter()
    pair_example: dict[tuple[str, str], tuple[str, int]] = {}
    entity_sents: Counter = Counter()
    n_sents = 0

    def emit(src, dst, kind, conf, sent, i):
        if src and dst and src != dst:
            out.append(ExtractedRelation(src, dst, kind, conf, sent.text.strip(), i))

    for i, doc in enumerate(docs):
        linker = _Linker(doc, known)
        for sent in doc.sents:
            n_sents += 1
            present = sorted({n for t in sent if (n := linker.link(t))})
            entity_sents.update(present)
            for a, b in combinations(present, 2):
                pair_counts[a, b] += 1
                pair_example.setdefault((a, b), (sent.text.strip(), i))

            for tok in sent:
                # "algorithms such as A, B and C"
                if tok.lower_ == "as" and tok.dep_ == "prep" and tok.i > 0:
                    if tok.nbor(-1).lower_ == "such" and tok.head.pos_ in {"NOUN", "PROPN"}:
                        head = linker.link(tok.head)
                        for obj in _pobjs(tok):
                            for name in linker.link_all(obj):
                                emit(head, name, "includes", 0.8, sent, i)
                if tok.pos_ not in {"VERB", "AUX"} or _negated(tok):
                    continue
                subjects = [
                    n
                    for c in tok.children
                    if c.dep_ in {"nsubj", "nsubjpass"}
                    for n in linker.link_all(c)
                ]
                if not subjects:
                    continue
                if tok.lemma_ == "be":
                    _copular(tok, subjects, linker, emit, sent, i)
                    continue
                passive = any(c.dep_ == "nsubjpass" for c in tok.children)
                lemma = tok.lemma_.lower()
                for c in tok.children:
                    if passive and c.dep_ == "agent":
                        for obj in _pobjs(c):
                            for name in linker.link_all(obj):
                                for s in subjects:
                                    if lemma in _AGENT_VERBS:
                                        emit(s, name, "created_by", 0.8, sent, i)
                                    elif lemma in _VERBS:
                                        emit(name, s, _VERBS[lemma], 0.7, sent, i)
                    elif not passive and c.dep_ in {"dobj", "xcomp"} and lemma in _VERBS:
                        for name in linker.link_all(c):
                            for s in subjects:
                                emit(s, name, _VERBS[lemma], 0.75, sent, i)
                    elif c.dep_ == "prep" and (lemma, c.lower_) in _PREP_VERBS:
                        for obj in _pobjs(c):
                            for name in linker.link_all(obj):
                                for s in subjects:
                                    emit(s, name, _PREP_VERBS[lemma, c.lower_], 0.75, sent, i)

    typed = {frozenset((r.source, r.target)) for r in out}
    related = []
    for (a, b), n in pair_counts.items():
        if frozenset((a, b)) in typed:
            continue
        npmi = _npmi(n, entity_sents[a], entity_sents[b], n_sents)
        close = float(vectors[a] @ vectors[b]) if vectors else 0.0
        # One shared sentence is enough only when the two also mean related things.
        if (n >= 2 and npmi > 0.2) or close >= MIN_CLOSENESS:
            text, i = pair_example[a, b]
            conf = round(min(0.65, 0.3 + 0.2 * max(npmi, close) + 0.05 * n), 3)
            related.append(ExtractedRelation(a, b, "related_to", conf, text, i))
    related.sort(key=lambda r: -r.confidence)
    return _dedupe(out) + related[:max_related]


def _copular(tok, subjects, linker, emit, sent, i) -> None:
    for attr in (c for c in tok.children if c.dep_ == "attr"):
        if attr.lemma_.lower() in _KIND_NOUNS:
            for prep in (c for c in attr.children if c.lower_ == "of"):
                for obj in _pobjs(prep):
                    parent = linker.link(obj)
                    for s in subjects:
                        emit(parent, s, "includes", 0.9, sent, i)
        elif attr.lemma_.lower() in {"part", "component", "element"}:
            for prep in (c for c in attr.children if c.lower_ == "of"):
                for obj in _pobjs(prep):
                    for s in subjects:
                        emit(s, linker.link(obj), "part_of", 0.85, sent, i)
        else:
            parent = linker.link(attr)
            for s in subjects:
                emit(parent, s, "includes", 0.7, sent, i)


def _npmi(n_ab: int, n_a: int, n_b: int, n: int) -> float:
    p_ab = n_ab / n
    if p_ab >= 1:
        return 1.0
    return math.log(p_ab / ((n_a / n) * (n_b / n))) / -math.log(p_ab)


def _dedupe(rels: list[ExtractedRelation]) -> list[ExtractedRelation]:
    best: dict[tuple, ExtractedRelation] = defaultdict()
    for r in rels:
        key = (r.source, r.target, r.type, r.chunk)
        if key not in best or best[key].confidence < r.confidence:
            best[key] = r
    return list(best.values())
