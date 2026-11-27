"""Wiki knowledge base package (tokenization, chunking, hybrid FTS5+vector RAG)."""

from app.wiki.chunker import TextChunk, chunk_text
from app.wiki.service import WikiService
from app.wiki.tokenizer import (
    build_fts_match_query,
    estimate_tokens,
    normalize_bm25_score,
    tokenize_for_fts,
)

__all__ = [
    "TextChunk",
    "WikiService",
    "build_fts_match_query",
    "chunk_text",
    "estimate_tokens",
    "normalize_bm25_score",
    "tokenize_for_fts",
]
