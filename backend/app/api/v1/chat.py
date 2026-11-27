"""Chat orchestration (/chat/send, /chat/stream) and 6-module E2E pipeline (/pipeline/e2e)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.logging import redact_obj, redact_text
from app.providers.llm_client import LLMMessage
from app.wiki.service import resolve_hybrid_weights
from app.wiki.tokenizer import estimate_tokens

router = APIRouter(tags=["chat"])

_MATH_EXPR_RE = re.compile(r"(-?\d+(?:\.\d+)?(?:\s*[+\-*/%]\s*-?\d+(?:\.\d+)?)+)")


def _norm_id(val: str | None) -> str | None:
    cleaned = (val or "").strip()
    return cleaned or None


class ChatSendRequest(BaseModel):
    session_id: str | None = None
    message: str
    mode: Literal["auto", "chat", "wiki_qa", "workflow"] = "auto"
    workflow_id: str | None = None
    attachment_ids: list[str] = Field(default_factory=list)

    llm_profile_id: str | None = None
    use_query_rewrite: bool = False
    rewrite_profile_id: str | None = None
    use_rerank: bool = False
    rerank_profile_id: str | None = None
    fts_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    vector_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    wiki_tags: list[str] | None = None


class PipelineE2ERequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str | None = None
    ocr_text: str | None = None
    ocr_job_id: str | None = None
    wiki_title: str | None = None
    message: str | None = None
    query: str | None = None
    session_id: str | None = None
    workflow_id: str | None = None
    ingest_to_wiki: bool = True

    llm_profile_id: str | None = None
    use_query_rewrite: bool = False
    rewrite_profile_id: str | None = None
    use_rerank: bool = False
    rerank_profile_id: str | None = None
    fts_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    vector_weight: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    wiki_tags: list[str] | None = None


async def _validate_profile_and_rag_overrides(
    request: Request,
    payload: ChatSendRequest | PipelineE2ERequest,
) -> tuple[dict[str, Any] | None, str | None, str | None, str | None]:
    registry = request.app.state.registry
    clean_llm_id = _norm_id(payload.llm_profile_id)
    clean_rewrite_id = _norm_id(payload.rewrite_profile_id)
    clean_rerank_id = _norm_id(payload.rerank_profile_id)

    llm_profile = (
        await registry.resolve_profile("llm", clean_llm_id)
        if clean_llm_id is not None
        else None
    )
    if clean_rewrite_id is not None:
        await registry.resolve_profile("llm", clean_rewrite_id)
    if clean_rerank_id is not None:
        await registry.resolve_profile("rerank", clean_rerank_id)
    if payload.fts_weight is not None or payload.vector_weight is not None:
        resolve_hybrid_weights(payload.fts_weight, payload.vector_weight, None)
    return llm_profile, clean_llm_id, clean_rewrite_id, clean_rerank_id


def _build_rag_overrides(
    payload: ChatSendRequest | PipelineE2ERequest,
    *,
    clean_rewrite_id: str | None,
    clean_rerank_id: str | None,
) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if payload.wiki_tags:
        overrides["tags"] = payload.wiki_tags
    if payload.fts_weight is not None:
        overrides["fts_weight"] = payload.fts_weight
    if payload.vector_weight is not None:
        overrides["vector_weight"] = payload.vector_weight
    if payload.use_query_rewrite:
        overrides["use_query_rewrite"] = True
    if clean_rewrite_id is not None:
        overrides["rewrite_profile_id"] = clean_rewrite_id
    if payload.use_rerank:
        overrides["use_rerank"] = True
    if clean_rerank_id is not None:
        overrides["rerank_profile_id"] = clean_rerank_id
    return overrides


def _extract_workflow_rag_and_model_meta(
    wf_run: dict[str, Any],
) -> tuple[list[str], dict[str, Any], str | None]:
    rewritten_queries: list[str] = []
    rerank_meta: dict[str, Any] = {
        "rerank_profile_id": None,
        "rerank_provider": None,
        "rerank_model": None,
    }
    used_model: str | None = None
    for step in wf_run.get("step_logs") or []:
        if step.get("status") != "completed":
            continue
        ntype = step.get("node_type")
        out = step.get("output")
        if ntype == "wiki" and isinstance(out, dict):
            rw = out.get("rewritten_queries")
            if isinstance(rw, list) and rw:
                rewritten_queries = [str(x) for x in rw]
            if out.get("rerank_provider") or out.get("rerank_profile_id"):
                rerank_meta = {
                    "rerank_profile_id": out.get("rerank_profile_id"),
                    "rerank_provider": out.get("rerank_provider"),
                    "rerank_model": out.get("rerank_model"),
                }
        elif ntype == "llm" and isinstance(out, dict) and out.get("model"):
            used_model = str(out["model"])
    return rewritten_queries, rerank_meta, used_model


def _sse_line(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(redact_obj(data), ensure_ascii=False)}\n\n"


async def _populate_root_span_usage(
    request: Request,
    root_span: Any,
    fallback_usage: dict[str, Any],
) -> None:
    """Propagate aggregated child LLM/embedding/ocr/rerank usage onto root_span."""
    db = request.app.state.db
    p_tok = 0
    c_tok = 0
    t_tok = 0
    if db._conn is not None:
        row = await db.fetchone(
            """
            SELECT COALESCE(SUM(prompt_tokens), 0) AS p_tok,
                   COALESCE(SUM(completion_tokens), 0) AS c_tok,
                   COALESCE(SUM(total_tokens), 0) AS t_tok
            FROM trace_runs
            WHERE trace_id = ?
              AND id != ?
              AND run_type IN ('llm', 'embedding', 'ocr', 'rerank')
            """,
            (root_span.trace_id, root_span.run_id),
        )
        if row is not None:
            p_tok = int(row["p_tok"] or 0)
            c_tok = int(row["c_tok"] or 0)
            t_tok = int(row["t_tok"] or 0)
    if t_tok == 0 and p_tok == 0:
        p_tok = int(fallback_usage.get("prompt_tokens") or 0)
        c_tok = int(fallback_usage.get("completion_tokens") or 0)
        t_tok = int(fallback_usage.get("total_tokens") or (p_tok + c_tok))
    root_span.set_usage(
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
        total_tokens=t_tok,
    )


def _extract_answer_text(final_output: Any) -> str:
    if final_output is None:
        return ""
    if isinstance(final_output, str):
        return final_output
    if isinstance(final_output, dict):
        for key in ("content", "answer", "text"):
            val = final_output.get(key)
            if isinstance(val, str) and val.strip():
                return val
        return json.dumps(final_output, ensure_ascii=False)
    return str(final_output)


def _extract_workflow_artifacts(
    wf_run: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    wiki_hits: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []
    mcp_calls: list[dict[str, Any]] = []
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0

    for step in wf_run.get("step_logs") or []:
        if step.get("status") != "completed":
            continue
        ntype = step.get("node_type")
        out = step.get("output")
        inp = step.get("input") or {}
        if ntype == "wiki" and isinstance(out, dict):
            hits = out.get("hits")
            if isinstance(hits, list):
                wiki_hits.extend(hits)
        elif ntype == "tool" and isinstance(out, dict):
            tool_calls.append(
                {
                    "tool": out.get("tool") or inp.get("tool_name") or step.get("node_name"),
                    "arguments": inp.get("arguments") or {},
                    "result": out.get("result"),
                    "latency_ms": out.get("latency_ms", step.get("latency_ms")),
                    "status": out.get("status", "ok"),
                }
            )
            if (
                not wiki_hits
                and isinstance(out.get("result"), dict)
                and isinstance(out["result"].get("hits"), list)
            ):
                wiki_hits.extend(out["result"]["hits"])
        elif ntype == "mcp" and isinstance(out, dict) and not out.get("skipped"):
            mcp_calls.append(
                {
                    "server_id": inp.get("server_id"),
                    "tool": inp.get("tool_name") or step.get("node_name"),
                    "arguments": inp.get("arguments") or {},
                    "result": out.get("result"),
                    "latency_ms": out.get("latency_ms", step.get("latency_ms")),
                    "is_error": bool(out.get("is_error", False)),
                }
            )
        elif ntype == "llm" and isinstance(out, dict) and isinstance(out.get("usage"), dict):
            u = out["usage"]
            prompt_tokens += int(u.get("prompt_tokens") or 0)
            completion_tokens += int(u.get("completion_tokens") or 0)
            total_tokens += int(u.get("total_tokens") or 0)

    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "latency_ms": float(wf_run.get("latency_ms") or 0.0),
    }
    return wiki_hits, tool_calls, mcp_calls, usage


async def _resolve_attachments(
    request: Request,
    attachment_ids: list[str],
) -> list[dict[str, Any]]:
    """Resolve explicit attachment IDs from either context_attachments or ocr_jobs."""
    if not attachment_ids:
        return []
    db = request.app.state.db
    resolved: list[dict[str, Any]] = []
    for aid in attachment_ids:
        clean_id = (aid or "").strip()
        if not clean_id:
            continue
        att_row = await db.fetchone(
            "SELECT id, title, content, source_type FROM context_attachments WHERE id = ?",
            (clean_id,),
        )
        if att_row is not None:
            resolved.append(
                {
                    "id": str(att_row["id"]),
                    "title": str(att_row["title"]),
                    "content": str(att_row["content"]),
                    "source_type": str(att_row["source_type"]),
                }
            )
            continue
        ocr_row = await db.fetchone(
            "SELECT id, filename, extracted_text, status FROM ocr_jobs WHERE id = ?",
            (clean_id,),
        )
        if ocr_row is not None:
            resolved.append(
                {
                    "id": str(ocr_row["id"]),
                    "title": str(ocr_row["filename"]),
                    "content": str(ocr_row["extracted_text"]),
                    "source_type": "ocr",
                }
            )
            continue
        raise NotFoundError(f"Attachment or OCR job '{clean_id}' not found.")
    return resolved


def _build_llm_messages(
    ctx_data: dict[str, Any],
    *,
    user_message: str,
    extra_attachments: list[dict[str, Any]],
    wiki_hits: list[dict[str, Any]],
    tool_calls: list[dict[str, Any]],
) -> list[LLMMessage]:
    messages: list[LLMMessage] = []
    session = ctx_data["session"]
    max_tokens = int(session.get("max_tokens") or 16000)

    sys_parts: list[str] = []
    if session.get("system_prompt"):
        sys_parts.append(str(session["system_prompt"]).strip())
    if ctx_data.get("summary"):
        sys_parts.append(f"Conversation summary:\n{ctx_data['summary']}")

    seen_att_ids: set[str] = set()
    for att in ctx_data.get("attachments") or []:
        if att.get("is_pinned"):
            seen_att_ids.add(str(att["id"]))
            sys_parts.append(f"[Pinned {att['source_type']}: {att['title']}]\n{att['content']}")
    for att in extra_attachments:
        if att["id"] not in seen_att_ids:
            sys_parts.append(f"[Attached {att['source_type']}: {att['title']}]\n{att['content']}")

    if wiki_hits:
        wiki_lines = [
            f"- [{h.get('title', 'Wiki')} | score={h.get('rrf_score', 0)}] {h.get('content', '')}"
            for h in wiki_hits
        ]
        sys_parts.append("Retrieved Wiki Knowledge:\n" + "\n".join(wiki_lines))

    if tool_calls:
        tool_lines = [
            f"- {tc['tool']}: {json.dumps(tc['result'], ensure_ascii=False)}"
            for tc in tool_calls
        ]
        sys_parts.append("Tool Execution Results:\n" + "\n".join(tool_lines))

    if sys_parts:
        messages.append(LLMMessage(role="system", content="\n\n".join(sys_parts)))

    used_tokens = sum(estimate_tokens(str(m.content)) for m in messages) + estimate_tokens(
        user_message
    )
    history_budget = max(256, max_tokens - used_tokens)

    selected_history: list[LLMMessage] = []
    for msg in reversed(ctx_data.get("messages") or []):
        if not msg.get("in_window") or msg.get("is_compacted"):
            continue
        role = str(msg["role"])
        if role not in ("user", "assistant", "system"):
            continue
        tok = int(msg.get("token_estimate") or estimate_tokens(str(msg["content"])))
        if selected_history and tok > history_budget:
            break
        history_budget -= tok
        selected_history.append(LLMMessage(role=role, content=str(msg["content"])))

    selected_history.reverse()
    messages.extend(selected_history)
    messages.append(LLMMessage(role="user", content=user_message))
    return messages


async def _maybe_run_auto_tools(
    request: Request,
    *,
    message: str,
    intent_decision: dict[str, Any],
    session_id: str,
    parent_span: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute matching native tools when intent routes to tool_mcp_exec."""
    tool_registry = request.app.state.tool_registry
    tool_calls: list[dict[str, Any]] = []
    mcp_calls: list[dict[str, Any]] = []

    target_tools = list(intent_decision.get("target_tools") or [])
    lowered = message.lower()
    math_match = _MATH_EXPR_RE.search(message)

    is_calc_kw = any(k in lowered for k in ("calc", "计算", "math"))
    if math_match and ("calculator" in target_tools or is_calc_kw):
        tool_args: dict[str, Any] = {"expression": math_match.group(1)}
        res = await tool_registry.invoke(
            "calculator",
            tool_args,
            session_id=session_id,
            parent_span=parent_span,
        )
        tool_calls.append({**res, "arguments": tool_args})
    elif any(k in lowered for k in ("time", "date", "now", "utc", "时间", "日期")):
        tool_args = {"tz": "UTC"}
        res = await tool_registry.invoke(
            "datetime_now",
            tool_args,
            session_id=session_id,
            parent_span=parent_span,
        )
        tool_calls.append({**res, "arguments": tool_args})
    elif "wiki_search_tool" in target_tools:
        tool_args = {"query": message, "mode": "hybrid", "top_k": 3}
        res = await tool_registry.invoke(
            "wiki_search_tool",
            tool_args,
            session_id=session_id,
            parent_span=parent_span,
        )
        tool_calls.append({**res, "arguments": tool_args})

    return tool_calls, mcp_calls


