"""PDF parser (PyMuPDF) with per-page OCR fallback for scanned pages."""

from __future__ import annotations

import statistics
from pathlib import Path

import fitz  # PyMuPDF

from app.config import get_settings
from app.ingestion.ocr.tesseract import OCREngine, get_ocr_engine
from app.ingestion.parsers.base import Block, BlockKind, DocumentParser, ParsedDocument
from app.utils.errors import DocumentProcessingError
from app.utils.logging import get_logger

log = get_logger(__name__)


class PdfParser(DocumentParser):
    extensions = (".pdf",)

    def __init__(self, ocr: OCREngine | None = None) -> None:
        self.settings = get_settings()
        self.ocr = ocr

    def parse(self, path: Path) -> ParsedDocument:
        try:
            doc = fitz.open(path)
        except Exception as exc:
            raise DocumentProcessingError(f"Unreadable PDF: {exc}") from exc
        if doc.needs_pass:
            raise DocumentProcessingError("Encrypted PDFs are not supported")
        blocks: list[Block] = []
        ocr_pages = 0
        try:
            body_size = self._body_font_size(doc)
            for page_index, page in enumerate(doc):
                page_no = page_index + 1
                page_blocks = self._extract_page_blocks(page, page_no, body_size)
                text_chars = sum(len(b.text) for b in page_blocks)
                if text_chars < self.settings.ocr_min_chars_per_page and self.settings.ocr_enabled:
                    ocr_text = self._ocr_page(page)
                    if ocr_text.strip():
                        ocr_pages += 1
                        page_blocks = [
                            Block(text=para.strip(), page_number=page_no)
                            for para in ocr_text.split("\n\n")
                            if para.strip()
                        ]
                blocks.extend(page_blocks)
            metadata = {k: v for k, v in (doc.metadata or {}).items() if v}
            return ParsedDocument(blocks=blocks, page_count=doc.page_count, ocr_pages=ocr_pages, metadata=metadata)
        finally:
            doc.close()

    def _ocr_page(self, page: fitz.Page) -> str:
        engine = self.ocr or get_ocr_engine()
        if not engine.available():
            log.warning("ocr_unavailable", page=page.number + 1)
            return ""
        pix = page.get_pixmap(dpi=self.settings.ocr_dpi)
        return engine.image_to_text(pix.tobytes("png"))

    @staticmethod
    def _body_font_size(doc: fitz.Document) -> float:
        sizes: list[float] = []
        for page in doc.pages(0, min(doc.page_count, 5)):
            for block in page.get_text("dict").get("blocks", []):
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span.get("text", "").strip():
                            sizes.append(round(span.get("size", 0), 1))
        return statistics.median(sizes) if sizes else 11.0

    @staticmethod
    def _extract_page_blocks(page: fitz.Page, page_no: int, body_size: float) -> list[Block]:
        out: list[Block] = []
        for block in page.get_text("dict", sort=True).get("blocks", []):
            if block.get("type") != 0:
                continue
            lines: list[str] = []
            max_size = 0.0
            bold = True
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                lines.append("".join(s["text"] for s in line["spans"]))
                max_size = max(max_size, *(s.get("size", 0) for s in spans))
                bold = bold and all("bold" in s.get("font", "").lower() or s.get("flags", 0) & 16 for s in spans)
            text = "\n".join(lines).strip()
            if not text:
                continue
            is_heading = (
                len(text) < 150
                and "\n" not in text
                and (max_size >= body_size * 1.15 or (bold and len(text) < 100))
                and not text.endswith((".", ",", ";"))
            )
            if is_heading:
                level = 1 if max_size >= body_size * 1.5 else 2
                out.append(Block(text=text, kind=BlockKind.HEADING, level=level, page_number=page_no))
            else:
                out.append(Block(text=text, page_number=page_no))
        return out
