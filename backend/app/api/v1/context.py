"""Session & context management endpoints (CRUD, attachments, messages, compaction)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Body, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/sessions", tags=["context"])


class SessionCreateRequest(BaseModel):
    title: str = "New Session"
    system_prompt: str = ""
    max_tokens: int = Field(default=16000, ge=64)
    default_mode: Literal["auto", "chat", "wiki_qa", "workflow"] = "auto"
    default_workflow_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContextUpdateRequest(BaseModel):
    title: str | None = None
    system_prompt: str | None = None
    max_tokens: int | None = Field(default=None, ge=64)
    summary: str | None = None


class AttachmentCreateRequest(BaseModel):
    source_type: Literal["wiki", "ocr", "custom", "file"] = "custom"
    source_id: str | None = None
    title: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    is_pinned: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class AttachmentPinRequest(BaseModel):
    is_pinned: bool


class MessageCreateRequest(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(..., min_length=1)


class CompactContextRequest(BaseModel):
    keep_recent_turns: int = Field(default=4, ge=1, le=100)


@router.get("")
async def list_sessions(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List sessions ordered by most recently updated."""
    sessions = await request.app.state.context_manager.list_sessions(limit=limit, offset=offset)
    return {"sessions": sessions}


@router.post("")
async def create_session(
    request: Request,
    payload: SessionCreateRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Create a new conversation/context session."""
    body = payload or SessionCreateRequest()
    return await request.app.state.context_manager.create_session(
        title=body.title,
        system_prompt=body.system_prompt,
        max_tokens=body.max_tokens,
        default_mode=body.default_mode,
        default_workflow_id=body.default_workflow_id,
        metadata=body.metadata,
    )


@router.get("/{session_id}")
async def get_session(request: Request, session_id: str) -> dict[str, Any]:
    """Retrieve session metadata."""
    return await request.app.state.context_manager.get_session(session_id)


@router.delete("/{session_id}")
async def delete_session(request: Request, session_id: str) -> dict[str, Any]:
    """Delete a session and cascade its messages and attachments."""
    return await request.app.state.context_manager.delete_session(session_id)


@router.get("/{session_id}/context")
async def get_session_context(request: Request, session_id: str) -> dict[str, Any]:
    """Inspect session context, attachments, messages, and token budget breakdown."""
    return await request.app.state.context_manager.get_context(session_id)


@router.put("/{session_id}/context")
async def update_session_context(
    request: Request,
    session_id: str,
    payload: ContextUpdateRequest,
) -> dict[str, Any]:
    """Update session system prompt, max_tokens, summary, or title."""
    return await request.app.state.context_manager.update_context(
        session_id,
        title=payload.title,
        system_prompt=payload.system_prompt,
        max_tokens=payload.max_tokens,
        summary=payload.summary,
    )


@router.post("/{session_id}/attachments")
async def add_session_attachment(
    request: Request,
    session_id: str,
    payload: AttachmentCreateRequest,
) -> dict[str, Any]:
    """Add a pinned or unpinned Wiki/OCR/custom context attachment to a session."""
    return await request.app.state.context_manager.add_attachment(
        session_id,
        source_type=payload.source_type,
        title=payload.title,
        content=payload.content,
        source_id=payload.source_id,
        is_pinned=payload.is_pinned,
        metadata=payload.metadata,
    )


@router.patch("/{session_id}/attachments/{att_id}")
async def toggle_session_attachment_pin(
    request: Request,
    session_id: str,
    att_id: str,
    payload: AttachmentPinRequest,
) -> dict[str, Any]:
    """Toggle pinned status on an existing session attachment."""
    return await request.app.state.context_manager.toggle_attachment_pin(
        session_id,
        att_id,
        is_pinned=payload.is_pinned,
    )


@router.delete("/{session_id}/attachments/{att_id}")
async def delete_session_attachment(
    request: Request,
    session_id: str,
    att_id: str,
) -> dict[str, Any]:
    """Remove a context attachment from a session."""
    return await request.app.state.context_manager.delete_attachment(session_id, att_id)


@router.post("/{session_id}/messages")
async def append_session_message(
    request: Request,
    session_id: str,
    payload: MessageCreateRequest,
) -> dict[str, Any]:
    """Append a conversation turn to a session."""
    return await request.app.state.context_manager.append_message(
        session_id,
        role=payload.role,
        content=payload.content,
    )


@router.delete("/{session_id}/messages/{msg_id}")
async def delete_session_message(
    request: Request,
    session_id: str,
    msg_id: str,
) -> dict[str, Any]:
    """Delete a message turn from a session."""
    return await request.app.state.context_manager.delete_message(session_id, msg_id)


@router.post("/{session_id}/compact")
async def compact_session_context(
    request: Request,
    session_id: str,
    payload: CompactContextRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Compact older unpinned turns into a concise summary while keeping pinned items."""
    body = payload or CompactContextRequest()
    return await request.app.state.context_manager.compact(
        session_id,
        keep_recent_turns=body.keep_recent_turns,
    )
