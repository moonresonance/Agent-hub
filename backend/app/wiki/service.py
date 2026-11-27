"""Wiki knowledge base service: ingestion, CJK/EN FTS5 + vector RRF search, reindex."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.core.config import Settings
from app.core.errors import (
    BadRequestError,
    NotFoundError,
    PayloadTooLargeError,
    ProviderError,
    ValidationError,
)
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.embedding_client import EmbeddingClient
from app.providers.llm_client import LLMClient, LLMMessage
from app.providers.ocr_client import OCRClient
from app.providers.rerank_client import RerankerClient
from app.storage.db import DatabaseManager
from app.storage.vector_store import (
    VectorStore,
    build_fts_match_query,
    normalize_bm25_score,
    serialize_float32,
    tokenize_for_fts,
)
from app.wiki.chunker import chunk_text

_ALLOWED_WIKI_SOURCE_TYPES = frozenset({"manual", "markdown", "text", "ocr", "file"})
_ALLOWED_WIKI_FILE_EXTS = frozenset({".md", ".txt", ".pdf"})
_ALLOWED_SEARCH_MODES = frozenset({"hybrid", "fts", "vector"})
_RRF_K = 60

_EN_DEICTIC_RE = re.compile(
    r"\b(?:it|its|they|them|their|this|that|these|those|he|she|him|her)\b",
    re.IGNORECASE,
)
_CJK_DEICTIC_MARKERS = (
    "它们",
    "这个",
    "那个",
    "这些",
    "那些",
    "上述",
    "其中",
    "前者",
    "后者",
    "它",
    "该",
)
_QUESTION_PREFIX_RE = re.compile(
    r"^(?:请问|请解释|请说明|介绍一下|什么是|如何|怎么|怎样|"
    r"what\s+is|what\s+are|how\s+does|how\s+do|explain|describe|tell\s+me\s+about)\s*",
    re.IGNORECASE,
)
_TOPIC_TOKEN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]{2,}|[A-Za-z0-9_-]{2,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "about",
        "that",
        "this",
        "what",
        "how",
        "does",
        "explain",
        "tell",
        "please",
        "are",
        "is",
        "in",
        "on",
        "to",
        "of",
        "请问",
        "什么",
        "如何",
        "怎么",
        "这个",
        "那个",
        "一下",
        "介绍",
        "说明",
    }
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _validate_non_negative_weight(val: Any, name: str, *, max_val: float | None = None) -> float:
    if isinstance(val, bool):
        raise ValidationError(f"{name} must be a number.")
    try:
        parsed = float(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{name} must be a valid number.") from exc
    if not math.isfinite(parsed) or parsed < 0.0:
        raise ValidationError(f"{name} must be a finite number >= 0.")
    if max_val is not None and parsed > max_val:
        raise ValidationError(f"{name} must be <= {max_val}.")
    return parsed


def resolve_hybrid_weights(
    fts_weight: float | None,
    vector_weight: float | None,
    alpha: float | None,
) -> tuple[float, float]:
    """Validate and normalize tunable hybrid search weights (w_fts, w_vec)."""
    if alpha is not None and (fts_weight is not None or vector_weight is not None):
        raise ValidationError("Specify either alpha or fts_weight/vector_weight, not both.")

    if fts_weight is not None or vector_weight is not None:
        if fts_weight is not None and vector_weight is not None:
            fts_w = _validate_non_negative_weight(fts_weight, "fts_weight")
            vec_w = _validate_non_negative_weight(vector_weight, "vector_weight")
        elif fts_weight is not None:
            fts_w = _validate_non_negative_weight(fts_weight, "fts_weight")
            vec_w = max(0.0, 1.0 - fts_w) if fts_w <= 1.0 else 0.5
        else:
            vec_w = _validate_non_negative_weight(vector_weight, "vector_weight")
            fts_w = max(0.0, 1.0 - vec_w) if vec_w <= 1.0 else 0.5

        total = fts_w + vec_w
        if total <= 0.0:
            raise ValidationError("fts_weight + vector_weight must be greater than 0.")
        return fts_w / total, vec_w / total

    if alpha is not None:
        w_vec = _validate_non_negative_weight(alpha, "alpha", max_val=1.0)
        return 1.0 - w_vec, w_vec

    return 0.5, 0.5


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _dedupe_queries(candidates: list[str], limit: int = 3) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        cleaned = re.sub(r"\s+", " ", str(item or "")).strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _local_rewrite_queries(clean_query: str, history: list[dict[str, str]]) -> list[str]:
    candidates: list[str] = []
    has_deictic = bool(_EN_DEICTIC_RE.search(clean_query)) or any(
        m in clean_query for m in _CJK_DEICTIC_MARKERS
    )
    if history and (has_deictic or len(clean_query) <= 16):
        prior_texts = [
            m["content"]
            for m in reversed(history)
            if m.get("role") == "user" and str(m.get("content", "")).strip()
        ]
        if not prior_texts:
            prior_texts = [
                m["content"]
                for m in reversed(history)
                if str(m.get("content", "")).strip()
            ]
        topic_terms: list[str] = []
        seen_terms: set[str] = set()
        for text in prior_texts[:2]:
            for tok in _TOPIC_TOKEN_RE.findall(text):
                low = tok.lower()
                if low in _STOPWORDS or low in seen_terms or low in clean_query.lower():
                    continue
                seen_terms.add(low)
                topic_terms.append(tok)
                if len(topic_terms) >= 5:
                    break
            if len(topic_terms) >= 5:
                break
        if topic_terms:
            candidates.append(f"{' '.join(topic_terms)} {clean_query}")

    candidates.append(clean_query)

    stripped = _QUESTION_PREFIX_RE.sub("", clean_query).strip(" ?？。!！,，")
    if stripped and stripped.lower() != clean_query.lower():
        candidates.append(stripped)

    return _dedupe_queries(candidates, limit=3) or [clean_query]


class WikiService:
    """Manages Wiki document ingestion, chunking, hybrid RAG search, and reindexing."""

    def __init__(
        self,
        db: DatabaseManager,
        vector_store: VectorStore,
        embedding_client: EmbeddingClient,
        tracer: ObservabilityService,
        settings: Settings,
        ocr_client: OCRClient | None = None,
        llm_client: LLMClient | None = None,
        rerank_client: RerankerClient | None = None,
    ) -> None:
        self.db = db
        self.vector_store = vector_store
        self.embedding_client = embedding_client
        self.tracer = tracer
        self.settings = settings
        self.ocr_client = ocr_client
        self.llm_client = llm_client
        self.rerank_client = rerank_client

    async def list_documents(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT id, title, source_type, source_ref, tags_json, content_hash,
                   chunk_count, embedding_model, embedding_dim, LENGTH(raw_content) AS char_count,
                   created_at, updated_at
            FROM wiki_documents
            ORDER BY updated_at DESC
            LIMIT ? OFFSET ?
            """,
            (int(limit), int(offset)),
        )
        return [self._doc_row_to_dict(r) for r in rows]

    async def get_document(self, document_id: str) -> dict[str, Any]:
        row = await self.db.fetchone(
            """
            SELECT id, title, source_type, source_ref, tags_json, content_hash,
                   chunk_count, embedding_model, embedding_dim, LENGTH(raw_content) AS char_count,
                   created_at, updated_at
            FROM wiki_documents
            WHERE id = ?
            """,
            (document_id,),
        )
        if row is None:
            raise NotFoundError(f"Wiki document '{document_id}' not found.")
        return self._doc_row_to_dict(row)

    async def get_document_chunks(self, document_id: str) -> list[dict[str, Any]]:
        await self.get_document(document_id)
        rows = await self.db.fetchall(
            """
            SELECT id, document_id, chunk_index, content, char_count, token_estimate,
                   embedding_model, embedding_dim, metadata_json, created_at
            FROM wiki_chunks
            WHERE document_id = ?
            ORDER BY chunk_index ASC
            """,
            (document_id,),
        )
        return [
            {
                "id": str(r["id"]),
                "document_id": str(r["document_id"]),
                "chunk_index": int(r["chunk_index"]),
                "content": str(r["content"]),
                "char_count": int(r["char_count"]),
                "token_estimate": int(r["token_estimate"]),
                "embedding_model": str(r["embedding_model"]),
                "embedding_dim": int(r["embedding_dim"]),
                "metadata": json.loads(r["metadata_json"] or "{}"),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]

    async def ingest_text(
        self,
        *,
        title: str,
        content: str,
        source_type: str = "manual",
        source_ref: str | None = None,
        tags: list[str] | None = None,
        chunk_size: int = 500,
        chunk_overlap: int = 80,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValidationError("Document title must not be empty.")
        if not content or not content.strip():
            raise BadRequestError("Document content must not be empty.")
        if source_type not in _ALLOWED_WIKI_SOURCE_TYPES:
            raise ValidationError(
                f"Unsupported source_type '{source_type}'.",
                details={"allowed": sorted(_ALLOWED_WIKI_SOURCE_TYPES)},
            )

        clean_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        chunks = chunk_text(
            content,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            source_type=source_type,
        )
        if not chunks:
            raise BadRequestError("Document produced no indexable chunks.")

        span_cm = (
            parent_span.child(
                "wiki.ingest",
                "wiki",
                inputs={"title": clean_title, "source_type": source_type, "chunks": len(chunks)},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "wiki.ingest",
                "wiki",
                inputs={"title": clean_title, "source_type": source_type, "chunks": len(chunks)},
            )
        )

        async with span_cm as span:
            emb_res = await self.embedding_client.embed(
                [c.content for c in chunks],
                parent_span=span,
            )
            doc_id = str(uuid.uuid4())
            now = _now_iso()
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            title_fts = tokenize_for_fts(clean_title)
            chunk_ids: list[str] = []
            vec_records: list[tuple[str, bytes]] = []

            async with self.db.transaction() as conn:
                await conn.execute(
                    """
                    INSERT INTO wiki_documents (
                        id, title, source_type, source_ref, tags_json, raw_content,
                        content_hash, chunk_count, embedding_model, embedding_dim,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        clean_title,
                        source_type,
                        source_ref,
                        json.dumps(clean_tags, ensure_ascii=False),
                        content,
                        content_hash,
                        len(chunks),
                        emb_res.model,
                        emb_res.dimensions,
                        now,
                        now,
                    ),
                )

                for chunk, vec in zip(chunks, emb_res.vectors, strict=True):
                    chunk_id = str(uuid.uuid4())
                    chunk_ids.append(chunk_id)
                    tokenized = tokenize_for_fts(chunk.content)
                    blob = serialize_float32(vec)
                    vec_records.append((chunk_id, blob))
                    chunk_meta = {
                        "heading": chunk.heading,
                        "page": chunk.page,
                    }
                    await conn.execute(
                        """
                        INSERT INTO wiki_chunks (
                            id, document_id, chunk_index, content, tokenized_content,
                            char_count, token_estimate, embedding_blob, embedding_dim,
                            embedding_model, metadata_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            chunk_id,
                            doc_id,
                            chunk.chunk_index,
                            chunk.content,
                            tokenized,
                            chunk.char_count,
                            chunk.token_estimate,
                            blob,
                            emb_res.dimensions,
                            emb_res.model,
                            json.dumps(chunk_meta, ensure_ascii=False),
                            now,
                        ),
                    )
                    await conn.execute(
                        """
                        INSERT INTO wiki_chunks_fts (
                            chunk_id, document_id, title, tokenized_content
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (chunk_id, doc_id, title_fts, tokenized),
                    )

            if self.db.vector_backend == "sqlite_vec" and vec_records:
                await self.vector_store.ensure_vec_table(emb_res.dimensions)
                async with self.db.lock:
                    conn = self.db.connection
                    if conn.in_transaction:
                        await self.db.rollback_shielded()
                    try:
                        for chunk_id, blob in vec_records:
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

            span.set_outputs(
                {
                    "document_id": doc_id,
                    "chunk_count": len(chunks),
                    "embedding_dim": emb_res.dimensions,
                }
            )
            return {
                "document_id": doc_id,
                "id": doc_id,
                "title": clean_title,
                "source_type": source_type,
                "source_ref": source_ref,
                "tags": clean_tags,
                "chunk_count": len(chunks),
                "embedding_model": emb_res.model,
                "embedding_dim": emb_res.dimensions,
                "created_at": now,
            }

    async def ingest_file(
        self,
        *,
        filename: str,
        content_bytes: bytes,
        title: str | None = None,
        tags: list[str] | None = None,
        chunk_size: int = 500,
        chunk_overlap: int = 80,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        if len(content_bytes) == 0:
            raise BadRequestError("Uploaded file is empty.")
        if len(content_bytes) > self.settings.max_upload_bytes:
            raise PayloadTooLargeError(
                f"File exceeds max upload size ({self.settings.max_upload_bytes} bytes).",
                details={
                    "max_upload_bytes": self.settings.max_upload_bytes,
                    "size_bytes": len(content_bytes),
                },
            )

        safe_name = Path(filename or "").name
        ext = Path(safe_name).suffix.lower()
        if ext not in _ALLOWED_WIKI_FILE_EXTS:
            raise BadRequestError(
                f"Unsupported Wiki file extension '{ext or '<none>'}'.",
                details={"allowed_extensions": sorted(_ALLOWED_WIKI_FILE_EXTS)},
            )

        if ext == ".pdf":
            if not content_bytes.lstrip().startswith(b"%PDF-"):
                raise BadRequestError("Invalid or corrupted PDF file.")
            try:
                reader = PdfReader(io.BytesIO(content_bytes))
                _ = len(reader.pages)
            except Exception as exc:
                raise BadRequestError(
                    f"Invalid or corrupted PDF file: {exc}",
                    details={"filename": safe_name},
                ) from exc

            if self.ocr_client is not None and "pypdf" in self.ocr_client.available_engines():
                ocr_res = await self.ocr_client.extract(
                    content_bytes,
                    filename=safe_name,
                    mime_type="application/pdf",
                    engine="pypdf",
                    languages="ch,en",
                    profile={
                        "id": "wiki-pypdf",
                        "provider_type": "pypdf",
                        "languages": "ch,en",
                        "model": "pypdf",
                    },
                    parent_span=parent_span,
                )
                text = ocr_res.text
            else:
                text = "\n\n".join((p.extract_text() or "").strip() for p in reader.pages).strip()

            if not text.strip():
                raise BadRequestError("PDF file contains no extractable text.")
            source_type = "file"
        else:
            if b"\x00" in content_bytes:
                raise BadRequestError("Uploaded text file contains binary null bytes.")
            try:
                text = content_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise BadRequestError(
                    "Uploaded file must be valid UTF-8 text.",
                    details={"filename": safe_name},
                ) from exc
            source_type = "markdown" if ext == ".md" else "text"

        resolved_title = (title or Path(safe_name).stem or "Untitled").strip()
        return await self.ingest_text(
            title=resolved_title,
            content=text,
            source_type=source_type,
            source_ref=safe_name,
            tags=tags,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            parent_span=parent_span,
        )

    async def delete_document(self, document_id: str) -> dict[str, Any]:
        await self.get_document(document_id)
        chunk_rows = await self.db.fetchall(
            "SELECT id FROM wiki_chunks WHERE document_id = ?",
            (document_id,),
        )
        chunk_ids = [str(r["id"]) for r in chunk_rows]

        async with self.db.transaction() as conn:
            await conn.execute(
                "DELETE FROM wiki_chunks_fts WHERE document_id = ?",
                (document_id,),
            )
            await conn.execute(
                "DELETE FROM wiki_documents WHERE id = ?",
                (document_id,),
            )

        await self.vector_store.delete_vectors(chunk_ids)
        return {"deleted": True, "id": document_id}

    async def _rewrite_queries(
        self,
        clean_query: str,
        *,
        rewrite_profile: dict[str, Any],
        session_id: str | None,
        parent_span: SpanHandle,
    ) -> list[str]:
        history: list[dict[str, str]] = []
        if session_id is not None:
            hist_rows = await self.db.fetchall(
                """
                SELECT role, content
                FROM messages
                WHERE session_id = ? AND in_window = 1 AND is_compacted = 0
                ORDER BY created_at DESC, rowid DESC
                LIMIT 6
                """,
                (session_id,),
            )
            history = [
                {"role": str(r["role"]), "content": str(r["content"])}
                for r in reversed(hist_rows)
            ]

        provider_type = str(rewrite_profile.get("provider_type", "mock"))
        model = str(rewrite_profile.get("model") or "mock-chat-v1")

        async with parent_span.child(
            "wiki.query_rewrite",
            "query_rewrite",
            provider=provider_type,
            model=model,
            session_id=session_id,
            inputs={"query": clean_query, "has_history": bool(history)},
        ) as rewrite_span:
            queries: list[str] = []
            method = "local_fallback"
            fallback_used = False

            if provider_type != "mock" and self.llm_client is not None:
                history_lines = "\n".join(
                    f"{m['role']}: {m['content']}" for m in history
                )
                sys_prompt = (
                    "You are a search query rewriter for a knowledge base. "
                    "Resolve any pronouns or coreferences using the conversation history, "
                    "and produce 1 to 3 concise, high-recall standalone search queries. "
                    'Respond strictly with JSON: {"rewritten_queries": ["query 1", "query 2"]}.'
                )
                user_parts: list[str] = []
                if history_lines:
                    user_parts.append(f"Conversation history:\n{history_lines}")
                user_parts.append(f"Current query: {clean_query}")
                try:
                    resp = await self.llm_client.complete(
                        [
                            LLMMessage(role="system", content=sys_prompt),
                            LLMMessage(role="user", content="\n\n".join(user_parts)),
                        ],
                        profile=rewrite_profile,
                        temperature=0.0,
                        max_tokens=256,
                        response_format={"type": "json_object"},
                        parent_span=rewrite_span,
                    )
                    parsed = _extract_json_object(resp.content)
                    raw_list = (
                        parsed.get("rewritten_queries")
                        if isinstance(parsed, dict)
                        else None
                    )
                    if isinstance(raw_list, list):
                        queries = _dedupe_queries([str(x) for x in raw_list], limit=3)
                        if queries:
                            method = "llm"
                except (ProviderError, Exception):
                    queries = []

                if not queries:
                    fallback_used = True
                    queries = _local_rewrite_queries(clean_query, history)
            else:
                queries = _local_rewrite_queries(clean_query, history)

            rewrite_span.set_outputs(
                {
                    "rewritten_queries": queries,
                    "method": method,
                    "fallback": fallback_used,
                }
            )
            return queries

    async def search(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        top_k: int = 5,
        tags: list[str] | None = None,
        source_types: list[str] | None = None,
        document_ids: list[str] | None = None,
        fts_weight: float | None = None,
        vector_weight: float | None = None,
        alpha: float | None = None,
        use_query_rewrite: bool = False,
        rewrite_profile_id: str | None = None,
        session_id: str | None = None,
        use_rerank: bool = False,
        rerank_top_n: int | None = None,
        rerank_profile_id: str | None = None,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise ValidationError("Search query must not be empty.")
        if mode not in _ALLOWED_SEARCH_MODES:
            raise ValidationError(
                f"Unsupported search mode '{mode}'.",
                details={"allowed": sorted(_ALLOWED_SEARCH_MODES)},
            )
        if isinstance(top_k, bool) or top_k < 1 or top_k > 50:
            raise ValidationError("top_k must be between 1 and 50.")

        if rerank_top_n is not None and (
            isinstance(rerank_top_n, bool) or rerank_top_n < 1 or rerank_top_n > 100
        ):
            raise ValidationError("rerank_top_n must be between 1 and 100.")

        w_fts, w_vec = resolve_hybrid_weights(fts_weight, vector_weight, alpha)

        norm_tags_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
        norm_tags: list[str] | None = (
            list(dict.fromkeys(norm_tags_list)) if norm_tags_list else None
        )

        norm_sources_list = [str(s).strip() for s in (source_types or []) if str(s).strip()]
        for st in norm_sources_list:
            if st not in _ALLOWED_WIKI_SOURCE_TYPES:
                raise ValidationError(
                    f"Unsupported source_type '{st}'.",
                    details={"allowed": sorted(_ALLOWED_WIKI_SOURCE_TYPES)},
                )
        norm_source_types: list[str] | None = (
            list(dict.fromkeys(norm_sources_list)) if norm_sources_list else None
        )

        norm_doc_list = [str(d).strip() for d in (document_ids or []) if str(d).strip()]
        norm_doc_ids: list[str] | None = (
            list(dict.fromkeys(norm_doc_list)) if norm_doc_list else None
        )

        clean_sid = (session_id or "").strip() or None
        if clean_sid is not None:
            sess = await self.db.fetchone("SELECT id FROM sessions WHERE id = ?", (clean_sid,))
            if sess is None:
                raise NotFoundError(f"Session '{clean_sid}' not found.")

        registry = self.embedding_client.registry
        clean_rewrite_pid = (rewrite_profile_id or "").strip() or None
        rewrite_profile: dict[str, Any] | None = None
        if clean_rewrite_pid is not None or use_query_rewrite:
            rewrite_profile = await registry.resolve_profile("llm", clean_rewrite_pid)

        clean_rerank_pid = (rerank_profile_id or "").strip() or None
        rerank_profile: dict[str, Any] | None = None
        if clean_rerank_pid is not None or use_rerank:
            rerank_profile = await registry.resolve_profile("rerank", clean_rerank_pid)

        if use_rerank and self.rerank_client is None:
            raise BadRequestError("Reranker client is not configured.")

        span_inputs: dict[str, Any] = {
            "query": clean_query,
            "mode": mode,
            "top_k": top_k,
        }
        if norm_tags or norm_source_types or norm_doc_ids:
            span_inputs["filters"] = {
                "tags": norm_tags,
                "source_types": norm_source_types,
                "document_ids": norm_doc_ids,
            }
        if use_query_rewrite:
            span_inputs["use_query_rewrite"] = True
        if use_rerank:
            span_inputs["use_rerank"] = True

        span_cm = (
            parent_span.child(
                "wiki.search",
                "wiki",
                session_id=clean_sid,
                inputs=span_inputs,
            )
            if parent_span is not None
            else self.tracer.start_span(
                "wiki.search",
                "wiki",
                session_id=clean_sid,
                inputs=span_inputs,
            )
        )

        final_n = rerank_top_n if (use_rerank and rerank_top_n is not None) else top_k
        candidate_k = (
            min(100, max(top_k * 4, final_n * 3, 20))
            if use_rerank
            else min(100, max(top_k * 4, 20))
        )

        async with span_cm as span:
            # 1. SQL metadata / tag pre-filtering
            allowed_doc_ids: list[str] | None = None
            if norm_tags or norm_source_types or norm_doc_ids:
                where_clauses: list[str] = []
                params: list[Any] = []
                if norm_tags:
                    where_clauses.append(
                        "EXISTS (SELECT 1 FROM json_each(d.tags_json) "
                        "WHERE LOWER(TRIM(json_each.value)) IN (SELECT value FROM json_each(?)))"
                    )
                    params.append(json.dumps([t.lower() for t in norm_tags]))
                if norm_source_types:
                    where_clauses.append("d.source_type IN (SELECT value FROM json_each(?))")
                    params.append(json.dumps(norm_source_types))
                if norm_doc_ids:
                    where_clauses.append("d.id IN (SELECT value FROM json_each(?))")
                    params.append(json.dumps(norm_doc_ids))

                doc_rows = await self.db.fetchall(
                    f"SELECT d.id FROM wiki_documents d WHERE {' AND '.join(where_clauses)}",
                    tuple(params),
                )
                allowed_doc_ids = [str(r["id"]) for r in doc_rows]

            # 2. Optional Query Rewrite / Multi-Query
            if use_query_rewrite:
                assert rewrite_profile is not None
                queries = await self._rewrite_queries(
                    clean_query,
                    rewrite_profile=rewrite_profile,
                    session_id=clean_sid,
                    parent_span=span,
                )
            else:
                queries = [clean_query]

            rewritten_queries = queries if use_query_rewrite else []
            rerank_meta_id = (
                rerank_profile["id"] if (use_rerank and rerank_profile is not None) else None
            )
            rerank_meta_provider = (
                str(rerank_profile["provider_type"])
                if (use_rerank and rerank_profile is not None)
                else None
            )
            rerank_meta_model = (
                str(rerank_profile.get("model") or "")
                if (use_rerank and rerank_profile is not None)
                else None
            )

            base_response: dict[str, Any] = {
                "hits": [],
                "rewritten_queries": rewritten_queries,
                "rerank_profile_id": rerank_meta_id,
                "rerank_provider": rerank_meta_provider,
                "rerank_model": rerank_meta_model,
                "weights": {
                    "fts_weight": round(w_fts, 6),
                    "vector_weight": round(w_vec, 6),
                },
                "applied_filters": {
                    "tags": norm_tags,
                    "source_types": norm_source_types,
                    "document_ids": norm_doc_ids,
                },
            }

            if allowed_doc_ids is not None and len(allowed_doc_ids) == 0:
                span.set_outputs({"hit_count": 0, "rewritten_queries": rewritten_queries})
                return base_response

            # 3. Retrieval across queries
            run_fts = mode == "fts" or (mode == "hybrid" and w_fts > 0.0)
            run_vec = mode == "vector" or (mode == "hybrid" and w_vec > 0.0)

            query_vectors: list[list[float]] = []
            if run_vec:
                emb_res = await self.embedding_client.embed(queries, parent_span=span)
                query_vectors = list(emb_res.vectors)

            fts_max: dict[str, float] = {}
            vec_max: dict[str, float] = {}
            rrf_sum: dict[str, float] = {}
            candidate_order: list[str] = []
            candidate_seen: set[str] = set()

            allowed_docs_json = (
                json.dumps(allowed_doc_ids) if allowed_doc_ids is not None else None
            )

            for q_idx, q_text in enumerate(queries):
                fts_scores_q: dict[str, float] = {}
                fts_ranks_q: dict[str, int] = {}
                vec_scores_q: dict[str, float] = {}
                vec_ranks_q: dict[str, int] = {}

                if run_fts:
                    and_expr = build_fts_match_query(q_text, operator="AND")
                    fts_rows: list[Any] = []
                    used_or_fallback = False
                    if and_expr:
                        if allowed_docs_json is not None:
                            fts_sql = """
                                SELECT chunk_id, bm25(wiki_chunks_fts) AS raw_bm25
                                FROM wiki_chunks_fts
                                WHERE wiki_chunks_fts MATCH ?
                                  AND document_id IN (SELECT value FROM json_each(?))
                                ORDER BY raw_bm25 ASC
                                LIMIT ?
                            """
                            fts_rows = await self.db.fetchall(
                                fts_sql,
                                (and_expr, allowed_docs_json, candidate_k),
                            )
                        else:
                            fts_sql = """
                                SELECT chunk_id, bm25(wiki_chunks_fts) AS raw_bm25
                                FROM wiki_chunks_fts
                                WHERE wiki_chunks_fts MATCH ?
                                ORDER BY raw_bm25 ASC
                                LIMIT ?
                            """
                            fts_rows = await self.db.fetchall(
                                fts_sql,
                                (and_expr, candidate_k),
                            )

                        if not fts_rows and " AND " in and_expr:
                            or_expr = build_fts_match_query(q_text, operator="OR")
                            if or_expr:
                                if allowed_docs_json is not None:
                                    fts_rows = await self.db.fetchall(
                                        """
                                        SELECT chunk_id, bm25(wiki_chunks_fts) AS raw_bm25
                                        FROM wiki_chunks_fts
                                        WHERE wiki_chunks_fts MATCH ?
                                          AND document_id IN (SELECT value FROM json_each(?))
                                        ORDER BY raw_bm25 ASC
                                        LIMIT ?
                                        """,
                                        (or_expr, allowed_docs_json, candidate_k),
                                    )
                                else:
                                    fts_rows = await self.db.fetchall(
                                        """
                                        SELECT chunk_id, bm25(wiki_chunks_fts) AS raw_bm25
                                        FROM wiki_chunks_fts
                                        WHERE wiki_chunks_fts MATCH ?
                                        ORDER BY raw_bm25 ASC
                                        LIMIT ?
                                        """,
                                        (or_expr, candidate_k),
                                    )
                                used_or_fallback = True

                    for rank_idx, row in enumerate(fts_rows, start=1):
                        cid = str(row["chunk_id"])
                        score = normalize_bm25_score(float(row["raw_bm25"]))
                        if used_or_fallback:
                            score *= 0.85
                        rounded_score = round(score, 6)
                        fts_scores_q[cid] = rounded_score
                        fts_ranks_q[cid] = rank_idx
                        if cid not in fts_max or rounded_score > fts_max[cid]:
                            fts_max[cid] = rounded_score

                if run_vec and q_idx < len(query_vectors):
                    vec_hits = await self.vector_store.search(
                        query_vectors[q_idx],
                        top_k=candidate_k,
                        allowed_document_ids=allowed_doc_ids,
                    )
                    for rank_idx, vh in enumerate(vec_hits, start=1):
                        rounded_v = round(float(vh.score), 6)
                        vec_scores_q[vh.chunk_id] = rounded_v
                        vec_ranks_q[vh.chunk_id] = rank_idx
                        if vh.chunk_id not in vec_max or rounded_v > vec_max[vh.chunk_id]:
                            vec_max[vh.chunk_id] = rounded_v

                if mode == "fts":
                    q_cids = list(fts_ranks_q.keys())
                elif mode == "vector":
                    q_cids = list(vec_ranks_q.keys())
                else:
                    q_cids = list(dict.fromkeys([*fts_ranks_q.keys(), *vec_ranks_q.keys()]))

                for cid in q_cids:
                    if cid not in candidate_seen:
                        candidate_seen.add(cid)
                        candidate_order.append(cid)
                    rrf_q = 0.0
                    if mode == "hybrid":
                        if run_fts and cid in fts_ranks_q:
                            rrf_q += (2.0 * w_fts) / (_RRF_K + fts_ranks_q[cid])
                        if run_vec and cid in vec_ranks_q:
                            rrf_q += (2.0 * w_vec) / (_RRF_K + vec_ranks_q[cid])
                    elif mode == "fts" and cid in fts_ranks_q:
                        rrf_q += 1.0 / (_RRF_K + fts_ranks_q[cid])
                    elif mode == "vector" and cid in vec_ranks_q:
                        rrf_q += 1.0 / (_RRF_K + vec_ranks_q[cid])
                    rrf_sum[cid] = rrf_sum.get(cid, 0.0) + rrf_q

            n_queries = len(queries)
            scored_candidates: list[tuple[str, float, float, float]] = []
            for cid in candidate_order:
                f_score = fts_max.get(cid, 0.0)
                v_score = vec_max.get(cid, 0.0)
                rrf = rrf_sum.get(cid, 0.0) / n_queries
                scored_candidates.append((cid, f_score, v_score, rrf))

            scored_candidates.sort(key=lambda item: (-item[3], -item[2], -item[1]))

            # 4. Optional Reranking & Hydration
            hits: list[dict[str, Any]] = []
            pool = scored_candidates[:candidate_k] if use_rerank else scored_candidates[:top_k]

            if pool:
                pool_ids = [item[0] for item in pool]
                rows = await self.db.fetchall(
                    """
                    SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content,
                           c.metadata_json, d.title, d.source_type, d.source_ref, d.tags_json
                    FROM wiki_chunks c
                    JOIN wiki_documents d ON d.id = c.document_id
                    WHERE c.id IN (SELECT value FROM json_each(?))
                    """,
                    (json.dumps(pool_ids),),
                )
                row_map = {str(r["chunk_id"]): r for r in rows}

                hydrated_pool: list[tuple[str, float, float, float, Any]] = []
                for cid, f_score, v_score, rrf in pool:
                    r = row_map.get(cid)
                    if r is not None:
                        hydrated_pool.append((cid, f_score, v_score, rrf, r))

                if use_rerank and hydrated_pool and self.rerank_client is not None:
                    rerank_res = await self.rerank_client.rerank(
                        query=queries[0],
                        documents=[str(item[4]["content"]) for item in hydrated_pool],
                        top_n=final_n,
                        profile=rerank_profile,
                        parent_span=span,
                    )
                    reranked_items: list[tuple[str, float, float, float, Any, float]] = []
                    for r_hit in rerank_res.results:
                        cid, f_score, v_score, rrf, r = hydrated_pool[r_hit.index]
                        reranked_items.append(
                            (cid, f_score, v_score, rrf, r, round(float(r_hit.score), 6))
                        )
                    reranked_items.sort(
                        key=lambda it: (-it[5], -it[3], -it[2], -it[1])
                    )
                    for cid, f_score, v_score, rrf, r, r_score in reranked_items[:final_n]:
                        chunk_meta = json.loads(r["metadata_json"] or "{}")
                        hits.append(
                            {
                                "chunk_id": cid,
                                "document_id": str(r["document_id"]),
                                "title": str(r["title"]),
                                "content": str(r["content"]),
                                "fts_score": round(f_score, 6),
                                "vector_score": round(v_score, 6),
                                "rrf_score": round(rrf, 6),
                                "rerank_score": r_score,
                                "metadata": {
                                    "source_type": str(r["source_type"]),
                                    "source_ref": r["source_ref"],
                                    "tags": json.loads(r["tags_json"] or "[]"),
                                    "chunk_index": int(r["chunk_index"]),
                                    "heading": chunk_meta.get("heading"),
                                    "page": chunk_meta.get("page"),
                                },
                            }
                        )
                else:
                    for cid, f_score, v_score, rrf, r in hydrated_pool[:top_k]:
                        chunk_meta = json.loads(r["metadata_json"] or "{}")
                        hits.append(
                            {
                                "chunk_id": cid,
                                "document_id": str(r["document_id"]),
                                "title": str(r["title"]),
                                "content": str(r["content"]),
                                "fts_score": round(f_score, 6),
                                "vector_score": round(v_score, 6),
                                "rrf_score": round(rrf, 6),
                                "rerank_score": None,
                                "metadata": {
                                    "source_type": str(r["source_type"]),
                                    "source_ref": r["source_ref"],
                                    "tags": json.loads(r["tags_json"] or "[]"),
                                    "chunk_index": int(r["chunk_index"]),
                                    "heading": chunk_meta.get("heading"),
                                    "page": chunk_meta.get("page"),
                                },
                            }
                        )

            span.set_outputs(
                {
                    "hit_count": len(hits),
                    "rewritten_queries": rewritten_queries,
                    "rerank_provider": rerank_meta_provider,
                }
            )
            base_response["hits"] = hits
            return base_response

    async def reindex(self, parent_span: SpanHandle | None = None) -> dict[str, Any]:
        span_cm = (
            parent_span.child("wiki.reindex", "wiki")
            if parent_span is not None
            else self.tracer.start_span("wiki.reindex", "wiki")
        )
        async with span_cm as span:
            rows = await self.db.fetchall(
                """
                SELECT id, document_id, content
                FROM wiki_chunks
                ORDER BY document_id ASC, chunk_index ASC
                """
            )
            if not rows:
                active_emb = await self.embedding_client.registry.get_active_profile("embedding")
                dim = int(active_emb.get("dimensions") or 384)
                model = str(active_emb.get("model") or "local-hash-384")
                await self.vector_store.rebuild_vec_index(dim)
                span.set_outputs({"reindexed_documents": 0, "reindexed_chunks": 0})
                return {
                    "reindexed_documents": 0,
                    "reindexed_chunks": 0,
                    "embedding_model": model,
                }

            chunk_ids = [str(r["id"]) for r in rows]
            doc_ids = {str(r["document_id"]) for r in rows}
            texts = [str(r["content"]) for r in rows]

            all_vectors: list[list[float]] = []
            new_dim = 0
            new_model = ""
            batch_size = 64
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                emb_res = await self.embedding_client.embed(batch, parent_span=span)
                all_vectors.extend(emb_res.vectors)
                new_dim = emb_res.dimensions
                new_model = emb_res.model

            now = _now_iso()
            async with self.db.transaction() as conn:
                for cid, vec in zip(chunk_ids, all_vectors, strict=True):
                    await conn.execute(
                        """
                        UPDATE wiki_chunks
                        SET embedding_blob = ?, embedding_dim = ?, embedding_model = ?
                        WHERE id = ?
                        """,
                        (serialize_float32(vec), new_dim, new_model, cid),
                    )
                for did in doc_ids:
                    await conn.execute(
                        """
                        UPDATE wiki_documents
                        SET embedding_model = ?, embedding_dim = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (new_model, new_dim, now, did),
                    )

            await self.vector_store.rebuild_vec_index(new_dim)
            span.set_outputs(
                {
                    "reindexed_documents": len(doc_ids),
                    "reindexed_chunks": len(chunk_ids),
                    "embedding_model": new_model,
                    "embedding_dim": new_dim,
                }
            )
            return {
                "reindexed_documents": len(doc_ids),
                "reindexed_chunks": len(chunk_ids),
                "embedding_model": new_model,
            }

    @staticmethod
    def _doc_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "source_type": str(row["source_type"]),
            "source_ref": row["source_ref"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "content_hash": str(row["content_hash"]),
            "chunk_count": int(row["chunk_count"]),
            "embedding_model": str(row["embedding_model"]),
            "embedding_dim": int(row["embedding_dim"]),
            "char_count": int(row["char_count"] or 0),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }
