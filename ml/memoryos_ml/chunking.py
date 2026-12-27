"""Structure-aware chunking.

Text is split into blocks (headings, paragraphs, list items), blocks into sentences, and
sentences are packed up to a word budget without crossing a heading or page. Every chunk is
an exact slice of the source, so a citation can always be traced to character offsets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(\[])")
_ABBREVIATION = re.compile(
    r"(?:\b(?:e\.g|i\.e|etc|vs|Dr|Mr|Mrs|Ms|Prof|Fig|Eq|No|al|cf|approx|St)\.|\b[A-Z]\.)$"
)


@dataclass(frozen=True)
class PageSpan:
    page: int
    start: int
    end: int


@dataclass(frozen=True)
class Chunk:
    text: str
    start: int
    end: int
    heading: str | None
    page: int | None
    words: int


def in_context(title: str | None, heading: str | None, text: str) -> str:
    """The passage preceded by its document title and heading, for embedding and reranking."""
    lead = [title] if title else []
    if heading and heading != title:
        lead.append(heading)
    return ". ".join([*lead, text])


def split_sentences(text: str, offset: int = 0) -> list[tuple[int, int]]:
    """Sentence spans as (start, end) offsets."""
    spans, start = [], 0
    for m in _SENTENCE_END.finditer(text):
        if _ABBREVIATION.search(text[start : m.start()]):
            continue
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    out = []
    for s, e in spans:
        raw = text[s:e]
        s += len(raw) - len(raw.lstrip())
        e -= len(raw) - len(raw.rstrip())
        if e > s:
            out.append((offset + s, offset + e))
    return out


def _blocks(text: str):
    """Yield (start, end, heading_text or None) per block."""
    para: list[int] | None = None
    pos = 0
    for line in text.splitlines(keepends=True):
        start, end = pos, pos + len(line)
        pos = end
        stripped = line.strip()
        heading = _HEADING.match(stripped)
        is_item = bool(re.match(r"^([-*+•]|\d+[.)])\s+", stripped))
        if not stripped or heading or is_item:
            if para:
                yield para[0], para[1], None
                para = None
        if heading:
            yield start, end, heading.group(2)
        elif stripped:
            para = [start, end] if para is None else [para[0], end]
    if para:
        yield para[0], para[1], None


def _hard_split(text: str, start: int, end: int, limit: int):
    """Break a single over-long sentence on word boundaries."""
    words = list(re.finditer(r"\S+", text[start:end]))
    for i in range(0, len(words), limit):
        group = words[i : i + limit]
        yield start + group[0].start(), start + group[-1].end()


def chunk_text(
    text: str,
    pages: list[PageSpan] | None = None,
    max_words: int = 160,
    overlap_sentences: int = 1,
) -> list[Chunk]:
    def page_of(pos: int) -> int | None:
        for p in pages or []:
            if p.start <= pos < p.end:
                return p.page
        return None

    chunks: list[Chunk] = []
    heading: str | None = None
    buffer: list[tuple[int, int, int]] = []
    fresh = 0  # sentences in the buffer that no earlier chunk contains

    def count(s: int, e: int) -> int:
        return len(text[s:e].split())

    def flush(keep_overlap: bool) -> None:
        nonlocal buffer, fresh
        if buffer and fresh:
            s, e = buffer[0][0], buffer[-1][1]
            chunks.append(Chunk(text[s:e], s, e, heading, page_of(s), count(s, e)))
        tail = buffer[-overlap_sentences:] if keep_overlap and overlap_sentences else []
        # A long sentence repeated as overlap would crowd out new content.
        buffer = tail if sum(w for *_, w in tail) <= max_words // 4 else []
        fresh = 0

    for b_start, b_end, h in _blocks(text):
        if h is not None:
            flush(False)
            heading = h
            continue
        for s, e in split_sentences(text[b_start:b_end], b_start):
            words = count(s, e)
            pieces = (
                [(s, e, words)]
                if words <= max_words
                else [(a, b, count(a, b)) for a, b in _hard_split(text, s, e, max_words)]
            )
            for piece in pieces:
                if buffer and page_of(buffer[-1][0]) != page_of(piece[0]):
                    flush(False)
                if buffer and sum(w for *_, w in buffer) + piece[2] > max_words:
                    flush(True)
                buffer.append(piece)
                fresh += 1
    flush(False)
    return chunks
