"""CJK/EN FTS5 pre-tokenizer and dual-backend VectorStore (sqlite-vec + NumPy fallback)."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from app.storage.db import DatabaseManager

_SEGMENT_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+|[A-Za-z0-9_]+")
_CJK_RE = re.compile(r"^[\u4e00-\u9fff\u3400-\u4dbf]+$")


@dataclass(slots=True)
class VectorHit:
    chunk_id: str
    score: float


def tokenize_for_fts(text: str) -> str:
    """Pre-tokenize text into CJK unigrams+bigrams and lowercase ASCII tokens for FTS5 unicode61."""
    if not text:
        return ""
    tokens: list[str] = []
    for segment in _SEGMENT_RE.findall(text):
        if _CJK_RE.match(segment):
            chars = list(segment)
            for idx, ch in enumerate(chars):
                tokens.append(ch)
                if idx + 1 < len(chars):
                    tokens.append(f"{ch}{chars[idx + 1]}")
        else:
            tokens.append(segment.lower())
    return " ".join(tokens)


def build_fts_match_query(query: str, operator: str = "AND") -> str:
    """Build a safe quoted FTS5 MATCH expression from raw user query text."""
    tokenized = tokenize_for_fts(query)
    if not tokenized:
        return ""
    deduped: list[str] = []
    seen: set[str] = set()
    for tok in tokenized.split():
        if tok not in seen:
            seen.add(tok)
            deduped.append(tok)
    if not deduped:
        return ""
    op = "OR" if operator.upper() == "OR" else "AND"
    quoted = [f'"{tok.replace(chr(34), "")}"' for tok in deduped]
    return f" {op} ".join(quoted)


def normalize_bm25_score(raw_bm25: float) -> float:
    """Convert SQLite negative bm25() score into a positive (0, 1] relevance score."""
    magnitude = max(0.0, -float(raw_bm25))
    return magnitude / (1.0 + magnitude)


def serialize_float32(vector: Sequence[float]) -> bytes:
    """Pack a sequence of floats as canonical little-endian float32 bytes."""
    arr = np.asarray(vector, dtype=np.float32)
    return arr.tobytes()


def deserialize_float32(blob: bytes) -> np.ndarray:
    """Unpack float32 bytes into a 1D NumPy array."""
    return np.frombuffer(blob, dtype=np.float32)


class VectorStore:
    """Hybrid sqlite-vec + pure-NumPy cosine vector store backed by SQLite."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def _get_vec0_dim(self) -> int | None:
        row = await self.db.fetchone(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'wiki_chunks_vec'"
        )
        if not row or not row["sql"]:
            return None
        match = re.search(r"float\[(\d+)\]", str(row["sql"]))
        return int(match.group(1)) if match else None

    async def ensure_vec_table(self, dim: int) -> None:
        """Create or recreate wiki_chunks_vec virtual table when sqlite_vec is active."""
        if self.db.vector_backend != "sqlite_vec" or dim <= 0:
            return
        current_dim = await self._get_vec0_dim()
        if current_dim == dim:
            return
        async with self.db.lock:
            conn = self.db.connection
            if conn.in_transaction:
                await self.db.rollback_shielded()
            try:
                await conn.execute("DROP TABLE IF EXISTS wiki_chunks_vec")
                await conn.execute(
                    f"CREATE VIRTUAL TABLE wiki_chunks_vec USING vec0("
                    f"chunk_id TEXT PRIMARY KEY, "
                    f"embedding float[{int(dim)}] distance_metric=cosine)"
                )
                await conn.commit()
            except BaseException:
                await self.db.rollback_shielded()
                raise

    async def upsert_chunk_vector(
        self,
        chunk_id: str,
        vector: Sequence[float],
        embedding_model: str = "",
    ) -> None:
        """Persist float32 vector BLOB on wiki_chunks (if present) and sync sqlite-vec index."""
        dim = len(vector)
        if dim == 0:
            return
        blob = serialize_float32(vector)
        await self.db.execute(
            """
            UPDATE wiki_chunks
            SET embedding_blob = ?, embedding_dim = ?, embedding_model = ?
            WHERE id = ?
            """,
            (blob, dim, embedding_model, chunk_id),
        )
        if self.db.vector_backend == "sqlite_vec":
            await self.ensure_vec_table(dim)
            async with self.db.lock:
                conn = self.db.connection
                if conn.in_transaction:
                    await self.db.rollback_shielded()
                try:
                    await conn.execute(
                        "DELETE FROM wiki_chunks_vec WHERE chunk_id = ?",
                        (chunk_id,),
                    )
                    await conn.execute(
                        "INSERT INTO wiki_chunks_vec (chunk_id, embedding) VALUES (?, ?)",
                        (chunk_id, blob),
                    )
                    await conn.commit()
                except BaseException:
                    await self.db.rollback_shielded()
                    raise

    async def delete_vectors(self, chunk_ids: list[str]) -> None:
        """Remove vector entries from wiki_chunks_vec if it exists."""
        if not chunk_ids or self.db.vector_backend != "sqlite_vec":
            return
        if await self._get_vec0_dim() is None:
            return
        async with self.db.transaction() as conn:
            for start in range(0, len(chunk_ids), 500):
                batch = chunk_ids[start : start + 500]
                placeholders = ",".join("?" for _ in batch)
                await conn.execute(
                    f"DELETE FROM wiki_chunks_vec WHERE chunk_id IN ({placeholders})",
                    tuple(batch),
                )

    async def rebuild_vec_index(self, dim: int) -> int:
        """Rebuild wiki_chunks_vec from canonical wiki_chunks rows for the given dimension."""
        if self.db.vector_backend != "sqlite_vec" or dim <= 0:
            return 0
        await self.ensure_vec_table(dim)
        rows = await self.db.fetchall(
            """
            SELECT id, embedding_blob FROM wiki_chunks
            WHERE embedding_blob IS NOT NULL AND embedding_dim = ?
            """,
            (dim,),
        )
        async with self.db.lock:
            conn = self.db.connection
            if conn.in_transaction:
                await self.db.rollback_shielded()
            try:
                await conn.execute("DELETE FROM wiki_chunks_vec")
                for row in rows:
                    await conn.execute(
                        "INSERT INTO wiki_chunks_vec (chunk_id, embedding) VALUES (?, ?)",
                        (row["id"], row["embedding_blob"]),
                    )
                await conn.commit()
            except BaseException:
                await self.db.rollback_shielded()
                raise
        return len(rows)

    async def search(
        self,
        query_vector: Sequence[float],
        top_k: int = 5,
        force_numpy: bool = False,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[VectorHit]:
        """Search nearest chunk vectors by cosine similarity."""
        if top_k <= 0 or not query_vector:
            return []

        doc_ids: tuple[str, ...] | None = None
        if allowed_document_ids is not None:
            doc_ids = tuple(
                dict.fromkeys(str(d).strip() for d in allowed_document_ids if str(d).strip())
            )
            if not doc_ids:
                return []

        q_arr = np.asarray(query_vector, dtype=np.float32)
        q_norm = float(np.linalg.norm(q_arr))
        if q_norm == 0.0 or math.isnan(q_norm):
            return []

        dim = int(q_arr.shape[0])

        if doc_ids is None and self.db.vector_backend == "sqlite_vec" and not force_numpy:
            vec_dim = await self._get_vec0_dim()
            if vec_dim == dim:
                q_blob = q_arr.tobytes()
                rows = await self.db.fetchall(
                    """
                    SELECT chunk_id, distance
                    FROM wiki_chunks_vec
                    WHERE embedding MATCH ? AND k = ? AND distance < 1.0
                    ORDER BY distance ASC
                    """,
                    (q_blob, int(top_k)),
                )
                hits: list[VectorHit] = []
                for row in rows:
                    if row["distance"] is None:
                        continue
                    score = 1.0 - float(row["distance"])
                    if score > 0.0:
                        hits.append(
                            VectorHit(
                                chunk_id=str(row["chunk_id"]),
                                score=score,
                            )
                        )
                return hits

        return await self._search_numpy(
            q_arr=q_arr,
            q_norm=q_norm,
            dim=dim,
            top_k=top_k,
            allowed_document_ids=doc_ids,
        )

    async def _search_numpy(
        self,
        q_arr: np.ndarray,
        q_norm: float,
        dim: int,
        top_k: int,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[VectorHit]:
        if allowed_document_ids:
            rows = await self.db.fetchall(
                """
                SELECT id, embedding_blob
                FROM wiki_chunks
                WHERE embedding_blob IS NOT NULL
                  AND embedding_dim = ?
                  AND document_id IN (SELECT value FROM json_each(?))
                """,
                (dim, json.dumps(list(allowed_document_ids))),
            )
        else:
            rows = await self.db.fetchall(
                """
                SELECT id, embedding_blob
                FROM wiki_chunks
                WHERE embedding_blob IS NOT NULL AND embedding_dim = ?
                """,
                (dim,),
            )
        if not rows:
            return []

        chunk_ids: list[str] = []
        vectors: list[np.ndarray] = []
        for row in rows:
            blob = row["embedding_blob"]
            if not blob:
                continue
            vec = deserialize_float32(blob)
            if vec.shape[0] != dim:
                continue
            chunk_ids.append(str(row["id"]))
            vectors.append(vec)

        if not vectors:
            return []

        matrix = np.vstack(vectors)
        norms = np.linalg.norm(matrix, axis=1)
        valid_mask = norms > 0.0
        if not np.any(valid_mask):
            return []

        scores = np.zeros(len(chunk_ids), dtype=np.float32)
        scores[valid_mask] = (matrix[valid_mask] @ q_arr) / (norms[valid_mask] * q_norm)

        ranked_indices = np.argsort(-scores)[:top_k]
        return [
            VectorHit(
                chunk_id=chunk_ids[int(idx)],
                score=max(0.0, float(scores[int(idx)])),
            )
            for idx in ranked_indices
            if scores[int(idx)] > 0.0
        ]
