"""Post-parse cleaning: whitespace normalisation, boilerplate and duplicate removal."""

from __future__ import annotations

import re
from collections import Counter

from app.ingestion.parsers.base import Block, BlockKind, ParsedDocument
from app.utils.text import clean_text, normalize_for_match, sha256_text

_PAGE_NUMBER = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.IGNORECASE)


def clean_document(doc: ParsedDocument) -> ParsedDocument:
    blocks: list[Block] = []
    for block in doc.blocks:
        text = clean_text(block.text)
        if not text or _PAGE_NUMBER.match(text):
            continue
        blocks.append(Block(text=text, kind=block.kind, level=block.level, page_number=block.page_number))

    blocks = _remove_running_headers(blocks, doc.page_count)
    blocks = _deduplicate(blocks)
    return ParsedDocument(blocks=blocks, page_count=doc.page_count, ocr_pages=doc.ocr_pages, metadata=doc.metadata)


def _remove_running_headers(blocks: list[Block], page_count: int | None) -> list[Block]:
    """Drop short lines that repeat on most pages (headers/footers)."""
    if not page_count or page_count < 3:
        return blocks
    pages_by_text: dict[str, set[int]] = {}
    for b in blocks:
        if b.page_number is not None and len(b.text) < 120:
            pages_by_text.setdefault(normalize_for_match(b.text), set()).add(b.page_number)
    threshold = max(3, int(page_count * 0.6))
    boilerplate = {t for t, pages in pages_by_text.items() if len(pages) >= threshold}
    if not boilerplate:
        return blocks
    return [b for b in blocks if normalize_for_match(b.text) not in boilerplate]


def _deduplicate(blocks: list[Block]) -> list[Block]:
    """Remove repeated paragraphs (keeps first occurrence). Headings/rows are kept."""
    seen: Counter[str] = Counter()
    out: list[Block] = []
    for b in blocks:
        if b.kind in (BlockKind.HEADING, BlockKind.ROW) or len(b.text) < 40:
            out.append(b)
            continue
        key = sha256_text(normalize_for_match(b.text))
        if seen[key]:
            continue
        seen[key] += 1
        out.append(b)
    return out
