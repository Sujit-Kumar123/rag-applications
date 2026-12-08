"""DOCX, plain text, Markdown and CSV parsers."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import chardet

from app.ingestion.parsers.base import Block, BlockKind, DocumentParser, ParsedDocument
from app.utils.errors import DocumentProcessingError


def read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    guess = chardet.detect(raw[:200_000])
    if not guess.get("encoding") or (guess.get("confidence") or 0) < 0.5:
        raise DocumentProcessingError("Unable to detect text encoding")
    return raw.decode(guess["encoding"], errors="replace")


class DocxParser(DocumentParser):
    extensions = (".docx",)

    def parse(self, path: Path) -> ParsedDocument:
        import docx
        from docx.document import Document as DocxDocument
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        try:
            document: DocxDocument = docx.Document(str(path))
        except Exception as exc:
            raise DocumentProcessingError(f"Unreadable DOCX: {exc}") from exc

        blocks: list[Block] = []
        body = document.element.body
        for child in body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                para = Paragraph(child, document)
                text = para.text.strip()
                if not text:
                    continue
                style = (para.style.name or "").lower() if para.style is not None else ""
                if style.startswith("heading") or style == "title":
                    match = re.search(r"(\d+)", style)
                    level = int(match.group(1)) if match else 1
                    blocks.append(Block(text=text, kind=BlockKind.HEADING, level=level))
                elif "list" in style:
                    blocks.append(Block(text=f"- {text}", kind=BlockKind.LIST_ITEM))
                else:
                    blocks.append(Block(text=text))
            elif tag == "tbl":
                table = Table(child, document)
                rows = []
                for row in table.rows:
                    cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                    # Merged cells repeat; collapse consecutive duplicates.
                    dedup = [c for i, c in enumerate(cells) if i == 0 or c != cells[i - 1]]
                    rows.append(" | ".join(dedup))
                if rows:
                    blocks.append(Block(text="\n".join(rows), kind=BlockKind.TABLE))
        props = document.core_properties
        metadata = {
            k: str(v) for k, v in {"title": props.title, "author": props.author, "created": props.created}.items() if v
        }
        # DOCX has no fixed pagination; page numbers are left unset.
        return ParsedDocument(blocks=blocks, page_count=None, metadata=metadata)


class TextParser(DocumentParser):
    extensions = (".txt",)

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text_file(path)
        blocks = [Block(text=p.strip()) for p in re.split(r"\n\s*\n", text) if p.strip()]
        return ParsedDocument(blocks=blocks, page_count=None)


class MarkdownParser(DocumentParser):
    extensions = (".md", ".markdown")
    _heading = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text_file(path)
        blocks: list[Block] = []
        buffer: list[str] = []
        in_code = False

        def flush() -> None:
            if buffer and "\n".join(buffer).strip():
                blocks.append(Block(text="\n".join(buffer).strip()))
            buffer.clear()

        for line in text.splitlines():
            if line.strip().startswith("```"):
                in_code = not in_code
                buffer.append(line)
                continue
            match = None if in_code else self._heading.match(line)
            if match:
                flush()
                blocks.append(Block(text=match.group(2), kind=BlockKind.HEADING, level=len(match.group(1))))
            elif not line.strip() and not in_code:
                flush()
            else:
                buffer.append(line)
        flush()
        return ParsedDocument(blocks=blocks)


class CsvParser(DocumentParser):
    """Each row becomes a self-describing ``column: value`` record."""

    extensions = (".csv",)

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text_file(path)
        try:
            dialect = csv.Sniffer().sniff(text[:10_000], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.reader(io.StringIO(text), dialect)
        rows = list(reader)
        if not rows:
            return ParsedDocument(blocks=[])
        header = [h.strip() or f"column_{i + 1}" for i, h in enumerate(rows[0])]
        blocks: list[Block] = [Block(text="Columns: " + ", ".join(header), kind=BlockKind.HEADING, level=1)]
        for row_no, row in enumerate(rows[1:], start=2):
            if not any(cell.strip() for cell in row):
                continue
            pairs = [
                f"{header[i] if i < len(header) else f'column_{i + 1}'}: {cell.strip()}"
                for i, cell in enumerate(row)
                if cell.strip()
            ]
            blocks.append(Block(text=f"Row {row_no}: " + "; ".join(pairs), kind=BlockKind.ROW))
        return ParsedDocument(blocks=blocks, metadata={"columns": header, "rows": len(rows) - 1})
