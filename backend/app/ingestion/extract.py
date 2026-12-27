"""Text and metadata extraction. Output is Markdown-like text with page offsets."""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field

from app.core.config import get_settings
from app.core.errors import InvalidFile
from memoryos_ml.chunking import PageSpan

# Zero-width and bidirectional controls: invisible to readers, useful for hiding instructions.
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\u00ad]")


@dataclass
class ExtractedText:
    text: str
    title: str | None = None
    pages: list[PageSpan] = field(default_factory=list)
    meta: dict = field(default_factory=dict)


def extract(file_type: str, data: bytes) -> ExtractedText:
    result = _EXTRACTORS[file_type](data)
    if not re.search(r"\w", result.text):
        raise InvalidFile(
            "No text could be read. If this is a scanned document, run OCR on it first."
            if file_type == "pdf"
            else "The file contains no text"
        )
    if len(result.text) > get_settings().max_text_chars:
        raise InvalidFile("The document is too long. Split it into smaller files.")
    return result


def decode(data: bytes) -> str:
    for encoding in ("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = _INVISIBLE.sub("", text).replace("\x00", "")
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()


def _title_from_heading(text: str) -> str | None:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip()[:300] if m else None


def _plain(data: bytes) -> ExtractedText:
    return ExtractedText(clean(decode(data)))


def _markdown(data: bytes) -> ExtractedText:
    text = decode(data).replace("\r\n", "\n")
    meta: dict = {}
    front = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if front:
        for line in front.group(1).splitlines():
            key, sep, value = line.partition(":")
            if sep and value.strip() and re.fullmatch(r"\w[\w -]{0,40}", key.strip()):
                meta[key.strip().lower()] = value.strip().strip("\"'")[:300]
        text = text[front.end() :]
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = clean(re.sub(r"</?[a-zA-Z][^>\n]*>", "", text))
    return ExtractedText(text, meta.pop("title", None) or _title_from_heading(text), meta=meta)


def _unwrap(page: str) -> str:
    """Undo the hard line breaks of PDF text."""
    page = re.sub(r"(\w)-\n(?=[a-z])", r"\1", page)
    page = re.sub(r"\n(?=\s*([-*•]|\d+[.)])\s)", "\n\n", page)
    return re.sub(r"(?<!\n)\n(?!\n)", " ", page)


def _pdf(data: bytes) -> ExtractedText:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise InvalidFile("This PDF is password protected. Remove the password first.")
        if len(reader.pages) > get_settings().max_pdf_pages:
            raise InvalidFile("The PDF has too many pages. Split it into smaller files.")
        parts, spans, pos = [], [], 0
        for number, page in enumerate(reader.pages, start=1):
            body = clean(_unwrap(page.extract_text() or ""))
            if not body:
                continue
            spans.append(PageSpan(number, pos, pos + len(body) + 2))
            parts.append(body)
            pos += len(body) + 2
        info = reader.metadata or {}
        meta = {"pages": len(reader.pages)}
        for key in ("/Author", "/CreationDate"):
            if info.get(key):
                meta[key[1:].lower()] = clean(str(info[key]))[:300]
        title = clean(str(info.get("/Title") or ""))[:300]
    except InvalidFile:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise InvalidFile("This PDF is damaged and could not be read") from exc
    if len(title) < 4 or title.lower().startswith(("untitled", "microsoft word", "(anonymous")):
        title = ""
    return ExtractedText("\n\n".join(parts), title or None, spans, meta)


def _docx(data: bytes) -> ExtractedText:
    import docx
    from docx.table import Table

    try:
        document = docx.Document(io.BytesIO(data))
        lines = []
        for block in document.iter_inner_content():
            if isinstance(block, Table):
                for row in block.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    lines.append("- " + "; ".join(c for c in cells if c) + ".")
                continue
            text, style = block.text.strip(), (block.style.name if block.style else "")
            if not text:
                continue
            level = re.match(r"Heading (\d)", style or "")
            if style == "Title":
                text = "# " + text
            elif level:
                text = "#" * min(int(level.group(1)) + 1, 6) + " " + text
            elif "List" in (style or ""):
                text = "- " + text
            lines.append(text)
        props = document.core_properties
        meta = {k: v for k, v in {"author": props.author}.items() if v and v != "python-docx"}
        title = (props.title or "").strip()[:300]
    except (KeyError, ValueError, AttributeError, SyntaxError) as exc:
        raise InvalidFile("This Word document is damaged and could not be read") from exc
    text = clean("\n\n".join(lines))
    return ExtractedText(text, title or _title_from_heading(text), meta=meta)


def _csv(data: bytes) -> ExtractedText:
    raw = decode(data)
    try:
        dialect = csv.Sniffer().sniff(raw[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = [r for r in csv.reader(io.StringIO(raw), dialect) if any(c.strip() for c in r)]
    except csv.Error as exc:
        raise InvalidFile("This CSV file could not be parsed") from exc
    if len(rows) < 2:
        raise InvalidFile("The CSV file needs a header row and at least one data row")
    header = [h.strip() or f"Column {i + 1}" for i, h in enumerate(rows[0])]
    lines = ["Columns: " + ", ".join(header) + "."]
    for number, row in enumerate(rows[1:], start=1):
        cells = [
            f"{h}: {' '.join(v.split())}" for h, v in zip(header, row, strict=False) if v.strip()
        ]
        lines.append(f"- Row {number}. " + "; ".join(cells).rstrip(".") + ".")
    return ExtractedText(
        clean("\n".join(lines)), meta={"rows": len(rows) - 1, "columns": header[:50]}
    )


_EXTRACTORS = {"txt": _plain, "md": _markdown, "pdf": _pdf, "docx": _docx, "csv": _csv}
