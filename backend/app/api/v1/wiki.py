"""Wiki knowledge base endpoints: ingest, chunk inspection, hybrid search, reindex."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field

router = APIRouter(prefix="/wiki", tags=["wiki"])


class WikiIngestTextRequest(BaseModel):
    title: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    source_type: Literal["manual", "markdown", "text", "ocr", "file"] = "manual"
    tags: list[str] = Field(default_factory=list)
    chunk_size: int = Field(default=500, ge=50, le=8000)
    chunk_overlap: int = Field(default=80, ge=0)


class WikiSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    mode: Literal["hybrid", "fts", "vector"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=50)

    tags: list[str] | None = None
    source_types: list[Literal["manual", "markdown", "text", "ocr", "file"]] | None = None
    document_ids: list[str] | None = None

    fts_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    vector_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    alpha: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)

    use_query_rewrite: bool = False
    rewrite_profile_id: str | None = None
    session_id: str | None = None

    use_rerank: bool = False
    rerank_top_n: int | None = Field(default=None, ge=1, le=100)
    rerank_profile_id: str | None = None


def _parse_tags_form(raw_tags: str | None) -> list[str]:
    if not raw_tags or not raw_tags.strip():
        return []
    stripped = raw_tags.strip()
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return [str(t).strip() for t in parsed if str(t).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in stripped.split(",") if part.strip()]


@router.get("/documents")
async def list_wiki_documents(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List ingested Wiki documents."""
    docs = await request.app.state.wiki_service.list_documents(limit=limit, offset=offset)
    return {"documents": docs}


@router.post("/ingest/text")
async def ingest_wiki_text(
    request: Request,
    payload: WikiIngestTextRequest,
) -> dict[str, Any]:
    """Ingest raw text or Markdown into Wiki chunks, FTS5, and VectorStore."""
    return await request.app.state.wiki_service.ingest_text(
        title=payload.title,
        content=payload.content,
        source_type=payload.source_type,
        tags=payload.tags,
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
    )


@router.post("/documents")
async def ingest_wiki_document_alias(
    request: Request,
    payload: WikiIngestTextRequest,
) -> dict[str, Any]:
    """Alias for POST /api/wiki/ingest/text."""
    return await ingest_wiki_text(request, payload)


@router.post("/ingest/file")
async def ingest_wiki_file(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    chunk_size: int = Form(default=500, ge=50, le=8000),
    chunk_overlap: int = Form(default=80, ge=0),
) -> dict[str, Any]:
    """Ingest an uploaded .md, .txt, or .pdf file into Wiki."""
    content_bytes = await file.read()
    return await request.app.state.wiki_service.ingest_file(
        filename=file.filename or "upload",
        content_bytes=content_bytes,
        title=title,
        tags=_parse_tags_form(tags),
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )


@router.delete("/documents/{document_id}")
async def delete_wiki_document(request: Request, document_id: str) -> dict[str, Any]:
    """Delete a Wiki document along with its FTS5 and vector entries."""
    return await request.app.state.wiki_service.delete_document(document_id)


@router.get("/documents/{document_id}/chunks")
async def get_wiki_document_chunks(request: Request, document_id: str) -> dict[str, Any]:
    """List chunks belonging to a Wiki document."""
    chunks = await request.app.state.wiki_service.get_document_chunks(document_id)
    return {"chunks": chunks}


@router.post("/search")
async def search_wiki(
    request: Request,
    payload: WikiSearchRequest,
) -> dict[str, Any]:
    """Search Wiki chunks using hybrid RRF, FTS5-only, or vector-only mode."""
    return await request.app.state.wiki_service.search(
        payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        tags=payload.tags,
        source_types=payload.source_types,
        document_ids=payload.document_ids,
        fts_weight=payload.fts_weight,
        vector_weight=payload.vector_weight,
        alpha=payload.alpha,
        use_query_rewrite=payload.use_query_rewrite,
        rewrite_profile_id=payload.rewrite_profile_id,
        session_id=payload.session_id,
        use_rerank=payload.use_rerank,
        rerank_top_n=payload.rerank_top_n,
        rerank_profile_id=payload.rerank_profile_id,
    )


@router.post("/reindex")
async def reindex_wiki(request: Request) -> dict[str, Any]:
    """Re-embed all Wiki chunks with the active embedding profile and rebuild vector index."""
    return await request.app.state.wiki_service.reindex()
