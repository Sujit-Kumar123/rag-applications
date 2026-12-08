from __future__ import annotations

import itertools
import shutil
from pathlib import Path

import pytest

from app.config import ChunkingStrategy
from app.ingestion.chunking.strategies import build_chunker
from app.ingestion.cleaning import clean_document
from app.ingestion.loaders.validation import validate_upload
from app.ingestion.parsers import get_parser
from app.ingestion.parsers.base import Block, BlockKind, ParsedDocument
from app.utils.errors import PayloadTooLargeError, UnsupportedFileError, ValidationError
from tests.fixtures import POLICY_PAGES, make_docx, make_pdf, make_scanned_pdf


def _write(tmp_path: Path, name: str, data: bytes | str) -> Path:
    p = tmp_path / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode())
    return p


# ------------------------------------------------------------- validation


def test_validate_accepts_supported_types() -> None:
    assert validate_upload("a.pdf", make_pdf(["hello"])).mime_type == "application/pdf"
    assert validate_upload("a.docx", make_docx([("p", "x")])).extension == ".docx"
    assert validate_upload("notes.md", b"# Title\ntext").mime_type == "text/markdown"
    assert validate_upload("data.csv", b"a,b\n1,2").mime_type == "text/csv"


def test_validate_rejects_spoofed_extension() -> None:
    with pytest.raises(UnsupportedFileError):
        validate_upload("evil.pdf", b"MZ\x90\x00 this is an exe")
    with pytest.raises(UnsupportedFileError):
        validate_upload("fake.txt", make_pdf(["x"]))  # binary PDF disguised as text
    with pytest.raises(UnsupportedFileError):
        validate_upload("bad.docx", b"PK\x03\x04garbage")


