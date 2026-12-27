"""Query understanding: intent, time range, comparison terms and follow-ups. Rule-based."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

MONTHS = [
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
]  # fmt: skip


@dataclass
class ParsedQuery:
    text: str  # as asked
    search_text: str  # without time expressions and request phrasing
    intent: str = "answer"  # answer | list_documents | struggles | compare | topics | activity
    since: datetime | None = None
    until: datetime | None = None
    compare: list[str] = field(default_factory=list)


def _shift_month(d: datetime, months: int) -> datetime:
    index = d.year * 12 + d.month - 1 + months
    return d.replace(year=index // 12, month=index % 12 + 1, day=1)


def _time_range(text: str, now: datetime) -> tuple[datetime | None, datetime | None, str]:
    """Return (since, until, text without the time expression)."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    month, year = day.replace(day=1), day.replace(month=1, day=1)
    fixed = {
        r"today": (day, None),
        r"yesterday": (day - timedelta(days=1), day),
        r"this week": (week, None),
        r"last week": (week - timedelta(days=7), week),
        r"this month": (month, None),
        r"last month": (_shift_month(month, -1), month),
        r"this year": (year, None),
        r"last year": (year.replace(year=year.year - 1), year),
        r"recently|lately": (day - timedelta(days=14), None),
    }
    for pattern, (since, until) in fixed.items():
        if m := re.search(rf"\b(from |in |during |over )?({pattern})\b", text, re.I):
            return since, until, text[: m.start()] + text[m.end() :]
    m = re.search(
        r"\b(?:in|over|during|within|from)?\s*(?:the )?(?:last|past) (\d{1,3}) (day|week|month)s?\b",
        text,
        re.I,
    )
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        since = (
            _shift_month(day, -n)
            if unit == "month"
            else day - timedelta(days=n * (7 if unit == "week" else 1))
        )
        return since, None, text[: m.start()] + text[m.end() :]
    # "that I uploaded in March 2024": only dates tied to the user's own activity are filters.
    # "What happened in March 1969" is about content.
    m = re.search(
        rf"\b(?:I|we)\s+(?:\w+\s+){{1,4}}?in ({'|'.join(MONTHS)})(?: (20\d\d))?\b", text, re.I
    )
    if m:
        number = MONTHS.index(m.group(1).lower()) + 1
        y = int(m.group(2)) if m.group(2) else (now.year if number <= now.month else now.year - 1)
        since = day.replace(year=y, month=number, day=1)
        cut = re.search(rf"\s*in {m.group(1)}(?: 20\d\d)?", text, re.I)
        return since, _shift_month(since, 1), text[: cut.start()] + text[cut.end() :]
    return None, None, text


_FRAMING = re.compile(
    r"^(please\s+)?((can|could|would) you\s+)?(tell me( more)? about|remind me( about| of)?"
    r"|what (do|did) (I|my (notes|documents))( ever| already)? (know|learn|learnt|learned|read|save|write|study|say)( about| on)?"
    r"|what have I (learned|learnt|read|studied|saved)( about| on)?"
    r"|(find|show|list|give)( me)?( all| any| the| my)*( of)?( my)? (documents?|files?|notes?|sources?)"
    r"( (that are |that )?(related to|about|on|mentioning|mention|covering|cover|discuss|discussing))?"
    r"|which (of my )?(documents?|files?|notes?) (are |is )?(about|cover|mention|discuss|related to))\s*",
    re.I,
)
_LIST = re.compile(
    r"\b(find|show|list|which|give)\b.{0,25}\b(documents?|files?|notes?|sources?|pdfs?)\b", re.I
)
_STRUGGLE = re.compile(
    r"\b(struggl\w+|knowledge gaps?|weak(est)? (areas?|topics?|points?|spots?)"
    r"|(topics?|concepts?|what) .{0,20}(don'?t|do not) (I )?understand|should I (study|review|revise|learn) next)\b",
    re.I,
)
_TOPICS = re.compile(
    r"\b(what|which)\b.{0,20}\b(topics?|subjects?|concepts?|themes?)\b.{0,40}"
    r"\b(most|often|frequent\w*|usually|recurring)\b"
    r"|\bmost (discussed|common|frequent|studied) (topics?|subjects?|concepts?|themes?)\b",
    re.I,
)
# What is left of "What did I add last week?" once the time expression has been taken out.
_ACTIVITY = re.compile(
    r"^what (did|have|was|were) I (been )?"
    r"(add|save|upload|read|learn|study|write|work|do|review)\w*( on| about)?$",
    re.I,
)
_COMPARE = [
    re.compile(
        r"\b(?:difference|differences|distinction)s? between (.+?) and (.+?)(?:[?.,]|$)", re.I
    ),
    re.compile(r"\bcompare (.+?) (?:and|with|to|against) (.+?)(?:[?.,]|$)", re.I),
    re.compile(r"\bhow (?:does|do|is|are) (.+?) differ(?:ent)? from (.+?)(?:[?.,]|$)", re.I),
    re.compile(r"^(.+?) (?:vs\.?|versus) (.+?)(?:[?.,]|$)", re.I),
]
_VAGUE_PAIR = re.compile(r"\b(the )?(two|2|last two) (concepts|topics|things|ideas)\b", re.I)


def parse(text: str, now: datetime | None = None) -> ParsedQuery:
    text = re.sub(r"\s+", " ", text).strip()
    since, until, rest = _time_range(text, now or datetime.now(UTC))
    rest = re.sub(r"\s+([?.!,])", r"\1", re.sub(r"\s+", " ", rest)).strip()
    query = ParsedQuery(text=text, search_text=rest, since=since, until=until)

    if _STRUGGLE.search(text):
        query.intent = "struggles"
    elif _TOPICS.search(rest):
        query.intent = "topics"
    elif since and _ACTIVITY.search(rest.strip(" ?.!,")):
        query.intent = "activity"
    elif _LIST.search(rest):
        query.intent = "list_documents"
    else:
        for pattern in _COMPARE:
            if m := pattern.search(rest):
                query.intent = "compare"
                query.compare = [
                    re.sub(r"^(the|a|an)\s+", "", g.strip(), flags=re.I) for g in m.groups()
                ]
                break
        else:
            if _VAGUE_PAIR.search(rest) and re.search(r"\b(differ|compar|between)", rest, re.I):
                query.intent = "compare"

    stripped = _FRAMING.sub("", rest).strip(" ?.!,")
    if len(stripped) >= 3:
        query.search_text = stripped
    return query


_FOLLOW_UP = re.compile(
    r"\b(it|its|they|them|their|that|this|those|these|he|she|the former|the latter|the same)\b"
    r"|^(and|but|why|how so|what about|more|go on|explain|elaborate|continue|for example)\b",
    re.I,
)


def resolve_follow_up(question: str, previous: list[str]) -> str:
    """Prefix the previous question when this one cannot be understood alone."""
    if previous and (_FOLLOW_UP.search(question) or len(question.split()) <= 3):
        last = _FRAMING.sub("", previous[-1]).strip(" ?.!")
        return f"{last}. {question}"
    return question
