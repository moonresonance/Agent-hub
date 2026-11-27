"""OCR extraction, job listing, and Wiki/Context bridge endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, Field

router = APIRouter(prefix="/ocr", tags=["ocr"])


class OCRToWikiRequest(BaseModel):
    title: str | None = None
    tags: list[str] = Field(default_factory=list)


class OCRToContextRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    label: str | None = None


@router.post("/extract")
async def extract_ocr(
    request: Request,
    file: UploadFile = File(...),
    engine: str | None = Form(default=None),
    languages: str | None = Form(default=None),
    session_id: str | None = Form(default=None),
) -> dict[str, Any]:
    """Upload an image or PDF and extract text + blocks with the selected/active OCR engine."""
    content_bytes = await file.read()
    return await request.app.state.ocr_service.extract_upload(
        filename=file.filename or "upload",
        content_bytes=content_bytes,
        mime_type=file.content_type,
        engine=engine,
        languages=languages,
        session_id=session_id,
    )


@router.get("/jobs")
async def list_ocr_jobs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List persisted OCR jobs ordered by most recent first."""
    jobs = await request.app.state.ocr_service.list_jobs(limit=limit, offset=offset)
    return {"jobs": jobs}


@router.get("/jobs/{job_id}")
async def get_ocr_job(request: Request, job_id: str) -> dict[str, Any]:
    """Retrieve a single OCR job by ID."""
    return await request.app.state.ocr_service.get_job(job_id)


@router.post("/jobs/{job_id}/to-wiki")
async def send_ocr_to_wiki(
    request: Request,
    job_id: str,
    payload: OCRToWikiRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Ingest extracted OCR text directly into the Wiki knowledge base."""
    body = payload or OCRToWikiRequest()
    return await request.app.state.ocr_service.send_to_wiki(
        job_id,
        title=body.title,
        tags=body.tags,
    )


@router.post("/jobs/{job_id}/to-context")
async def send_ocr_to_context(
    request: Request,
    job_id: str,
    payload: OCRToContextRequest,
) -> dict[str, Any]:
    """Attach extracted OCR text to an active session's pinned context."""
    return await request.app.state.ocr_service.send_to_context(
        job_id,
        session_id=payload.session_id,
        label=payload.label,
    )
