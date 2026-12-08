"""Chunking strategies: fixed, recursive, semantic and structure-aware.

All strategies operate on page-annotated blocks and emit chunks that keep
``page_start``/``page_end`` and the active ``section_title`` so citations can
point to the exact page and section.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.config import ChunkingStrategy, get_settings
from app.ingestion.embeddings.providers import EmbeddingProvider
from app.ingestion.parsers.base import Block, BlockKind, ParsedDocument
from app.utils.text import split_sentences


@dataclass
class Chunk:
    content: str
    page_start: int | None = None
    page_end: int | None = None
    section_title: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class _Unit:
    """Smallest piece of text carrying its provenance."""

    text: str
    page: int | None
    section: str | None


def _units_from_blocks(blocks: list[Block]) -> list[_Unit]:
    units: list[_Unit] = []
    heading_stack: list[tuple[int, str]] = []
    for b in blocks:
        if b.kind == BlockKind.HEADING:
            while heading_stack and heading_stack[-1][0] >= b.level:
                heading_stack.pop()
            heading_stack.append((b.level, b.text))
        section = " > ".join(h for _, h in heading_stack) or None
        units.append(_Unit(text=b.text, page=b.page_number, section=section))
    return units


def _pages(units: list[_Unit]) -> tuple[int | None, int | None]:
    pages = [u.page for u in units if u.page is not None]
    return (min(pages), max(pages)) if pages else (None, None)


def _make_chunk(units: list[_Unit], text: str | None = None) -> Chunk:
    start, end = _pages(units)
    sections = [u.section for u in units if u.section]
    return Chunk(
        content=text if text is not None else "\n\n".join(u.text for u in units),
        page_start=start,
        page_end=end,
        section_title=sections[0] if sections else None,
    )


class Chunker(ABC):
    def __init__(self, chunk_size: int, chunk_overlap: int) -> None:
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be < chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    @abstractmethod
    async def chunk(self, doc: ParsedDocument) -> list[Chunk]: ...


class FixedSizeChunker(Chunker):
    """Sliding character window over the document, tracking page boundaries."""

    async def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        units = _units_from_blocks(doc.blocks)
        # Build a flat string with offset -> unit mapping.
        text_parts: list[str] = []
        offsets: list[tuple[int, int, _Unit]] = []
        pos = 0
        for u in units:
            text_parts.append(u.text)
            offsets.append((pos, pos + len(u.text), u))
            pos += len(u.text) + 2
        full = "\n\n".join(text_parts)
        chunks: list[Chunk] = []
        step = self.chunk_size - self.chunk_overlap
        for start in range(0, max(1, len(full)), step):
            end = min(len(full), start + self.chunk_size)
            piece = full[start:end].strip()
            if piece:
                covered = [u for s, e, u in offsets if s < end and e > start]
                chunks.append(_make_chunk(covered, piece))
            if end >= len(full):
                break
        return chunks


class RecursiveCharacterChunker(Chunker):
    """Split on paragraph → line → sentence → word boundaries until pieces fit."""

    separators = ["\n\n", "\n", ". ", "; ", ", ", " "]

    def _split(self, text: str, separators: list[str]) -> list[str]:
        if len(text) <= self.chunk_size:
            return [text]
        if not separators:
            return [text[i : i + self.chunk_size] for i in range(0, len(text), self.chunk_size)]
        sep, rest = separators[0], separators[1:]
        parts = [p for p in text.split(sep) if p.strip()]
        if len(parts) == 1:
            return self._split(text, rest)
        out: list[str] = []
        for p in parts:
            piece = p if sep.strip() == "" or p.endswith(sep.strip()) else p + sep.rstrip()
            out.extend(self._split(piece.strip(), rest) if len(piece) > self.chunk_size else [piece.strip()])
        return out

    def _merge(self, pieces: list[tuple[str, _Unit]]) -> list[Chunk]:
        chunks: list[Chunk] = []
        current: list[tuple[str, _Unit]] = []
        size = 0
        for text, unit in pieces:
            if current and size + len(text) + 1 > self.chunk_size:
                chunks.append(_make_chunk([u for _, u in current], " ".join(t for t, _ in current)))
                # Carry trailing pieces as overlap.
                overlap: list[tuple[str, _Unit]] = []
                osize = 0
                for t, u in reversed(current):
                    if osize + len(t) > self.chunk_overlap:
                        break
                    overlap.insert(0, (t, u))
                    osize += len(t) + 1
                current, size = overlap, osize
            current.append((text, unit))
            size += len(text) + 1
        if current:
            chunks.append(_make_chunk([u for _, u in current], " ".join(t for t, _ in current)))
        return chunks

    async def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        units = _units_from_blocks(doc.blocks)
        pieces = [(p, u) for u in units for p in self._split(u.text, self.separators) if p.strip()]
        return self._merge(pieces)


class StructureAwareChunker(RecursiveCharacterChunker):
    """Never let a chunk span two sections; heading text is prefixed for context."""

    async def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        units = _units_from_blocks(doc.blocks)
        groups: list[list[_Unit]] = []
        for u in units:
            if not groups or groups[-1][-1].section != u.section:
                groups.append([])
            groups[-1].append(u)
        chunks: list[Chunk] = []
        for group in groups:
            section = group[0].section
            body_units = [u for u in group if not (section and u.text == section.split(" > ")[-1])]
            if not body_units:
                continue
            pieces = [(p, u) for u in body_units for p in self._split(u.text, self.separators) if p.strip()]
            for c in self._merge(pieces):
                if section:
                    c.content = f"[{section}]\n{c.content}"
                    c.section_title = section
                chunks.append(c)
        return chunks


class SemanticChunker(Chunker):
    """Break where consecutive-sentence embedding similarity drops sharply."""

    def __init__(
        self,
        chunk_size: int,
        chunk_overlap: int,
        embedder: EmbeddingProvider,
        breakpoint_percentile: float = 90.0,
    ) -> None:
        super().__init__(chunk_size, chunk_overlap)
        self.embedder = embedder
        self.breakpoint_percentile = breakpoint_percentile

    async def chunk(self, doc: ParsedDocument) -> list[Chunk]:
        units = _units_from_blocks(doc.blocks)
        sentences: list[_Unit] = [
            _Unit(text=s, page=u.page, section=u.section) for u in units for s in split_sentences(u.text)
        ]
        if len(sentences) <= 2:
            return [_make_chunk(sentences)] if sentences else []
        vectors = np.array(await self.embedder.embed_documents([s.text for s in sentences]))
        vectors = vectors / np.clip(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9, None)
        # Distance at boundary i (between sentence i and i+1): mean of the left context
        # window vs mean of the right context window — stable and exactly localised.
        w = 2
        distances_list = []
        for i in range(len(sentences) - 1):
            left = vectors[max(0, i - w + 1) : i + 1].mean(axis=0)
            right = vectors[i + 1 : i + 1 + w].mean(axis=0)
            cos = float(left @ right / (np.linalg.norm(left) * np.linalg.norm(right) + 1e-9))
            distances_list.append(1 - cos)
        distances = np.array(distances_list)
        threshold = max(float(np.percentile(distances, self.breakpoint_percentile)), 1e-6)

        chunks: list[Chunk] = []
        current: list[_Unit] = []
        size = 0
        for i, sent in enumerate(sentences):
            current.append(sent)
            size += len(sent.text) + 1
            # Break only at local peaks of the distance curve above the percentile threshold.
            is_break = (
                i < len(distances)
                and distances[i] >= threshold
                and (i == 0 or distances[i] >= distances[i - 1])
                and (i + 1 >= len(distances) or distances[i] >= distances[i + 1])
            )
            if (is_break and size >= self.chunk_size * 0.25) or size >= self.chunk_size:
                chunks.append(_make_chunk(current, " ".join(s.text for s in current)))
                current, size = [], 0
        if current:
            chunks.append(_make_chunk(current, " ".join(s.text for s in current)))
        return chunks


def build_chunker(
    strategy: ChunkingStrategy | str | None = None,
    embedder: EmbeddingProvider | None = None,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> Chunker:
    settings = get_settings()
    strategy = ChunkingStrategy(strategy or settings.chunk_strategy)
    size = chunk_size or settings.chunk_size
    overlap = settings.chunk_overlap if chunk_overlap is None else chunk_overlap
    match strategy:
        case ChunkingStrategy.FIXED:
            return FixedSizeChunker(size, overlap)
        case ChunkingStrategy.RECURSIVE:
            return RecursiveCharacterChunker(size, overlap)
        case ChunkingStrategy.STRUCTURE:
            return StructureAwareChunker(size, overlap)
        case ChunkingStrategy.SEMANTIC:
            if embedder is None:
                raise ValueError("Semantic chunking requires an embedding provider")
            return SemanticChunker(size, overlap, embedder, settings.semantic_breakpoint_percentile)
    raise ValueError(f"Unknown chunking strategy {strategy}")


def drop_tiny_chunks(chunks: list[Chunk], min_chars: int = 20) -> list[Chunk]:
    return [c for c in chunks if len(re.sub(r"\s+", "", c.content)) >= min_chars or len(chunks) == 1]


__all__ = [
    "Chunk",
    "Chunker",
    "FixedSizeChunker",
    "RecursiveCharacterChunker",
    "SemanticChunker",
    "StructureAwareChunker",
    "build_chunker",
    "drop_tiny_chunks",
]
