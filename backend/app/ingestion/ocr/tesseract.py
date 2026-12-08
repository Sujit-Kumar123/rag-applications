"""OCR engine for scanned PDF pages (Tesseract via pytesseract)."""

from __future__ import annotations

import io
import shutil
from abc import ABC, abstractmethod

from app.config import get_settings
from app.utils.errors import DocumentProcessingError
from app.utils.logging import get_logger

log = get_logger(__name__)


class OCREngine(ABC):
    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def image_to_text(self, image_bytes: bytes) -> str: ...


class TesseractOCR(OCREngine):
    def __init__(self, language: str | None = None, tesseract_cmd: str | None = None) -> None:
        settings = get_settings()
        self.language = language or settings.ocr_language
        self.tesseract_cmd = tesseract_cmd or settings.tesseract_cmd or shutil.which("tesseract")

    def available(self) -> bool:
        return bool(self.tesseract_cmd)

    def image_to_text(self, image_bytes: bytes) -> str:
        if not self.available():
            raise DocumentProcessingError("Scanned PDF requires OCR but Tesseract is not installed (set TESSERACT_CMD)")
        import pytesseract
        from PIL import Image

        pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd
        with Image.open(io.BytesIO(image_bytes)) as img:
            return pytesseract.image_to_string(img, lang=self.language)


def get_ocr_engine() -> OCREngine:
    return TesseractOCR()
