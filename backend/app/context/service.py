"""Context management service: sessions, turns, pinned items, token budget, compaction."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.errors import BadRequestError, NotFoundError, ProviderError, ValidationError
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.llm_client import LLMClient, LLMMessage
from app.storage.db import DatabaseManager
from app.wiki.tokenizer import estimate_tokens

_ALLOWED_MODES = frozenset({"auto", "chat", "wiki_qa", "workflow"})
_ALLOWED_ROLES = frozenset({"system", "user", "assistant", "tool"})
_ALLOWED_ATTACHMENT_TYPES = frozenset({"wiki", "ocr", "custom", "file"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _extractive_summary(
    existing_summary: str,
    older_turns: list[dict[str, Any]],
    *,
    max_summary_tokens: int,
) -> str:
    """Deterministic extractive summary strictly bounded below compacted turns' tokens."""
    lines: list[str] = []
    if existing_summary.strip():
        lines.append(existing_summary.strip())
    for turn in older_turns:
        role = str(turn["role"])
        raw = " ".join(str(turn["content"]).split())
        snippet = raw[:48].rstrip() + ("..." if len(raw) > 48 else "")
        if snippet:
            lines.append(f"[{role}] {snippet}")
    joined = " | ".join(lines).strip()
    if not joined:
        return ""
    if estimate_tokens(joined) <= max_summary_tokens:
        return joined

    # Shrink proportionally so token count stays strictly within target budget
    budget = max(1, int(max_summary_tokens))
    char_cap = max(1, min(len(joined), budget * 4))
    trimmed = joined[:char_cap].rstrip()
    while len(trimmed) > 1 and estimate_tokens(trimmed) > budget:
        next_len = max(1, min(len(trimmed) - 1, int(len(trimmed) * 0.75)))
        trimmed = trimmed[:next_len].rstrip() or trimmed[:1]
    if (
        budget >= 2
        and len(trimmed) < len(joined)
        and estimate_tokens(f"{trimmed}...") <= budget
    ):
        return f"{trimmed}..."
    return trimmed


