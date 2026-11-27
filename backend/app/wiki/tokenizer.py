"""Wiki CJK/EN pre-tokenizer wrappers and CJK-aware token estimation."""

from __future__ import annotations

import re

from app.storage.vector_store import (
    build_fts_match_query,
    normalize_bm25_score,
    tokenize_for_fts,
)

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def estimate_tokens(text: str) -> int:
    """Estimate token count with CJK-awareness (1 CJK char ~ 1 token, ~4 ASCII chars/token)."""
    if not text:
        return 0
    cjk_count = len(_CJK_CHAR_RE.findall(text))
    non_cjk_chars = len(text) - cjk_count
    return max(1, cjk_count + (non_cjk_chars + 3) // 4)


__all__ = [
    "build_fts_match_query",
    "estimate_tokens",
    "normalize_bm25_score",
    "tokenize_for_fts",
]
