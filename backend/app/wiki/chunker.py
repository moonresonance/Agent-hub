"""Markdown, plain-text, and OCR-aware document chunker."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.errors import ValidationError
from app.wiki.tokenizer import estimate_tokens

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_PAGE_MARKER_RE = re.compile(r"^---\s*Page\s+(\d+)\s*---\s*$", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？.!?])\s*")


@dataclass(slots=True)
class TextChunk:
    chunk_index: int
    content: str
    char_count: int
    token_estimate: int
    heading: str | None = None
    page: int | None = None


def _split_sections(
    text: str, source_type: str
) -> list[tuple[str | None, int | None, str]]:
    """Split text into (heading, page, body) sections."""
    lines = text.splitlines()
    sections: list[tuple[str | None, int | None, str]] = []
    current_heading: str | None = None
    current_page: int | None = None
    buf: list[str] = []

    def _flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            sections.append((current_heading, current_page, body))
        buf.clear()

    for line in lines:
        stripped = line.strip()
        if source_type == "ocr":
            page_m = _PAGE_MARKER_RE.match(stripped)
            if page_m:
                _flush()
                current_page = int(page_m.group(1))
                continue
        head_m = _HEADING_RE.match(stripped)
        if head_m:
            _flush()
            current_heading = head_m.group(2).strip()
            buf.append(stripped)
            continue
        buf.append(line)

    _flush()
    return sections


def _split_oversized_unit(unit: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split an oversized paragraph/block along sentence boundaries or sliding windows."""
    if len(unit) <= chunk_size:
        return [unit]

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(unit) if s.strip()]
    if len(sentences) <= 1:
        # Hard sliding window fallback
        step = max(1, chunk_size - chunk_overlap)
        pieces: list[str] = []
        start = 0
        while start < len(unit):
            end = min(len(unit), start + chunk_size)
            piece = unit[start:end].strip()
            if piece:
                pieces.append(piece)
            if end >= len(unit):
                break
            start += step
        return pieces

    pieces = []
    current = ""
    for sent in sentences:
        if len(sent) > chunk_size:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(_split_oversized_unit(sent, chunk_size, chunk_overlap))
            continue
        candidate = f"{current} {sent}".strip() if current else sent
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            if current:
                pieces.append(current)
                overlap_seed = current[-chunk_overlap:].strip() if chunk_overlap > 0 else ""
                if overlap_seed and len(overlap_seed) + 1 + len(sent) <= chunk_size:
                    current = f"{overlap_seed} {sent}".strip()
                else:
                    current = sent
            else:
                current = sent
    if current:
        pieces.append(current)
    return pieces


def chunk_text(
    text: str,
    *,
    chunk_size: int = 500,
    chunk_overlap: int = 80,
    source_type: str = "markdown",
) -> list[TextChunk]:
    """Split text into overlapping chunks preserving Markdown headings and OCR pages."""
    if chunk_size < 50:
        raise ValidationError(
            "chunk_size must be at least 50.",
            details={"chunk_size": chunk_size},
        )
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValidationError(
            "chunk_overlap must satisfy 0 <= chunk_overlap < chunk_size.",
            details={"chunk_size": chunk_size, "chunk_overlap": chunk_overlap},
        )

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    sections = _split_sections(normalized, source_type=source_type)
    raw_chunks: list[tuple[str | None, int | None, str]] = []

    for heading, page, body in sections:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", body) if p.strip()]
        units: list[str] = []
        for para in paragraphs:
            units.extend(_split_oversized_unit(para, chunk_size, chunk_overlap))

        current = ""
        for unit in units:
            candidate = f"{current}\n\n{unit}".strip() if current else unit
            if len(candidate) <= chunk_size:
                current = candidate
            else:
                if current:
                    raw_chunks.append((heading, page, current))
                    if chunk_overlap > 0:
                        overlap_tail = current[-chunk_overlap:].strip()
                        overlap_candidate = f"{overlap_tail}\n\n{unit}".strip()
                        if overlap_tail and len(overlap_candidate) <= chunk_size:
                            current = overlap_candidate
                        else:
                            current = unit
                    else:
                        current = unit
                else:
                    current = unit
        if current:
            raw_chunks.append((heading, page, current))

    chunks: list[TextChunk] = []
    for idx, (heading, page, content) in enumerate(raw_chunks):
        chunks.append(
            TextChunk(
                chunk_index=idx,
                content=content,
                char_count=len(content),
                token_estimate=estimate_tokens(content),
                heading=heading,
                page=page,
            )
        )
    return chunks
