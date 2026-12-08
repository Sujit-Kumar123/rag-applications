"""Parser interface and the intermediate document representation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class BlockKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    TABLE = "table"
    LIST_ITEM = "list_item"
    ROW = "row"


@dataclass
class Block:
    text: str
    kind: BlockKind = BlockKind.PARAGRAPH
    level: int = 0  # heading level (1 = top)
    page_number: int | None = None


@dataclass
class ParsedDocument:
    blocks: list[Block]
    page_count: int | None = None
    ocr_pages: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


class DocumentParser(ABC):
    """Turns a file on disk into ordered, page-annotated blocks."""

    extensions: tuple[str, ...] = ()

    @abstractmethod
    def parse(self, path: Path) -> ParsedDocument: ...