@router.post("/chat/send")
async def chat_send(request: Request, payload: ChatSendRequest) -> dict[str, Any]:
    """Orchestrate intent routing, context assembly, Wiki RAG, workflows, and LLM completion."""
    clean_msg = (payload.message or "").strip()
    if not clean_msg:
        raise ValidationError("Chat message must not be empty.")

    (
        llm_profile,
        clean_llm_id,
        clean_rewrite_id,
        clean_rerank_id,
    ) = await _validate_profile_and_rag_overrides(request, payload)
    rag_overrides = _build_rag_overrides(
        payload,
        clean_rewrite_id=clean_rewrite_id,
        clean_rerank_id=clean_rerank_id,
    )

    context_manager = request.app.state.context_manager
    intent_router = request.app.state.intent_router
    wiki_service = request.app.state.wiki_service
    workflow_engine = request.app.state.workflow_engine
    llm_client = request.app.state.llm_client
    registry = request.app.state.registry
    tracer = request.app.state.tracer

    if payload.workflow_id:
        await workflow_engine.get_workflow(payload.workflow_id)
    extra_attachments = await _resolve_attachments(request, payload.attachment_ids)

    session: dict[str, Any]
    if payload.session_id:
        session = await context_manager.get_session(payload.session_id)
    else:
        session = await context_manager.create_session(
            title=clean_msg[:48],
            default_mode=payload.mode,
        )
    sid = session["id"]

    start_perf = time.perf_counter()
    async with tracer.start_span(
        "chat.send",
        "chain",
        session_id=sid,
        inputs={"message": clean_msg, "mode": payload.mode},
    ) as root_span:
        intent_decision = await intent_router.classify(
            clean_msg,
            session_id=sid,
            llm_profile_id=clean_llm_id,
            parent_span=root_span,
        )
        ctx_data = await context_manager.get_context(sid)

        wiki_hits: list[dict[str, Any]] = []
        rewritten_queries: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        mcp_calls: list[dict[str, Any]] = []
        workflow_run_id: str | None = None
        used_model: str | None = None
        usage: dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0.0,
        }

        chosen_wf_id = payload.workflow_id
        should_run_workflow = payload.mode == "workflow" or (
            payload.mode == "auto"
            and (
                bool(chosen_wf_id)
                or (
                    intent_decision["intent"] == "workflow_run"
                    and bool(intent_decision.get("target_workflow_id"))
                )
            )
        )

        if should_run_workflow:
            target_wf_id = (
                chosen_wf_id
                or session.get("default_workflow_id")
                or intent_decision.get("target_workflow_id")
            )
            if not target_wf_id:
                raise ValidationError(
                    "Workflow mode requires workflow_id or a session default_workflow_id."
                )
            wf_run = await workflow_engine.start_workflow_run(
                target_wf_id,
                run_input=clean_msg,
                session_id=sid,
                default_llm_profile_id=clean_llm_id,
                rag_overrides=rag_overrides,
                parent_span=root_span,
                raise_on_error=True,
            )
            workflow_run_id = wf_run["run_id"]
            wiki_hits, tool_calls, mcp_calls, usage = _extract_workflow_artifacts(wf_run)
            rewritten_queries, _, used_model = _extract_workflow_rag_and_model_meta(wf_run)
            answer = _extract_answer_text(wf_run.get("final_output"))
        else:
            if payload.mode == "wiki_qa" or (
                payload.mode == "auto" and intent_decision["intent"] == "wiki_qa"
            ):
                wiki_res = await wiki_service.search(
                    clean_msg,
                    mode="hybrid",
                    top_k=5,
                    tags=payload.wiki_tags,
                    fts_weight=payload.fts_weight,
                    vector_weight=payload.vector_weight,
                    use_query_rewrite=payload.use_query_rewrite,
                    rewrite_profile_id=clean_rewrite_id,
                    session_id=sid,
                    use_rerank=payload.use_rerank,
                    rerank_profile_id=clean_rerank_id,
                    parent_span=root_span,
                )
                wiki_hits = list(wiki_res.get("hits") or [])
                rewritten_queries = list(wiki_res.get("rewritten_queries") or [])
            elif payload.mode == "auto" and intent_decision["intent"] == "tool_mcp_exec":
                tool_calls, mcp_calls = await _maybe_run_auto_tools(
                    request,
                    message=clean_msg,
                    intent_decision=intent_decision,
                    session_id=sid,
                    parent_span=root_span,
                )

            llm_messages = _build_llm_messages(
                ctx_data,
                user_message=clean_msg,
                extra_attachments=extra_attachments,
                wiki_hits=wiki_hits,
                tool_calls=tool_calls,
            )
            llm_resp = await llm_client.complete(
                llm_messages,
                profile=llm_profile,
                parent_span=root_span,
            )
            answer = llm_resp.content
            used_model = llm_resp.model
            usage = {
                "prompt_tokens": llm_resp.prompt_tokens,
                "completion_tokens": llm_resp.completion_tokens,
                "total_tokens": llm_resp.total_tokens,
                "latency_ms": llm_resp.latency_ms,
            }

        resolved_profile_id = clean_llm_id
        if resolved_profile_id is None:
            active_llm = await registry.get_active_profile("llm")
            resolved_profile_id = active_llm["id"]

        usage["latency_ms"] = usage.get("latency_ms") or round(
            (time.perf_counter() - start_perf) * 1000.0, 2
        )
        trace_id = root_span.trace_id
        await _populate_root_span_usage(request, root_span, usage)
        root_span.set_outputs(
            {"answer": answer, "workflow_run_id": workflow_run_id, "wiki_hits": len(wiki_hits)}
        )

    await context_manager.append_message(
        sid,
        role="user",
        content=clean_msg,
        intent=intent_decision,
        trace_id=trace_id,
    )
    assistant_msg = await context_manager.append_message(
        sid,
        role="assistant",
        content=answer or "[empty response]",
        intent=intent_decision,
        wiki_hits=wiki_hits,
        tool_calls=tool_calls + mcp_calls if (tool_calls or mcp_calls) else None,
        workflow_run_id=workflow_run_id,
        trace_id=trace_id,
        usage=usage,
    )

    return {
        "session_id": sid,
        "message_id": assistant_msg["id"],
        "answer": answer,
        "intent": intent_decision,
        "wiki_hits": wiki_hits,
        "rewritten_queries": rewritten_queries,
        "tool_calls": tool_calls,
        "mcp_calls": mcp_calls,
        "workflow_run_id": workflow_run_id,
        "llm_profile_id": resolved_profile_id,
        "model": used_model,
        "usage": usage,
        "trace_id": trace_id,
    }


