from __future__ import annotations

from app.ingestion.parsers.base import Block, BlockKind, DocumentParser, ParsedDocument
from app.ingestion.parsers.office import CsvParser, DocxParser, MarkdownParser, TextParser
from app.ingestion.parsers.pdf import PdfParser
from app.utils.errors import UnsupportedFileError

_PARSERS: dict[str, type[DocumentParser]] = {}
for _cls in (PdfParser, DocxParser, TextParser, MarkdownParser, CsvParser):
    for _ext in _cls.extensions:
        _PARSERS[_ext] = _cls


def get_parser(extension: str) -> DocumentParser:
    cls = _PARSERS.get(extension.lower())
    if cls is None:
        raise UnsupportedFileError(f"No parser for '{extension}'")
    return cls()


__all__ = [
    "Block",
    "BlockKind",
    "CsvParser",
    "DocumentParser",
    "DocxParser",
    "MarkdownParser",
    "ParsedDocument",
    "PdfParser",
    "TextParser",
    "get_parser",
]
