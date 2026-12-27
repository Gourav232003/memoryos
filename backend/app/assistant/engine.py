"""The grounded assistant.

Every factual sentence it returns has been checked against a retrieved source. Progress is
streamed as events; the answer itself is sent once, after checking.
"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound, ProviderError
from app.core.logging import get_logger
from app.db.models import Conversation, Document, Entity, EntityMention, Message, Topic, User
from app.db.session import session_scope
from app.discovery import engine as discovery
from app.ingestion.pipeline import lock_user
from app.ingestion.safety import looks_like_injection
from app.llm import providers
from app.memory import engine as memory
from app.retrieval import engine as retrieval
from app.retrieval.engine import Filters, Hit
from app.retrieval.understanding import ParsedQuery, parse, resolve_follow_up
from app.services.memories import link_entities
from app.services.search import log_event
from memoryos_ml.chunking import in_context, split_sentences
from memoryos_ml.faithfulness import SentenceCheck, check_answer, strip_markers
from memoryos_ml.memories import conversational_memories
from memoryos_ml.models import get_models

from .prompts import INSUFFICIENT, SYSTEM, build

log = get_logger(__name__)

ABSTAIN_BELOW = 0.10  # best source relevance; see docs/EVALUATION.md
WEAK_BELOW = 0.50
SOURCE_FLOOR = 0.02
ABOUT_TOPIC = 0.28  # passage similarity at which a document counts as being about a topic
MAX_SOURCES = 8


@dataclass
class Draft:
    text: str
    sources: list[Hit]
    provider: str
    abstained: bool = False
    computed: bool = False  # built from the user's own statistics, not from passages
    checks: list[SentenceCheck] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    notice: str | None = None


def ask(
    user_id: uuid.UUID, question: str, conversation_id: uuid.UUID | None = None
) -> Iterator[dict]:
    """Answer a question, yielding events: conversation, status, sources, answer."""
    started = time.perf_counter()
    with session_scope() as db:
        user = db.get_one(User, user_id)
        prefs = dict(user.settings)
        conversation = _conversation(db, user_id, conversation_id, question)
        previous = list(
            db.scalars(
                select(Message.content)
                .where(Message.conversation_id == conversation.id, Message.role == "user")
                .order_by(Message.created_at)
            )
        )
        asked = Message(
            id=uuid.uuid4(),
            user_id=user_id,
            conversation_id=conversation.id,
            role="user",
            content=question,
            embedding=retrieval.embed_query(question),
        )
        db.add(asked)
        db.commit()
        yield {
            "type": "conversation",
            "id": str(conversation.id),
            "title": conversation.title,
            "message_id": str(asked.id),
        }

        remembered: list[str] = []
        statements = conversational_memories(get_models().nlp()(question))
        if statements and prefs.get("remember_conversations", True):
            remembered = _remember(db, user_id, asked, statements)
        if statements and "?" not in question:
            draft = Draft(_acknowledge(remembered), [], "extractive", computed=True)
        else:
            yield {"type": "status", "stage": "searching"}
            # "I have an exam in June. How does dropout work?" is a question about dropout.
            asked_for = " ".join(
                question[a:b] for a, b in split_sentences(question) if "?" in question[a:b]
            )
            query = parse(resolve_follow_up(asked_for if statements else question, previous))
            gathered = _gather(db, user_id, query, conversation.id)
            if isinstance(gathered, Draft):
                draft = gathered
            elif not gathered or max(h.score for h in gathered) < ABSTAIN_BELOW:
                draft = _abstain(query, gathered)
            else:
                yield {"type": "sources", "sources": [_source(h) for h in gathered]}
                yield {"type": "status", "stage": "writing"}
                draft = _write(
                    query, question, gathered, previous,
                    providers.resolve(prefs.get("llm_provider")),
                )  # fmt: skip
                yield {"type": "status", "stage": "checking"}
                draft = _verify(query, draft)
                if not draft.abstained and not draft.notice:
                    draft.notice = _doubt(query, asked_for if statements else question, draft)

            log_event(
                db, user_id, "assistant", question, asked.embedding, draft.sources,
                not draft.abstained, started, {},
            )  # fmt: skip
        used = [h.id for h in draft.sources if h.kind == "memory"]
        if used and not draft.abstained:
            lock_user(db, user_id)
            memory.record_use(db, user_id, used)
        reply = Message(
            id=uuid.uuid4(),
            user_id=user_id,
            conversation_id=conversation.id,
            role="assistant",
            content=draft.text,
            sources=[_source(h) for h in draft.sources],
            meta={
                "provider": providers.label(draft.provider),
                "abstained": draft.abstained,
                "computed": draft.computed,
                "checks": [
                    {"text": c.text, "supported": c.supported, "score": c.score, "source": c.source}
                    for c in draft.checks
                ],
                "removed": draft.removed,
                "notice": draft.notice,
                "remembered": remembered,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            },
        )
        db.add(reply)
        conversation.updated_at = func.now()
        db.commit()
        yield {
            "type": "answer",
            "message": {
                "id": str(reply.id),
                "role": "assistant",
                "content": reply.content,
                "sources": reply.sources,
                "meta": reply.meta,
            },
        }


# -- conversation state ----------------------------------------------------------------------
def _conversation(db: Session, user_id, conversation_id, question: str) -> Conversation:
    if conversation_id is None:
        title = question if len(question) <= 80 else question[:77].rsplit(" ", 1)[0] + "..."
        row = Conversation(id=uuid.uuid4(), user_id=user_id, title=title)
        db.add(row)
        db.flush()
        return row
    row = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user_id
        )
    )
    if row is None:
        raise NotFound("Conversation not found")
    return row


def _remember(db: Session, user_id, message: Message, statements) -> list[str]:
    statements = [(t, k) for t, k in statements if not looks_like_injection(t)]
    if not statements:
        return []
    lock_user(db, user_id)
    vectors = get_models().embed([t for t, _ in statements])
    memory.consolidate(
        db,
        user_id,
        [
            memory.NewMemory(
                text=text,
                kind=kind,
                salience=0.7,
                embedding=v,
                origin="conversation",
                entity_ids=link_entities(db, user_id, text),
                message_id=message.id,
            )
            for (text, kind), v in zip(statements, vectors, strict=True)
        ],
    )
    db.commit()
    return [t for t, _ in statements]


def _acknowledge(remembered: list[str]) -> str:
    if not remembered:
        return "Noted. Remembering conversations is turned off in your settings, so I have not saved this."
    return "I will remember that:\n" + "\n".join(f"- {t}" for t in remembered)


# -- evidence ----------------------------------------------------------------------------------
def _gather(db: Session, user_id, query: ParsedQuery, conversation_id) -> list[Hit] | Draft:
    if query.intent == "struggles":
        return _struggles(db, user_id)
    if query.intent == "topics":
        return _frequent_topics(db, user_id, query)
    if query.intent == "activity":
        return _activity(db, user_id, query)
    filters = Filters(since=query.since, until=query.until)
    if query.intent == "list_documents":
        return _list_documents(db, user_id, query, filters)
    if query.intent == "compare":
        if not query.compare:
            query.compare = _recent_concepts(db, user_id, query.since, query.until)
        if len(query.compare) == 2:
            return _pair(db, user_id, query, filters)

    hits = retrieval.search_chunks(db, user_id, query.search_text, filters, k=MAX_SOURCES).hits
    hits += retrieval.search_memories(
        db, user_id, query.search_text, 4, filters.since, filters.until
    )
    past = retrieval.search_messages(
        db, user_id, query.search_text, conversation_id, 3, filters.since, filters.until
    )
    # Earlier questions are context, not facts. Only statements can support an answer.
    past = [h for h in past if "?" not in h.text]
    if past:
        hits += retrieval.rerank_hits(query.search_text, past)
    return _select(hits)


def _select(hits: list[Hit], limit: int = MAX_SOURCES) -> list[Hit]:
    """Best evidence first, without flagged passages or memories that repeat a passage."""
    chosen: list[Hit] = []
    for h in sorted(hits, key=lambda h: (h.kind == "memory", -h.score)):
        if h.flagged or h.score < SOURCE_FLOOR:
            continue
        flat = re.sub(r"\s+", " ", h.text)
        if any(flat in re.sub(r"\s+", " ", c.text) for c in chosen):
            continue
        chosen.append(h)
    chosen.sort(key=lambda h: -h.score)
    return chosen[:limit]


def _pair(db: Session, user_id, query: ParsedQuery, filters: Filters) -> list[Hit]:
    """Evidence for each side of a comparison, so that one side cannot crowd out the other."""
    merged: dict[uuid.UUID, Hit] = {}
    for term in query.compare:
        hits = retrieval.search_chunks(db, user_id, f"What is {term}?", filters, k=4).hits
        hits += retrieval.search_memories(
            db, user_id, f"What is {term}?", 3, filters.since, filters.until
        )
        for h in _select(hits, 4):
            h.extra.setdefault("about", []).append(term)
            if h.id in merged:
                merged[h.id].extra["about"].append(term)
            else:
                merged[h.id] = h
    return list(merged.values())


def _recent_concepts(
    db: Session, user_id, since: datetime | None, until: datetime | None, limit: int = 2
) -> list[str]:
    """The concepts studied most in a period: 'the two concepts I studied last month'."""
    where = [Entity.user_id == user_id, Entity.type == "concept", Document.is_current]
    if since:
        where.append(Document.created_at >= since)
    if until:
        where.append(Document.created_at < until)
    return list(
        db.scalars(
            select(Entity.name)
            .join(EntityMention, EntityMention.entity_id == Entity.id)
            .join(Document, Document.id == EntityMention.document_id)
            .where(*where)
            .group_by(Entity.id, Entity.name)
            .order_by((func.sum(EntityMention.count) * func.max(Entity.score)).desc(), Entity.name)
            .limit(limit)
        )
    )


def _list_documents(db: Session, user_id, query: ParsedQuery, filters: Filters) -> Draft:
    hits = retrieval.search_chunks(db, user_id, query.search_text, filters, k=30).hits
    best: dict[uuid.UUID, Hit] = {}
    for h in hits:
        # The reranker judges whether a passage answers a question, and few passages "answer" a
        # bare topic such as "deep learning". Similarity finds the documents that are about it.
        h.score = max(h.score, h.similarity if h.similarity >= ABOUT_TOPIC else 0.0)
        if h.score >= ABSTAIN_BELOW and (
            h.document_id not in best or h.score > best[h.document_id].score
        ):
            best[h.document_id] = h
    sources = sorted(best.values(), key=lambda h: -h.score)[:10]
    if not sources:
        return _abstain(query, [])
    many = len(sources) > 1
    lines = [
        f"{len(sources)} of your documents cover this:" if many else "One document covers this:"
    ]
    for i, h in enumerate(sources, start=1):
        lines.append(f"- {h.title} [{i}]")
    return Draft("\n".join(lines), sources, "extractive", computed=True)


def _frequent_topics(db: Session, user_id, query: ParsedQuery) -> Draft:
    lines = []
    topics = [] if query.since else db.scalars(
        select(Topic)
        .where(Topic.user_id == user_id)
        .order_by(Topic.document_count.desc(), Topic.chunk_count.desc())
        .limit(6)
    ).all()  # fmt: skip
    if topics:
        lines.append("The topics that take up most of what you have saved:")
        lines += [
            f"- {t.label}: {t.chunk_count} passage{'s' * (t.chunk_count != 1)} in "
            f"{t.document_count} document{'s' * (t.document_count != 1)}"
            for t in topics
        ]
    concepts = _recent_concepts(db, user_id, query.since, query.until, 6)
    if concepts:
        lines.append("The concepts that come up most often: " + ", ".join(concepts) + ".")
    if not lines:
        return _abstain(query, [])
    return Draft("\n".join(lines), [], "extractive", computed=True)


def _activity(db: Session, user_id, query: ParsedQuery) -> Draft:
    where = [Document.user_id == user_id, Document.is_current, Document.created_at >= query.since]
    if query.until:
        where.append(Document.created_at < query.until)
    total = db.scalar(select(func.count()).select_from(Document).where(*where))
    if not total:
        return Draft(
            "You did not save anything in that period.", [], "extractive", computed=True
        )  # fmt: skip
    titles = db.scalars(
        select(Document.title).where(*where).order_by(Document.created_at.desc()).limit(10)
    ).all()
    lines = [f"You saved {total} document{'s' * (total != 1)} in that period:"]
    lines += [f"- {t}" for t in titles]
    if total > len(titles):
        lines.append(f"- and {total - len(titles)} more")
    concepts = _recent_concepts(db, user_id, query.since, query.until, 6)
    if concepts:
        lines.append("They are mostly about " + ", ".join(concepts) + ".")
    return Draft("\n".join(lines), [], "extractive", computed=True)


def _struggles(db: Session, user_id) -> Draft:
    """Answered from question history and coverage, which no passage could tell us."""
    concepts = discovery.gaps(db, user_id, 5)
    questions = discovery.unanswered_questions(db, user_id, 5)
    if not concepts and not questions:
        return Draft(
            "I do not see a weak spot yet. This is worked out from the questions you ask and how "
            "thoroughly your documents cover each concept, so it needs more of both.",
            [], "extractive", computed=True,
        )  # fmt: skip
    lines = []
    if concepts:
        lines.append("These concepts keep coming up but are thinly covered in what you have saved:")
        lines += [f"- {c['name']}: {'; '.join(c['reasons'])}" for c in concepts]
    if questions:
        lines.append("These questions of yours could not be answered from your library:")
        lines += [
            f"- {q['question']}" + (f" (asked {q['times']} times)" if q["times"] > 1 else "")
            for q in questions
        ]
    return Draft("\n".join(lines), [], "extractive", computed=True)


def _abstain(query: ParsedQuery, closest: list[Hit] | None) -> Draft:
    period = " in that period" if query.since else ""
    text = f"Nothing you have saved{period} answers this, so I would only be guessing."
    if closest:
        titles = list(dict.fromkeys(h.title for h in closest if h.kind == "chunk"))[:3]
        if titles:
            text += f" The closest material is in {', '.join(titles)}."
    return Draft(text, (closest or [])[:3], "extractive", abstained=True)


# -- writing -------------------------------------------------------------------------------------
def _write(
    query: ParsedQuery, question: str, sources: list[Hit], previous: list[str], provider: str
) -> Draft:
    if provider == "extractive":
        return Draft(_quote(query, sources), sources, provider)
    wanted = query.text
    if query.compare and "two" in question.lower():
        wanted = f"What is the difference between {query.compare[0]} and {query.compare[1]}?"
    try:
        text = (
            providers.get_provider(provider)
            .generate(SYSTEM, [{"role": "user", "content": build(wanted, sources, previous)}])
            .strip()
        )
    except ProviderError as exc:
        return Draft(
            _quote(query, sources), sources, "extractive",
            notice=f"{exc.message}, so this answer quotes your sources directly.",
        )  # fmt: skip
    if not text or INSUFFICIENT in text:
        draft = _abstain(query, sources)
        draft.provider = provider
        return draft
    return Draft(text, sources, provider)


def _quote(query: ParsedQuery, sources: list[Hit]) -> str:
    """Answer with the source sentences most relevant to the question."""
    if query.compare:
        parts: list[str] = []
        for term in query.compare:
            relevant = [
                (i, s) for i, s in enumerate(sources, start=1) if term in s.extra.get("about", [])
            ]
            picked = _best_sentences(f"What is {term}?", relevant, 2)
            # A sentence that mentions both terms belongs to the first only.
            picked = [s for s in picked if not any(s in p for p in parts)]
            if picked:
                named = re.match(rf"((the|an?) )?{re.escape(term)}", picked[0], re.I)
                label = "" if named else f"{term[0].upper() + term[1:]}: "
                parts.append(label + " ".join(picked))
        return "\n".join(parts)
    return " ".join(_best_sentences(query.search_text, list(enumerate(sources, start=1)), 4))


def _best_sentences(question: str, sources: list[tuple[int, Hit]], limit: int) -> list[str]:
    models = get_models()
    pool = []
    for number, s in sources:
        spans = split_sentences(s.text)
        for order, (a, b) in enumerate(spans):
            sentence = re.sub(r"\s+", " ", s.text[a:b])
            sentence = re.sub(r"^([-*+•]|\d+[.)])\s+", "", sentence)
            if 4 <= len(sentence.split()) <= 80:
                pool.append((number, order, sentence, s))
    if not pool:
        return [f"{re.sub(r'\s+', ' ', s.text)[:300]} [{n}]" for n, s in sources[:1]]
    # The heading and source relevance give context a lone sentence lacks.
    logits = models.rerank(
        question,
        [in_context(s.title, s.heading, t) if s.kind == "chunk" else t for _, _, t, s in pool],
    )
    scores = [
        0.75 * retrieval.sigmoid(float(x)) + 0.25 * p[3].score
        for x, p in zip(logits, pool, strict=True)
    ]
    vectors = models.embed([p[2] for p in pool])
    best = max(scores)
    chosen: list[int] = []
    for i in sorted(range(len(pool)), key=lambda i: -scores[i]):
        if len(chosen) >= limit or scores[i] < 0.5 * best:
            break
        if any(float(vectors[i] @ vectors[j]) > 0.85 for j in chosen):
            continue
        chosen.append(i)
    # Keep sentences of one source together and in reading order, best source first.
    first_seen = {pool[i][0]: rank for rank, i in reversed(list(enumerate(chosen)))}
    chosen.sort(key=lambda i: (first_seen[pool[i][0]], pool[i][1]))
    return [f"{pool[i][2]} [{pool[i][0]}]" for i in chosen]


# Words that say what kind of answer is wanted, not what the question is about.
_GENERIC = frozenset(
    "advantage aim answer benefit concept date day definition difference document effect example "
    "explanation fact file form function idea kind lot meaning method month name note number part "
    "people person place point problem purpose question reason result role sort source step thing "
    "time topic type use way week work year".split()
)


def _unmentioned(question: str, sources: list[Hit]) -> list[str]:
    """Nouns in the question that no source contains, such as "budget".

    A quotation can be true, relevant to the subject and still not answer. A missing key word is
    the clearest sign of that, and one the reader can judge.
    """

    def flat(s: str) -> str:
        return s.lower().replace("z", "s")  # -ise and -ize spellings

    corpus = flat("\n".join(f"{h.title}\n{h.heading or ''}\n{h.text}" for h in sources))

    def present(token) -> bool:
        lemma = flat(token.lemma_)
        return re.search(rf"\b{re.escape(lemma[: max(4, len(lemma) - 2)])}", corpus) is not None

    missing = []
    for t in get_models().nlp()(question):
        if t.pos_ not in ("NOUN", "PROPN") or len(t) < 3 or t.lemma_.lower() in _GENERIC:
            continue
        # "vector store": one half of a compound is enough to show the sources are on the subject.
        partners = [c for c in t.children if c.dep_ == "compound"]
        if t.dep_ == "compound":
            partners.append(t.head)
        if not present(t) and not any(present(p) for p in partners):
            missing.append(t.text)
    return missing


def _doubt(query: ParsedQuery, question: str, draft: Draft) -> str | None:
    """Why an answer may miss the question, if there is reason to think so."""
    if query.intent != "answer":
        return None
    if missing := _unmentioned(question, draft.sources):
        words = " or ".join(f"“{w}”" for w in missing[:2])
        return f"Your sources do not mention {words}, so this may not answer your question."
    if draft.provider == "extractive" and max(h.score for h in draft.sources) < WEAK_BELOW:
        return "This is a loose match. It may not answer your question directly."
    return None


# -- checking ------------------------------------------------------------------------------------
_MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def _verify(query: ParsedQuery, draft: Draft) -> Draft:
    """Drop sentences no source supports, and make sure the rest carry a valid citation."""
    if draft.abstained:
        return draft
    texts = [f"{h.heading}. {h.text}" if h.heading else h.text for h in draft.sources]
    kept_lines, checks, removed = [], [], []
    for line in _sentences_by_line(draft.text):
        kept = []
        for sentence in line:
            bare = strip_markers(re.sub(r"^\s*([-*•]|\d+[.)])\s+", "", sentence))
            if query.compare:
                bare = re.sub(
                    rf"^({'|'.join(map(re.escape, query.compare))}):\s*", "", bare, flags=re.I
                )
            if len(bare.split()) < 3 or bare.endswith(":"):
                kept.append(_MARKER.sub("", sentence).rstrip())
                continue
            check = (check_answer(get_models().nli, bare, texts) or [None])[0]
            if check is None:
                continue
            checks.append(check)
            if not check.supported:
                removed.append(bare)
                continue
            cited = {
                int(n)
                for group in _MARKER.findall(sentence)
                for n in group.split(",")
                if 1 <= int(n) <= len(texts)
            }
            cited.add((check.source or 0) + 1)
            clean = _MARKER.sub("", sentence).rstrip()
            kept.append(
                re.sub(r"\s+([.!?])$", r"\1", clean)
                + " "
                + "".join(f"[{n}]" for n in sorted(cited))
            )
        if kept:
            kept_lines.append(" ".join(kept))
    if not any(c.supported for c in checks):
        if draft.provider != "extractive":
            fallback = _verify(
                query, Draft(_quote(query, draft.sources), draft.sources, "extractive")
            )
            fallback.removed = removed
            fallback.notice = (
                "The written answer was not supported by your sources, so they are quoted instead."
            )
            return fallback
        return _abstain(query, draft.sources)
    draft.text, draft.checks, draft.removed = "\n".join(kept_lines), checks, removed
    return draft


def _sentences_by_line(text: str) -> list[list[str]]:
    """Sentences per line, with trailing citation markers kept on the sentence they follow."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        # "Fact. [1] Next." -> "Fact [1]. Next." so that splitting keeps the marker.
        line = re.sub(r"([.!?])\s*((?:\[\d+(?:\s*,\s*\d+)*\]\s*)+)", r" \2\1 ", line)
        line = re.sub(r"\]\s+([.!?])", r"]\1", line).rstrip()
        out.append([line[a:b] for a, b in split_sentences(line)])
    return out


def _source(h: Hit) -> dict:
    return {
        "kind": h.kind,
        "id": str(h.id),
        "document_id": str(h.document_id) if h.document_id else None,
        "conversation_id": h.extra.get("conversation_id"),
        "title": h.title,
        "heading": h.heading,
        "page": h.page,
        "excerpt": h.text,
        "score": h.score,
        "confidence": h.confidence,
    }