class ContextManager:
    """Manages conversation sessions, pinned Wiki/OCR attachments, token budgets, and compaction."""

    def __init__(
        self,
        db: DatabaseManager,
        llm_client: LLMClient,
        tracer: ObservabilityService,
    ) -> None:
        self.db = db
        self.llm_client = llm_client
        self.tracer = tracer

    async def list_sessions(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            """
            SELECT * FROM sessions
            ORDER BY updated_at DESC
            LIMIT ? OFFSET ?
            """,
            (int(limit), int(offset)),
        )
        return [self._session_row_to_dict(r) for r in rows]

    async def create_session(
        self,
        *,
        title: str = "New Session",
        system_prompt: str = "",
        max_tokens: int = 16000,
        default_mode: str = "auto",
        default_workflow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if max_tokens < 64:
            raise ValidationError(
                "max_tokens must be at least 64.",
                details={"max_tokens": max_tokens},
            )
        if default_mode not in _ALLOWED_MODES:
            raise ValidationError(
                f"Unsupported default_mode '{default_mode}'.",
                details={"allowed": sorted(_ALLOWED_MODES)},
            )
        session_id = str(uuid.uuid4())
        now = _now_iso()
        clean_title = (title or "New Session").strip() or "New Session"
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        await self.db.execute(
            """
            INSERT INTO sessions (
                id, title, system_prompt, summary, max_tokens, compaction_count,
                last_compacted_at, default_mode, default_workflow_id, metadata_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, '', ?, 0, NULL, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                clean_title,
                system_prompt,
                int(max_tokens),
                default_mode,
                default_workflow_id,
                meta_json,
                now,
                now,
            ),
        )
        return await self.get_session(session_id)

    async def get_session(self, session_id: str) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,))
        if row is None:
            raise NotFoundError(f"Session '{session_id}' not found.")
        return self._session_row_to_dict(row)

    async def delete_session(self, session_id: str) -> dict[str, Any]:
        await self.get_session(session_id)
        await self.db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return {"deleted": True, "id": session_id}

    async def get_context(self, session_id: str) -> dict[str, Any]:
        session = await self.get_session(session_id)
        att_rows = await self.db.fetchall(
            """
            SELECT * FROM context_attachments
            WHERE session_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (session_id,),
        )
        msg_rows = await self.db.fetchall(
            """
            SELECT * FROM messages
            WHERE session_id = ?
            ORDER BY created_at ASC, rowid ASC
            """,
            (session_id,),
        )
        attachments = [self._attachment_row_to_dict(r) for r in att_rows]
        messages = [self._message_row_to_dict(r) for r in msg_rows]

        system_tokens = estimate_tokens(session["system_prompt"])
        summary_tokens = estimate_tokens(session["summary"])
        pinned_tokens = sum(
            att["token_estimate"] for att in attachments if att["is_pinned"]
        )
        history_tokens = sum(
            msg["token_estimate"]
            for msg in messages
            if msg["in_window"] and not msg["is_compacted"]
        )
        total_used = system_tokens + summary_tokens + pinned_tokens + history_tokens

        return {
            "session": session,
            "budget": {
                "max_tokens": session["max_tokens"],
                "system_tokens": system_tokens,
                "summary_tokens": summary_tokens,
                "pinned_tokens": pinned_tokens,
                "history_tokens": history_tokens,
                "total_used": total_used,
            },
            "system_prompt": session["system_prompt"],
            "summary": session["summary"],
            "attachments": attachments,
            "messages": messages,
        }

    async def update_context(
        self,
        session_id: str,
        *,
        system_prompt: str | None = None,
        max_tokens: int | None = None,
        summary: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        session = await self.get_session(session_id)
        if max_tokens is not None and max_tokens < 64:
            raise ValidationError(
                "max_tokens must be at least 64.",
                details={"max_tokens": max_tokens},
            )
        new_title = (
            (title.strip() or session["title"]) if title is not None else session["title"]
        )
        new_system = session["system_prompt"] if system_prompt is None else system_prompt
        new_max = session["max_tokens"] if max_tokens is None else int(max_tokens)
        new_summary = session["summary"] if summary is None else summary
        now = _now_iso()

        await self.db.execute(
            """
            UPDATE sessions
            SET title = ?, system_prompt = ?, max_tokens = ?, summary = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_title, new_system, new_max, new_summary, now, session_id),
        )
        return await self.get_context(session_id)

    async def add_attachment(
        self,
        session_id: str,
        *,
        source_type: str,
        title: str,
        content: str,
        source_id: str | None = None,
        is_pinned: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        await self.get_session(session_id)
        if source_type not in _ALLOWED_ATTACHMENT_TYPES:
            raise ValidationError(
                f"Unsupported attachment source_type '{source_type}'.",
                details={"allowed": sorted(_ALLOWED_ATTACHMENT_TYPES)},
            )
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValidationError("Attachment title must not be empty.")
        if not content or not content.strip():
            raise BadRequestError("Attachment content must not be empty.")

        att_id = str(uuid.uuid4())
        tok = estimate_tokens(content)
        now = _now_iso()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO context_attachments (
                    id, session_id, source_type, source_id, title, content,
                    token_estimate, is_pinned, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    att_id,
                    session_id,
                    source_type,
                    source_id,
                    clean_title,
                    content,
                    tok,
                    1 if is_pinned else 0,
                    meta_json,
                    now,
                ),
            )
            await conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        row = await self.db.fetchone(
            "SELECT * FROM context_attachments WHERE id = ?",
            (att_id,),
        )
        assert row is not None
        return self._attachment_row_to_dict(row)

    async def toggle_attachment_pin(
        self,
        session_id: str,
        att_id: str,
        *,
        is_pinned: bool,
    ) -> dict[str, Any]:
        await self.get_session(session_id)
        existing = await self.db.fetchone(
            "SELECT id FROM context_attachments WHERE id = ? AND session_id = ?",
            (att_id, session_id),
        )
        if existing is None:
            raise NotFoundError(
                f"Attachment '{att_id}' not found in session '{session_id}'."
            )
        now = _now_iso()
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE context_attachments SET is_pinned = ? WHERE id = ?",
                (1 if is_pinned else 0, att_id),
            )
            await conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        row = await self.db.fetchone(
            "SELECT * FROM context_attachments WHERE id = ?",
            (att_id,),
        )
        assert row is not None
        return self._attachment_row_to_dict(row)

    async def delete_attachment(self, session_id: str, att_id: str) -> dict[str, Any]:
        await self.get_session(session_id)
        existing = await self.db.fetchone(
            "SELECT id FROM context_attachments WHERE id = ? AND session_id = ?",
            (att_id, session_id),
        )
        if existing is None:
            raise NotFoundError(
                f"Attachment '{att_id}' not found in session '{session_id}'."
            )
        now = _now_iso()
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM context_attachments WHERE id = ?", (att_id,))
            await conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return {"deleted": True, "id": att_id}

    async def append_message(
        self,
        session_id: str,
        *,
        role: str,
        content: str,
        intent: dict[str, Any] | None = None,
        wiki_hits: list[Any] | None = None,
        tool_calls: list[Any] | None = None,
        workflow_run_id: str | None = None,
        trace_id: str | None = None,
        usage: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        await self.get_session(session_id)
        if role not in _ALLOWED_ROLES:
            raise ValidationError(
                f"Unsupported message role '{role}'.",
                details={"allowed": sorted(_ALLOWED_ROLES)},
            )
        if not content or not content.strip():
            raise ValidationError("Message content must not be empty.")

        msg_id = str(uuid.uuid4())
        tok = estimate_tokens(content)
        now = _now_iso()
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO messages (
                    id, session_id, role, content, token_estimate, is_compacted, in_window,
                    intent_json, wiki_hits_json, tool_calls_json, workflow_run_id,
                    trace_id, usage_json, metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, 1, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    session_id,
                    role,
                    content,
                    tok,
                    json.dumps(intent, ensure_ascii=False) if intent is not None else None,
                    json.dumps(wiki_hits, ensure_ascii=False) if wiki_hits is not None else None,
                    json.dumps(tool_calls, ensure_ascii=False) if tool_calls is not None else None,
                    workflow_run_id,
                    trace_id,
                    json.dumps(usage, ensure_ascii=False) if usage is not None else None,
                    json.dumps(metadata or {}, ensure_ascii=False),
                    now,
                ),
            )
            await conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        row = await self.db.fetchone("SELECT * FROM messages WHERE id = ?", (msg_id,))
        assert row is not None
        return self._message_row_to_dict(row)

    async def delete_message(self, session_id: str, msg_id: str) -> dict[str, Any]:
        await self.get_session(session_id)
        existing = await self.db.fetchone(
            "SELECT id FROM messages WHERE id = ? AND session_id = ?",
            (msg_id, session_id),
        )
        if existing is None:
            raise NotFoundError(f"Message '{msg_id}' not found in session '{session_id}'.")
        now = _now_iso()
        async with self.db.transaction() as conn:
            await conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
            await conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return {"deleted": True, "id": msg_id}

    async def compact(
        self,
        session_id: str,
        *,
        keep_recent_turns: int = 4,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        if keep_recent_turns < 1:
            raise ValidationError("keep_recent_turns must be at least 1.")

        ctx_before = await self.get_context(session_id)
        session = ctx_before["session"]
        budget_before = ctx_before["budget"]
        active_msgs = [
            m
            for m in ctx_before["messages"]
            if m["in_window"] and not m["is_compacted"]
        ]

        if len(active_msgs) <= 1:
            return {
                "compacted_turns": 0,
                "summary": session["summary"],
                "budget": budget_before,
            }

        effective_keep = min(keep_recent_turns, len(active_msgs) - 1)
        fixed_tokens = budget_before["system_tokens"] + budget_before["pinned_tokens"]
        recent_tokens = sum(m["token_estimate"] for m in active_msgs[-effective_keep:])
        while (
            effective_keep > 2
            and fixed_tokens + recent_tokens > session["max_tokens"]
        ):
            effective_keep -= 1
            recent_tokens = sum(m["token_estimate"] for m in active_msgs[-effective_keep:])

        older_turns = active_msgs[:-effective_keep]
        if not older_turns:
            return {
                "compacted_turns": 0,
                "summary": session["summary"],
                "budget": budget_before,
            }

        older_tokens = sum(m["token_estimate"] for m in older_turns)
        prev_summary_tokens = budget_before["summary_tokens"]
        strict_upper_bound = max(1, prev_summary_tokens + older_tokens - 1)
        target_summary_tokens = min(
            strict_upper_bound,
            max(12, (prev_summary_tokens + older_tokens) // 3),
        )

        span_cm = (
            parent_span.child(
                "context.compact",
                "context",
                session_id=session_id,
                inputs={
                    "older_turns": len(older_turns),
                    "keep_recent": effective_keep,
                    "older_tokens": older_tokens,
                },
            )
            if parent_span is not None
            else self.tracer.start_span(
                "context.compact",
                "context",
                session_id=session_id,
                inputs={
                    "older_turns": len(older_turns),
                    "keep_recent": effective_keep,
                    "older_tokens": older_tokens,
                },
            )
        )

        async with span_cm as span:
            new_summary: str | None = None
            active_llm = await self.llm_client.registry.get_active_profile("llm")
            if str(active_llm.get("provider_type", "mock")) != "mock":
                turns_text = "\n".join(
                    f"{m['role']}: {m['content']}" for m in older_turns
                )
                prompt_parts: list[str] = []
                if session["summary"].strip():
                    prompt_parts.append(f"Existing summary:\n{session['summary'].strip()}")
                prompt_parts.append(f"Older conversation turns:\n{turns_text}")
                prompt_parts.append(
                    "Produce a very concise factual summary preserving key identifiers and "
                    "decisions in fewer tokens than the input."
                )
                try:
                    resp = await self.llm_client.complete(
                        [
                            LLMMessage(
                                role="system",
                                content="You summarize conversation history concisely.",
                            ),
                            LLMMessage(role="user", content="\n\n".join(prompt_parts)),
                        ],
                        max_tokens=max(32, min(512, target_summary_tokens)),
                        parent_span=span,
                    )
                    candidate = resp.content.strip()
                    if candidate and estimate_tokens(candidate) < (
                        prev_summary_tokens + older_tokens
                    ):
                        new_summary = candidate
                except ProviderError:
                    new_summary = None

            if not new_summary:
                new_summary = _extractive_summary(
                    session["summary"],
                    older_turns,
                    max_summary_tokens=target_summary_tokens,
                )

            now = _now_iso()
            older_ids = [str(m["id"]) for m in older_turns]
            async with self.db.transaction() as conn:
                await conn.execute(
                    "UPDATE messages SET is_compacted = 1, in_window = 0 "
                    "WHERE id IN (SELECT value FROM json_each(?))",
                    (json.dumps(older_ids),),
                )
                await conn.execute(
                    """
                    UPDATE sessions
                    SET summary = ?, compaction_count = compaction_count + 1,
                        last_compacted_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_summary, now, now, session_id),
                )

            ctx_after = await self.get_context(session_id)
            span.set_outputs(
                {
                    "compacted_turns": len(older_turns),
                    "total_used_before": budget_before["total_used"],
                    "total_used_after": ctx_after["budget"]["total_used"],
                }
            )
            return {
                "compacted_turns": len(older_turns),
                "summary": ctx_after["summary"],
                "budget": ctx_after["budget"],
            }

    @staticmethod
    def _session_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "title": str(row["title"]),
            "system_prompt": str(row["system_prompt"]),
            "summary": str(row["summary"]),
            "max_tokens": int(row["max_tokens"]),
            "compaction_count": int(row["compaction_count"]),
            "last_compacted_at": row["last_compacted_at"],
            "default_mode": str(row["default_mode"]),
            "default_workflow_id": row["default_workflow_id"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _attachment_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "attachment_id": str(row["id"]),
            "session_id": str(row["session_id"]),
            "source_type": str(row["source_type"]),
            "source_id": row["source_id"],
            "title": str(row["title"]),
            "content": str(row["content"]),
            "token_estimate": int(row["token_estimate"]),
            "is_pinned": bool(row["is_pinned"]),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "created_at": str(row["created_at"]),
        }

    @staticmethod
    def _message_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "session_id": str(row["session_id"]),
            "role": str(row["role"]),
            "content": str(row["content"]),
            "token_estimate": int(row["token_estimate"]),
            "is_compacted": bool(row["is_compacted"]),
            "in_window": bool(row["in_window"]),
            "intent": json.loads(row["intent_json"]) if row["intent_json"] else None,
            "wiki_hits": (
                json.loads(row["wiki_hits_json"]) if row["wiki_hits_json"] else None
            ),
            "tool_calls": (
                json.loads(row["tool_calls_json"]) if row["tool_calls_json"] else None
            ),
            "workflow_run_id": row["workflow_run_id"],
            "trace_id": row["trace_id"],
            "usage": json.loads(row["usage_json"]) if row["usage_json"] else None,
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "created_at": str(row["created_at"]),
        }
