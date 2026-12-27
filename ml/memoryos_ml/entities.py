"""Named entity recognition and concept extraction.

spaCy supplies people, organisations, places, works and dates. General-purpose NER does not
recognise domain concepts ("gradient descent"), so those are mined from noun phrases and
ranked by frequency, phrase length and emphasis, in the spirit of C-value.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

ENTITY_TYPES = {
    "PERSON": "person",
    "ORG": "organisation",
    "GPE": "place",
    "LOC": "place",
    "FAC": "place",
    "EVENT": "event",
    "WORK_OF_ART": "work",
    "PRODUCT": "concept",
    "LAW": "work",
    "NORP": None,
}

_GENERIC = set(
    """
    addition amount amounts answer answers anything approach approaches area areas author
    authors bottom case cases change changes chapter combination data day days detail details
    difference differences document documents effect effects end everything example examples
    fact facts few figure form forms goal goals group groups hand hands hour hours idea ideas
    information input inputs it item items kind kinds level levels life line lines lot main
    majority many method methods minute minutes month months name names note notes nothing
    number numbers one ones order other others output outputs page pages part parts people
    person place places point points practice problem problems process processes purpose
    question questions range reason reasons result results second seconds section set sets
    several side sides someone something source sources start step steps subject subjects
    system systems table technique techniques term terms that these they thing things this
    those time times today today's tomorrow top topic topics type types use user users uses
    value values variety way ways week weeks what which who word words work world year years
    yesterday
    """.split()
)
# Too vague alone, but meaningful with a modifier ("learning rate", "sequence length").
_GENERIC_ALONE = _GENERIC | set(
    """
    advantage afternoon aspect average behaviour benefit benefits choice choices column columns
    compromise condition copy cost costs count direction disadvantage evening experience
    feature fraction gap guess guide half height issue issues length list lists maximum measure
    minimum moment morning night option pair pairs paragraph percent percentage piece pieces
    position property quarter rate reading role row rows rule rules searching sentence
    sentences series share sign situation size speed splitting standard statement structure sum
    task tasks text total version versions width
    """.split()
)
# Third-person verbs the tagger sometimes reads as plural nouns ("Dropout prevents ...").
_VERB_TAILS = set(
    """
    absorbs allows assigns becomes builds causes changes combines computes concentrates
    contains controls converts creates delays depends describes explains falls gathers gives
    happens helps holds improves includes increases influences keeps leads learns makes means
    measures needs occurs oscillates prevents produces provides reduces releases requires
    rewards rises runs shows stores supports takes uses works
    """.split()
)
_EDGE_POS = {"DET", "PRON", "NUM", "ADV", "PUNCT", "SYM", "PART", "ADP", "CCONJ", "SCONJ", "SPACE"}
_WEAK_ADJ = set(
    """
    absorbed abundant actual additional appropriate bad basic best better big certain cheap
    classic clear close cold common consistent correct crucial current decreasing different
    difficult direct early easy enough entire essential expensive extra extracted famous fast
    fastest few final first full further general good great hard healthy high higher hot huge
    important increasing individual key large last late least less little long low lower main
    major many minor modern more most much multiple necessary new next nice normal obvious
    ordinary original other overall own particular past poor popular possible previous real
    recent remaining rest right same second separate several short similar simple single slow
    slowest small specific strong such sufficient suitable third tiny typical useful usual
    various wasteful weak whole worst wrong
    """.split()
)


@dataclass
class ExtractedEntity:
    name: str
    norm: str
    type: str
    count: int = 0
    score: float = 0.0
    chunk_counts: Counter = field(default_factory=Counter)


def normalise(name: str) -> str:
    """Canonical key: lower case, no possessive, singular final word, no punctuation."""
    s = re.sub(r"[’']s\b", "", name.lower())
    s = re.sub(r"[^\w\s+#./-]", " ", s)
    s = re.sub(r"[-_/]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .")
    words = s.split()
    if words:
        words[-1] = _singular(words[-1])
    return " ".join(words)


def _singular(w: str) -> str:
    if len(w) <= 3 or w.endswith(("ss", "us", "is", "ics", "ous", "as")):
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("ches", "shes", "xes", "sses", "zes")):
        return w[:-2]
    return w[:-1] if w.endswith("s") else w


def trim_phrase(tokens):
    """Drop determiners, weak adjectives and stray punctuation from the ends of a phrase."""
    toks = list(tokens)
    while toks and (toks[0].pos_ in _EDGE_POS or toks[0].is_stop or toks[0].lower_ in _WEAK_ADJ):
        toks.pop(0)
    while toks and (
        toks[-1].pos_ in _EDGE_POS
        or toks[-1].is_punct
        or (len(toks) > 1 and toks[-1].lower_ in _VERB_TAILS)
    ):
        toks.pop()
    return toks


def bare_concepts(doc):
    """One-word concepts that noun chunking misses.

    These are gerunds used as nouns ("overfitting"), and sentence subjects that the tagger does
    not recognise as nouns ("Dropout switches off ...").
    """
    chunked = {t.i for nc in doc.noun_chunks for t in nc}
    for t in doc:
        if t.lower_ in _GENERIC_ALONE or t.is_stop or not t.is_alpha:
            continue
        if t.tag_ == "VBG":
            if (
                len(t) > 6
                and t.dep_ in {"nsubj", "nsubjpass", "dobj", "pobj", "conj", "attr", "xcomp"}
                and not any(c.dep_ in {"dobj", "advmod", "aux"} for c in t.children)
            ):
                yield t
        elif (
            len(t) > 4
            and t.i not in chunked
            and t.dep_ in {"nsubj", "nsubjpass"}
            and t.pos_ in {"NOUN", "PROPN", "ADJ"}
        ):
            yield t


def _swallowed_verb(sent) -> bool:
    """A finished sentence without a verb: the tagger has read it as part of a noun phrase.

    "The loss oscillates." must not become the concept "loss oscillates".
    """
    return sent.text.rstrip().endswith((".", "!", "?")) and not any(
        t.pos_ in {"VERB", "AUX"} for t in sent
    )


def _concept_from_chunk(nc):
    toks = trim_phrase(nc)
    if not toks or len(toks) > 4:
        return None
    if toks[-1].pos_ not in {"NOUN", "PROPN", "X", "ADJ", "VERB"}:
        return None
    if any(t.is_punct and t.text not in {"-", "/"} or t.pos_ == "CCONJ" for t in toks):
        return None
    if len(toks) > 1 and _swallowed_verb(nc.sent):
        return None
    text = nc.doc[toks[0].i : toks[-1].i + 1].text.strip()
    if len(text) < 3 or "\n" in text or not re.search(r"[A-Za-z]{2}", text):
        return None
    if re.search(r"[<>{}|=@\\]|https?:", text):
        return None
    if len(toks) == 1 and (toks[0].lemma_.lower() in _GENERIC_ALONE or toks[0].is_stop):
        return None
    if toks[-1].lemma_.lower() in _GENERIC and len(toks) < 3:
        return None
    return text


def display_name(variants: Counter) -> str:
    """Prefer the commonest surface form; title-case plain lower-case concepts."""
    best = max(variants.items(), key=lambda kv: (kv[1], kv[0] != kv[0].lower(), -len(kv[0])))[0]
    best = re.sub(r"\s+", " ", best).strip()
    if best[1:] == best[1:].lower():
        return " ".join(w if len(w) <= 2 else w[0].upper() + w[1:] for w in best.split())
    return best[0].upper() + best[1:]


def extract_entities(
    docs, headings: list[str | None] | None = None, limit: int = 60
) -> list[ExtractedEntity]:
    """Entities and concepts across the parsed chunks of one document, best first."""
    found: dict[str, ExtractedEntity] = {}
    surface: dict[str, Counter] = defaultdict(Counter)
    heading_text = " ".join(normalise(h) for h in (headings or []) if h)

    def add(text: str, kind: str, i: int) -> None:
        norm = normalise(text)
        if len(norm) < 2 or norm.isdigit():
            return
        ent = found.get(norm)
        if ent is None:
            ent = found[norm] = ExtractedEntity(name=text, norm=norm, type=kind)
        elif ent.type == "concept" and kind != "concept":
            ent.type = kind
        ent.count += 1
        ent.chunk_counts[i] += 1
        surface[norm][text] += 1

    for i, doc in enumerate(docs):
        covered: set[int] = set()
        for e in doc.ents:
            kind = ENTITY_TYPES.get(e.label_)
            text = re.sub(r"^(the|a|an)\s+", "", e.text.strip(), flags=re.I)
            if kind is None or "\n" in text or not re.search(r"[A-Za-z]{2}", text):
                continue
            # The small NER model over-predicts ORG and PERSON on technical terms and acronyms.
            if kind in {"organisation", "person", "place"} and _looks_like_concept(e, kind):
                kind = "concept"
            if kind == "person" and len(text.split()) > 4:
                continue
            add(text, kind, i)
            covered.update(range(e.start, e.end))
        for nc in doc.noun_chunks:
            if any(t.i in covered for t in nc):
                continue
            text = _concept_from_chunk(nc)
            if text:
                add(text, "concept", i)
                covered.update(t.i for t in nc)
        for t in bare_concepts(doc):
            if t.i not in covered:
                add(t.text, "concept", i)

    for norm, ent in found.items():
        ent.name = display_name(surface[norm])
        words = len(norm.split())
        nested = sum(1 for other in found if other != norm and f" {norm} " in f" {other} ")
        score = math.log2(1 + words) * (1 + math.log(ent.count)) + 0.25 * min(nested, 4)
        if ent.type != "concept":
            score += 0.75
        if f" {norm} " in f" {heading_text} ":
            score += 1.0
        ent.score = round(score, 4)

    kept = [
        e
        for e in found.values()
        if e.type != "concept"
        or e.count > 1
        or e.score >= 3.3  # in a heading
        # A long phrase seen once is more often a parsing slip than a concept.
        or (len(e.norm.split()) < 4 and (len(e.norm) >= 9 or " " in e.norm or e.score >= 1.5))
    ]
    kept.sort(key=lambda e: (-e.score, e.norm))
    return kept[:limit]


def _looks_like_concept(ent, kind: str) -> bool:
    text = ent.text.strip()
    if len(ent) == 1 and not _capitalised_mid_sentence(ent):
        return True
    if kind == "person":
        # Real names are capitalised words of proper-noun tokens.
        return not all(t.pos_ == "PROPN" and t.text[:1].isupper() for t in ent) or (
            len(ent) == 1 and text.isupper()
        )
    if kind == "place":
        return text.isupper() and len(text) > 2 and text not in {"USA", "UAE"}
    if text.isupper() and len(text) <= 6:
        return True
    # Organisation names are proper nouns throughout.
    return any(t.pos_ in {"NOUN", "ADJ", "VERB"} for t in ent)


def _capitalised_mid_sentence(ent) -> bool:
    """Whether a one-word name keeps its capital inside a sentence and takes no article.

    "Arabica is grown ..." is capitalised only because it comes first, and "the Moon" is no person.
    """
    word = ent.text
    return any(
        t.text == word and not t.is_sent_start and t.nbor(-1).lower_ not in {"the", "a", "an"}
        for t in ent.doc
        if t.i > 0
    )


def acronyms(text: str) -> dict[str, str]:
    """Normalised acronym -> normalised long form, for patterns like "long form (LF)"."""
    out: dict[str, str] = {}
    for m in re.finditer(r"\(([A-Z][A-Za-z]{1,7}s?)\)", text):
        short = m.group(1).rstrip("s")
        letters = short.lower()
        words = re.findall(r"[A-Za-z]+", text[max(0, m.start() - 100) : m.start()])
        candidate = words[-len(letters) :]
        if len(candidate) == len(letters) and all(
            w[0].lower() == c for w, c in zip(candidate, letters, strict=True)
        ):
            out[normalise(short)] = normalise(" ".join(candidate))
    return out
