"""Builders for test documents (PDF, scanned PDF, DOCX, CSV, Markdown)."""

from __future__ import annotations

import io

import fitz


def make_pdf(pages: list[str]) -> bytes:
    """Text PDF; each list item is one page. Lines starting with '# ' become large headings."""
    doc = fitz.open()
    for content in pages:
        page = doc.new_page()
        y = 72
        for line in content.split("\n"):
            size = 18 if line.startswith("# ") else 11
            text = line[2:] if line.startswith("# ") else line
            page.insert_text((72, y), text, fontsize=size)
            y += size + 8
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def make_scanned_pdf(text: str) -> bytes:
    """Image-only PDF (no text layer): rasterise a text page, embed it as an image."""
    src = fitz.open()
    page = src.new_page()
    y = 72
    for line in text.split("\n"):
        page.insert_text((72, y), line, fontsize=16)
        y += 26
    pix = page.get_pixmap(dpi=200)
    src.close()
    out = fitz.open()
    p = out.new_page()
    p.insert_image(p.rect, stream=pix.tobytes("png"))
    data = out.tobytes()
    out.close()
    return data


def make_docx(paragraphs: list[tuple[str, str]]) -> bytes:
    """paragraphs: [(style, text)] where style is 'h1', 'h2' or 'p'."""
    import docx

    d = docx.Document()
    for style, text in paragraphs:
        if style == "h1":
            d.add_heading(text, level=1)
        elif style == "h2":
            d.add_heading(text, level=2)
        else:
            d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


POLICY_PAGES = [
    "# Employee Handbook 2025\nThis handbook describes company policies for all employees.\n"
    "It applies to full-time staff based in all offices.",
    "# Annual Leave\nFull-time employees are entitled to 20 days of paid annual leave per year.\n"
    "Unused leave of up to 5 days may be carried over to the next year.",
    "# Remote Work\nEmployees may work remotely up to 3 days per week with manager approval.\n"
    "A home office stipend of 300 EUR is paid once per year.",
]
