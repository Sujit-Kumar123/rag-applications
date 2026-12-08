"""Upload validation: size limits, extension allow-list, content sniffing (MIME).

Uploaded files are untrusted. We never rely on the client-supplied content
type: the declared extension must agree with the sniffed file signature.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePath

import filetype

from app.config import get_settings
from app.utils.errors import PayloadTooLargeError, UnsupportedFileError, ValidationError
from app.utils.text import safe_filename

MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}
TEXT_EXTS = {".txt", ".csv", ".md", ".markdown"}
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_RATIO = 100  # zip-bomb guard


@dataclass(frozen=True)
class ValidatedUpload:
    filename: str
    extension: str
    mime_type: str
    size: int


def _looks_like_text(data: bytes) -> bool:
    sample = data[:8192]
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        # Allow legacy encodings: reject only if mostly non-printable.
        printable = sum(1 for b in sample if 32 <= b < 127 or b in (9, 10, 13))
        return printable / max(1, len(sample)) > 0.85


def _validate_docx(data: bytes) -> None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise UnsupportedFileError("DOCX contains too many entries")
            total = sum(i.file_size for i in infos)
            if total > len(data) * MAX_ZIP_RATIO:
                raise UnsupportedFileError("DOCX decompression ratio too high")
            names = {i.filename for i in infos}
            if "word/document.xml" not in names:
                raise UnsupportedFileError("File is not a valid DOCX document")
    except zipfile.BadZipFile as exc:
        raise UnsupportedFileError("Corrupt DOCX archive") from exc


def validate_upload(filename: str | None, data: bytes) -> ValidatedUpload:
    settings = get_settings()
    if not filename:
        raise ValidationError("Filename is required")
    size = len(data)
    if size == 0:
        raise ValidationError("Empty file")
    if size > settings.max_upload_bytes:
        raise PayloadTooLargeError(f"File exceeds {settings.max_upload_mb} MB limit")

    clean_name = safe_filename(filename)
    ext = PurePath(clean_name).suffix.lower()
    if ext not in settings.allowed_extensions or ext not in MIME_BY_EXT:
        raise UnsupportedFileError(f"File type '{ext or 'unknown'}' is not allowed")

    kind = filetype.guess(data)
    if ext == ".pdf":
        if not data.startswith(b"%PDF-") or (kind and kind.mime != "application/pdf"):
            raise UnsupportedFileError("File content is not a PDF")
    elif ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise UnsupportedFileError("File content is not a DOCX document")
        _validate_docx(data)
    elif ext in TEXT_EXTS:
        if kind is not None or not _looks_like_text(data):
            raise UnsupportedFileError("File content is not plain text")
    return ValidatedUpload(filename=clean_name, extension=ext, mime_type=MIME_BY_EXT[ext], size=size)
