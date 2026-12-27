"""Checks applied to an upload before anything parses it."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from pathlib import PurePath

from app.core.config import get_settings
from app.core.errors import InvalidFile, TooLarge

TYPES = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".csv": "csv",
}
_MAX_UNPACKED = 200 * 1024 * 1024
_MAX_RATIO = 200


def clean_filename(name: str) -> str:
    """The final path component, without control characters."""
    name = PurePath(name.replace("\\", "/")).name
    name = "".join(c for c in unicodedata.normalize("NFC", name) if c.isprintable())
    return re.sub(r"\s+", " ", name).strip()[-300:]


def validate_upload(filename: str, data: bytes) -> str:
    """Return the file type, or raise. The content must match the extension."""
    limit = get_settings().max_upload_mb
    if len(data) > limit * 1024 * 1024:
        raise TooLarge(f"Files can be up to {limit} MB")
    if not data.strip():
        raise InvalidFile("The file is empty")
    file_type = TYPES.get(PurePath(filename.lower()).suffix)
    if file_type is None:
        raise InvalidFile("Upload a PDF, DOCX, TXT, Markdown or CSV file")
    if file_type == "pdf":
        if b"%PDF-" not in data[:1024]:
            raise InvalidFile("This file is not a valid PDF")
    elif file_type == "docx":
        _check_docx(data)
    elif b"\x00" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise InvalidFile("This file is not plain text")
    return file_type


def _check_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {e.filename for e in entries}
            unpacked = sum(e.file_size for e in entries)
    except zipfile.BadZipFile as exc:
        raise InvalidFile("This file is not a valid Word document") from exc
    if "word/document.xml" not in names:
        raise InvalidFile("This file is not a valid Word document")
    if unpacked > _MAX_UNPACKED or unpacked > max(len(data), 1) * _MAX_RATIO:
        raise InvalidFile("This Word document expands to an unsafe size")