@router.post("/chat/stream")
async def chat_stream(request: Request, payload: ChatSendRequest) -> StreamingResponse:
    """Validate upfront, then stream chat orchestration events as SSE."""
    clean_msg = (payload.message or "").strip()
    if not clean_msg:
        raise ValidationError("Chat message must not be empty.")

    (
        llm_profile,
        clean_llm_id,
        clean_rewrite_id,
        clean_rerank_id,
    ) = await _validate_profile_and_rag_overrides(request, payload)
    rag_overrides = _build_rag_overrides(
        payload,
        clean_rewrite_id=clean_rewrite_id,
        clean_rerank_id=clean_rerank_id,
    )

    context_manager = request.app.state.context_manager
    intent_router = request.app.state.intent_router
    wiki_service = request.app.state.wiki_service
    workflow_engine = request.app.state.workflow_engine
    llm_client = request.app.state.llm_client
    registry = request.app.state.registry
    tracer = request.app.state.tracer

    if payload.workflow_id:
        await workflow_engine.get_workflow(payload.workflow_id)
    extra_attachments = await _resolve_attachments(request, payload.attachment_ids)

    is_new_session = False
    if payload.session_id:
        session = await context_manager.get_session(payload.session_id)
    else:
        is_new_session = True
        session = await context_manager.create_session(
            title=clean_msg[:48],
            default_mode=payload.mode,
        )
    sid = session["id"]

    async def _event_generator() -> AsyncIterator[str]:
        start_perf = time.perf_counter()
        try:
            yield _sse_line(
                "session",
                {"session_id": sid, "title": session["title"], "is_new": is_new_session},
            )
            async with tracer.start_span(
                "chat.stream",
                "chain",
                session_id=sid,
                inputs={"message": clean_msg, "mode": payload.mode},
            ) as root_span:
                trace_id = root_span.trace_id
                intent_decision = await intent_router.classify(
                    clean_msg,
                    session_id=sid,
                    llm_profile_id=clean_llm_id,
                    parent_span=root_span,
                )
                yield _sse_line("intent", intent_decision)

                ctx_data = await context_manager.get_context(sid)
                yield _sse_line(
                    "context",
                    {
                        "session_id": sid,
                        "budget": ctx_data["budget"],
                        "attached_count": len(ctx_data["attachments"]) + len(extra_attachments),
                    },
                )

                wiki_hits: list[dict[str, Any]] = []
                rewritten_queries: list[str] = []
                rerank_meta: dict[str, Any] = {
                    "rerank_profile_id": None,
                    "rerank_provider": None,
                    "rerank_model": None,
                }
                tool_calls: list[dict[str, Any]] = []
                mcp_calls: list[dict[str, Any]] = []
                workflow_run_id: str | None = None
                used_model: str | None = None
                answer_parts: list[str] = []
                usage: dict[str, Any] = {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "latency_ms": 0.0,
                }

                chosen_wf_id = payload.workflow_id
                should_run_workflow = payload.mode == "workflow" or (
                    payload.mode == "auto"
                    and (
                        bool(chosen_wf_id)
                        or (
                            intent_decision["intent"] == "workflow_run"
                            and bool(intent_decision.get("target_workflow_id"))
                        )
                    )
                )

                if should_run_workflow:
                    target_wf_id = (
                        chosen_wf_id
                        or session.get("default_workflow_id")
                        or intent_decision.get("target_workflow_id")
                    )
                    if not target_wf_id:
                        raise ValidationError(
                            "Workflow mode requires workflow_id or a session default_workflow_id."
                        )
                    wf_run = await workflow_engine.start_workflow_run(
                        target_wf_id,
                        run_input=clean_msg,
                        session_id=sid,
                        default_llm_profile_id=clean_llm_id,
                        rag_overrides=rag_overrides,
                        parent_span=root_span,
                        raise_on_error=True,
                    )
                    workflow_run_id = wf_run["run_id"]
                    wiki_hits, tool_calls, mcp_calls, usage = _extract_workflow_artifacts(wf_run)
                    rewritten_queries, rerank_meta, used_model = (
                        _extract_workflow_rag_and_model_meta(wf_run)
                    )
                    if rewritten_queries:
                        yield _sse_line(
                            "query_rewrite",
                            {"queries": rewritten_queries, "query": clean_msg},
                        )
                    if wiki_hits:
                        yield _sse_line(
                            "wiki_hits",
                            {
                                "hits": wiki_hits,
                                "rewritten_queries": rewritten_queries,
                                **rerank_meta,
                            },
                        )
                    for tc in tool_calls:
                        yield _sse_line(
                            "tool_start",
                            {"kind": "tool", "name": tc["tool"], "arguments": tc["arguments"]},
                        )
                        yield _sse_line(
                            "tool_end",
                            {
                                "kind": "tool",
                                "name": tc["tool"],
                                "result": tc["result"],
                                "latency_ms": tc["latency_ms"],
                                "status": tc["status"],
                            },
                        )
                    for mc in mcp_calls:
                        yield _sse_line(
                            "tool_start",
                            {
                                "kind": "mcp",
                                "server_id": mc["server_id"],
                                "name": mc["tool"],
                                "arguments": mc["arguments"],
                            },
                        )
                        yield _sse_line(
                            "tool_end",
                            {
                                "kind": "mcp",
                                "server_id": mc["server_id"],
                                "name": mc["tool"],
                                "result": mc["result"],
                                "latency_ms": mc["latency_ms"],
                                "is_error": mc["is_error"],
                            },
                        )
                    answer = _extract_answer_text(wf_run.get("final_output"))
                    if answer:
                        answer_parts.append(answer)
                        yield _sse_line("token", {"delta": answer})
                else:
                    if payload.mode == "wiki_qa" or (
                        payload.mode == "auto" and intent_decision["intent"] == "wiki_qa"
                    ):
                        wiki_res = await wiki_service.search(
                            clean_msg,
                            mode="hybrid",
                            top_k=5,
                            tags=payload.wiki_tags,
                            fts_weight=payload.fts_weight,
                            vector_weight=payload.vector_weight,
                            use_query_rewrite=payload.use_query_rewrite,
                            rewrite_profile_id=clean_rewrite_id,
                            session_id=sid,
                            use_rerank=payload.use_rerank,
                            rerank_profile_id=clean_rerank_id,
                            parent_span=root_span,
                        )
                        wiki_hits = list(wiki_res.get("hits") or [])
                        rewritten_queries = list(wiki_res.get("rewritten_queries") or [])
                        rerank_meta = {
                            "rerank_profile_id": wiki_res.get("rerank_profile_id"),
                            "rerank_provider": wiki_res.get("rerank_provider"),
                            "rerank_model": wiki_res.get("rerank_model"),
                        }
                        if rewritten_queries:
                            yield _sse_line(
                                "query_rewrite",
                                {"queries": rewritten_queries, "query": clean_msg},
                            )
                        yield _sse_line(
                            "wiki_hits",
                            {
                                "hits": wiki_hits,
                                "rewritten_queries": rewritten_queries,
                                **rerank_meta,
                            },
                        )
                    elif payload.mode == "auto" and intent_decision["intent"] == "tool_mcp_exec":
                        tool_calls, mcp_calls = await _maybe_run_auto_tools(
                            request,
                            message=clean_msg,
                            intent_decision=intent_decision,
                            session_id=sid,
                            parent_span=root_span,
                        )
                        for tc in tool_calls:
                            yield _sse_line(
                                "tool_start",
                                {
                                    "kind": "tool",
                                    "name": tc["tool"],
                                    "arguments": tc.get("arguments") or {},
                                },
                            )
                            yield _sse_line(
                                "tool_end",
                                {
                                    "kind": "tool",
                                    "name": tc["tool"],
                                    "result": tc["result"],
                                    "latency_ms": tc["latency_ms"],
                                    "status": tc["status"],
                                },
                            )

                    llm_messages = _build_llm_messages(
                        ctx_data,
                        user_message=clean_msg,
                        extra_attachments=extra_attachments,
                        wiki_hits=wiki_hits,
                        tool_calls=tool_calls,
                    )
                    active_or_override = (
                        llm_profile
                        if llm_profile is not None
                        else await registry.get_active_profile("llm")
                    )
                    used_model = str(active_or_override.get("model") or "mock-chat-v1")
                    async for chunk in llm_client.stream(
                        llm_messages,
                        profile=llm_profile,
                        parent_span=root_span,
                    ):
                        if chunk.delta:
                            answer_parts.append(chunk.delta)
                            yield _sse_line("token", {"delta": chunk.delta})
                        if chunk.usage:
                            usage["prompt_tokens"] = int(chunk.usage.get("prompt_tokens") or 0)
                            usage["completion_tokens"] = int(
                                chunk.usage.get("completion_tokens") or 0
                            )
                            usage["total_tokens"] = int(chunk.usage.get("total_tokens") or 0)

                resolved_profile_id = clean_llm_id
                if resolved_profile_id is None:
                    active_llm = await registry.get_active_profile("llm")
                    resolved_profile_id = active_llm["id"]

                answer = "".join(answer_parts)
                usage["latency_ms"] = round((time.perf_counter() - start_perf) * 1000.0, 2)
                await _populate_root_span_usage(request, root_span, usage)
                root_span.set_outputs({"answer": answer, "workflow_run_id": workflow_run_id})

                yield _sse_line("usage", {**usage, "trace_id": trace_id})

                await context_manager.append_message(
                    sid,
                    role="user",
                    content=clean_msg,
                    intent=intent_decision,
                    trace_id=trace_id,
                )
                assistant_msg = await context_manager.append_message(
                    sid,
                    role="assistant",
                    content=answer or "[empty response]",
                    intent=intent_decision,
                    wiki_hits=wiki_hits,
                    tool_calls=tool_calls + mcp_calls if (tool_calls or mcp_calls) else None,
                    workflow_run_id=workflow_run_id,
                    trace_id=trace_id,
                    usage=usage,
                )
                yield _sse_line(
                    "done",
                    {
                        "session_id": sid,
                        "message_id": assistant_msg["id"],
                        "answer": answer,
                        "rewritten_queries": rewritten_queries,
                        "workflow_run_id": workflow_run_id,
                        "llm_profile_id": resolved_profile_id,
                        "model": used_model,
                        "trace_id": trace_id,
                        "usage": usage,
                    },
                )
        except AppError as exc:
            yield _sse_line(
                "error",
                {"code": exc.code, "message": exc.message, "details": exc.details},
            )
        except Exception as exc:
            yield _sse_line(
                "error",
                {"code": "internal_error", "message": redact_text(str(exc)), "details": {}},
            )

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/pipeline/e2e")
async def run_pipeline_e2e(
    request: Request,
    payload: PipelineE2ERequest,
) -> dict[str, Any]:
    """Orchestrate OCR/text -> Wiki ingest & search -> Intent -> Context -> Workflow -> Trace."""
    ocr_service = request.app.state.ocr_service
    wiki_service = request.app.state.wiki_service
    context_manager = request.app.state.context_manager
    intent_router = request.app.state.intent_router
    workflow_engine = request.app.state.workflow_engine
    registry = request.app.state.registry
    tracer = request.app.state.tracer

    raw_text = (payload.text or payload.ocr_text or "").strip()
    raw_query = (payload.query or payload.message or "").strip()
    if not raw_text and not raw_query and not payload.ocr_job_id:
        raise ValidationError(
            "Pipeline E2E requires at least one of text, ocr_text, ocr_job_id, message, or query."
        )

    (
        _llm_profile,
        clean_llm_id,
        clean_rewrite_id,
        clean_rerank_id,
    ) = await _validate_profile_and_rag_overrides(request, payload)
    rag_overrides = _build_rag_overrides(
        payload,
        clean_rewrite_id=clean_rewrite_id,
        clean_rerank_id=clean_rerank_id,
    )

    if payload.workflow_id:
        await workflow_engine.get_workflow(payload.workflow_id)

    ocr_job: dict[str, Any] | None = None
    if payload.ocr_job_id:
        ocr_job = await ocr_service.get_job(payload.ocr_job_id)

    if payload.session_id:
        session = await context_manager.get_session(payload.session_id)
    else:
        session = await context_manager.create_session(title="E2E Pipeline Session")
    sid = session["id"]

    async with tracer.start_span(
        "pipeline.e2e",
        "chain",
        session_id=sid,
        inputs={
            "ocr_job_id": payload.ocr_job_id,
            "has_text": bool(raw_text),
            "query": raw_query,
            "workflow_id": payload.workflow_id,
        },
    ) as root_span:
        wiki_document_id: str | None = None
        if ocr_job is not None:
            if payload.ingest_to_wiki and str(ocr_job.get("text") or "").strip():
                wiki_res = await ocr_service.send_to_wiki(
                    ocr_job["id"],
                    title=payload.wiki_title,
                )
                wiki_document_id = wiki_res["document_id"]
            if str(ocr_job.get("text") or "").strip():
                await ocr_service.send_to_context(ocr_job["id"], session_id=sid)
        elif raw_text:
            doc_title = (payload.wiki_title or "E2E Document").strip()
            if payload.ingest_to_wiki:
                doc = await wiki_service.ingest_text(
                    title=doc_title,
                    content=raw_text,
                    source_type="ocr" if payload.ocr_text else "text",
                    parent_span=root_span,
                )
                wiki_document_id = doc["document_id"]
            await context_manager.add_attachment(
                sid,
                source_type="ocr" if payload.ocr_text else "custom",
                title=doc_title,
                content=raw_text,
                is_pinned=True,
            )

        effective_query = (
            raw_query
            or raw_text
            or (str(ocr_job.get("text") or "").strip() if ocr_job else "")
        )
        intent_decision = await intent_router.classify(
            effective_query,
            session_id=sid,
            llm_profile_id=clean_llm_id,
            parent_span=root_span,
        )
        wiki_search = await wiki_service.search(
            effective_query,
            mode="hybrid",
            top_k=5,
            tags=payload.wiki_tags,
            fts_weight=payload.fts_weight,
            vector_weight=payload.vector_weight,
            use_query_rewrite=payload.use_query_rewrite,
            rewrite_profile_id=clean_rewrite_id,
            session_id=sid,
            use_rerank=payload.use_rerank,
            rerank_profile_id=clean_rerank_id,
            parent_span=root_span,
        )
        wiki_hits = list(wiki_search.get("hits") or [])
        rewritten_queries = list(wiki_search.get("rewritten_queries") or [])

        target_wf_id = payload.workflow_id
        if not target_wf_id:
            all_wfs = await workflow_engine.list_workflows()
            preferred = next(
                (w["id"] for w in all_wfs if w["id"] == "tpl-e2e-research-assistant"),
                None,
            )
            target_wf_id = preferred or (all_wfs[0]["id"] if all_wfs else None)

        workflow_run_id: str | None = None
        tool_calls: list[dict[str, Any]] = []
        mcp_calls: list[dict[str, Any]] = []
        used_model: str | None = None
        usage: dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_ms": 0.0,
        }
        answer = ""

        if target_wf_id:
            wf_run = await workflow_engine.start_workflow_run(
                target_wf_id,
                run_input=effective_query,
                session_id=sid,
                default_llm_profile_id=clean_llm_id,
                rag_overrides=rag_overrides,
                parent_span=root_span,
                raise_on_error=True,
            )
            workflow_run_id = wf_run["run_id"]
            wf_hits, tool_calls, mcp_calls, usage = _extract_workflow_artifacts(wf_run)
            wf_rw, _, used_model = _extract_workflow_rag_and_model_meta(wf_run)
            if not wiki_hits and wf_hits:
                wiki_hits = wf_hits
            if not rewritten_queries and wf_rw:
                rewritten_queries = wf_rw
            answer = _extract_answer_text(wf_run.get("final_output"))

        resolved_profile_id = clean_llm_id
        if resolved_profile_id is None:
            active_llm = await registry.get_active_profile("llm")
            resolved_profile_id = active_llm["id"]

        trace_id = root_span.trace_id
        await _populate_root_span_usage(request, root_span, usage)
        root_span.set_outputs(
            {
                "wiki_document_id": wiki_document_id,
                "workflow_run_id": workflow_run_id,
                "answer": answer,
            }
        )

    await context_manager.append_message(
        sid,
        role="user",
        content=effective_query,
        intent=intent_decision,
        trace_id=trace_id,
    )
    await context_manager.append_message(
        sid,
        role="assistant",
        content=answer or "[empty response]",
        intent=intent_decision,
        wiki_hits=wiki_hits,
        tool_calls=tool_calls + mcp_calls if (tool_calls or mcp_calls) else None,
        workflow_run_id=workflow_run_id,
        trace_id=trace_id,
        usage=usage,
    )

    return {
        "session_id": sid,
        "ocr_job_id": payload.ocr_job_id,
        "wiki_document_id": wiki_document_id,
        "intent": intent_decision,
        "wiki_hits": wiki_hits,
        "rewritten_queries": rewritten_queries,
        "tool_calls": tool_calls,
        "mcp_calls": mcp_calls,
        "workflow_run_id": workflow_run_id,
        "llm_profile_id": resolved_profile_id,
        "model": used_model,
        "answer": answer,
        "usage": usage,
        "trace_id": trace_id,
    }