def test_validate_rejects_disallowed_and_empty_and_large(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(UnsupportedFileError):
        validate_upload("script.exe", b"abc")
    with pytest.raises(ValidationError):
        validate_upload("a.txt", b"")
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    with pytest.raises(PayloadTooLargeError):
        validate_upload("a.txt", b"x")


def test_validate_sanitises_path_traversal_names() -> None:
    v = validate_upload("../../etc/passwd.txt", b"hello")
    assert v.filename == "passwd.txt"


# ---------------------------------------------------------------- parsers


def test_pdf_parser_preserves_pages_and_headings(tmp_path: Path) -> None:
    doc = get_parser(".pdf").parse(_write(tmp_path, "h.pdf", make_pdf(POLICY_PAGES)))
    assert doc.page_count == 3
    headings = [b for b in doc.blocks if b.kind == BlockKind.HEADING]
    assert {h.text for h in headings} >= {"Annual Leave", "Remote Work"}
    leave = next(b for b in doc.blocks if "20 days" in b.text)
    assert leave.page_number == 2


def test_docx_parser_detects_headings(tmp_path: Path) -> None:
    data = make_docx([("h1", "Benefits"), ("p", "Dental is covered."), ("h2", "Vision"), ("p", "Glasses yearly.")])
    doc = get_parser(".docx").parse(_write(tmp_path, "b.docx", data))
    assert [b.text for b in doc.blocks if b.kind == BlockKind.HEADING] == ["Benefits", "Vision"]


def test_csv_parser_makes_self_describing_rows(tmp_path: Path) -> None:
    doc = get_parser(".csv").parse(_write(tmp_path, "d.csv", "name,days\nalice,20\nbob,25\n"))
    rows = [b.text for b in doc.blocks if b.kind == BlockKind.ROW]
    assert rows == ["Row 2: name: alice; days: 20", "Row 3: name: bob; days: 25"]


def test_markdown_parser_headings_and_code(tmp_path: Path) -> None:
    md = "# Intro\nHello world.\n\n## Setup\n```\n# not a heading\n```\n"
    doc = get_parser(".md").parse(_write(tmp_path, "r.md", md))
    assert [b.text for b in doc.blocks if b.kind == BlockKind.HEADING] == ["Intro", "Setup"]


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract OCR engine not installed")
def test_scanned_pdf_uses_ocr(tmp_path: Path) -> None:
    data = make_scanned_pdf("Scanned policy\nEmployees receive 20 days of leave.")
    doc = get_parser(".pdf").parse(_write(tmp_path, "scan.pdf", data))
    assert doc.ocr_pages == 1
    assert "20 days" in doc.text


def test_scanned_pdf_without_ocr_engine_yields_no_text(tmp_path: Path) -> None:
    """Without an OCR engine a scanned page produces no blocks (ingestion then fails clearly)."""
    from app.ingestion.ocr.tesseract import OCREngine
    from app.ingestion.parsers.pdf import PdfParser

    class Unavailable(OCREngine):
        def available(self) -> bool:
            return False

        def image_to_text(self, image_bytes: bytes) -> str:  # pragma: no cover
            raise AssertionError

    doc = PdfParser(ocr=Unavailable()).parse(_write(tmp_path, "scan.pdf", make_scanned_pdf("Hello")))
    assert doc.blocks == [] and doc.ocr_pages == 0


def test_scanned_pdf_with_ocr_engine_interface(tmp_path: Path) -> None:
    """The OCR path is invoked for text-less pages and its output is page-attributed."""
    from app.ingestion.ocr.tesseract import OCREngine
    from app.ingestion.parsers.pdf import PdfParser

    class Recording(OCREngine):
        def __init__(self) -> None:
            self.images = 0

        def available(self) -> bool:
            return True

        def image_to_text(self, image_bytes: bytes) -> str:
            assert image_bytes.startswith(b"\x89PNG")
            self.images += 1
            return "Recognised text from the scan."

    engine = Recording()
    doc = PdfParser(ocr=engine).parse(_write(tmp_path, "scan.pdf", make_scanned_pdf("Hello")))
    assert engine.images == 1 and doc.ocr_pages == 1
    assert doc.blocks[0].page_number == 1


# --------------------------------------------------------------- cleaning


def test_cleaning_removes_page_numbers_headers_and_duplicates() -> None:
    long_para = "This paragraph is long enough to be considered for duplicate removal by the cleaner."
    blocks = []
    for page in range(1, 5):
        blocks += [
            Block("ACME Corp Confidential", page_number=page),
            Block(f"Page {page} of 4", page_number=page),
            Block(long_para if page < 3 else f"Unique content {page}", page_number=page),
        ]
    cleaned = clean_document(ParsedDocument(blocks=blocks, page_count=4))
    texts = [b.text for b in cleaned.blocks]
    assert "ACME Corp Confidential" not in texts
    assert not any(t.startswith("Page ") for t in texts)
    assert texts.count(long_para) == 1


# --------------------------------------------------------------- chunking


@pytest.fixture
def parsed() -> ParsedDocument:
    blocks = [Block("Annual Leave", BlockKind.HEADING, 1, 2)]
    blocks += [Block(f"Sentence number {i} about leave policy details. " * 3, page_number=2) for i in range(6)]
    blocks += [Block("Remote Work", BlockKind.HEADING, 1, 3)]
    blocks += [Block(f"Remote sentence {i} explains working from home rules. " * 3, page_number=3) for i in range(6)]
    return ParsedDocument(blocks=blocks, page_count=3)


@pytest.mark.parametrize("strategy", [ChunkingStrategy.FIXED, ChunkingStrategy.RECURSIVE, ChunkingStrategy.STRUCTURE])
async def test_chunkers_respect_size_and_keep_pages(strategy: ChunkingStrategy, parsed: ParsedDocument) -> None:
    chunker = build_chunker(strategy, chunk_size=400, chunk_overlap=50)
    chunks = await chunker.chunk(parsed)
    assert len(chunks) > 2
    for c in chunks:
        assert len(c.content) <= 400 + 60  # structure prefix allowance
        assert c.page_start in (2, 3) and c.page_end in (2, 3)


async def test_structure_chunker_never_crosses_sections(parsed: ParsedDocument) -> None:
    chunks = await build_chunker(ChunkingStrategy.STRUCTURE, chunk_size=400, chunk_overlap=50).chunk(parsed)
    for c in chunks:
        assert c.section_title in ("Annual Leave", "Remote Work")
        assert not ("leave policy" in c.content and "working from home" in c.content)


async def test_recursive_chunker_overlap(parsed: ParsedDocument) -> None:
    chunks = await build_chunker(ChunkingStrategy.RECURSIVE, chunk_size=300, chunk_overlap=100).chunk(parsed)
    shared = sum(
        1
        for a, b in itertools.pairwise(chunks)
        if a.content.split()[-3:] == b.content.split()[-3:] or a.content[-40:] in b.content
    )
    assert shared >= 1


async def test_semantic_chunker_splits_on_topic_shift(parsed: ParsedDocument) -> None:
    class TopicEmbedder:
        model_name, dimension = "topic", 2

        async def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] if "leave" in t.lower() and "remote" not in t.lower() else [0.0, 1.0] for t in texts]

        async def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.0]

    chunker = build_chunker(ChunkingStrategy.SEMANTIC, embedder=TopicEmbedder(), chunk_size=1500, chunk_overlap=0)
    chunks = await chunker.chunk(parsed)
    assert len(chunks) >= 2
    assert all(not ("leave policy" in c.content and "working from home" in c.content) for c in chunks)


def test_invalid_overlap_rejected() -> None:
    with pytest.raises(ValueError):
        build_chunker(ChunkingStrategy.FIXED, chunk_size=100, chunk_overlap=100)
