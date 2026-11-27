"""Async DAG workflow engine with interpolation, checkpoints, cancellation, and SSE."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from app.context.service import ContextManager
from app.core.errors import (
    AppError,
    BadRequestError,
    NotFoundError,
    ValidationError,
    _sanitize_validation_errors,
)
from app.core.logging import redact_obj, redact_text
from app.intent.router import IntentRouter
from app.observability.tracer import ObservabilityService, SpanHandle
from app.ocr.service import OCRService
from app.providers.llm_client import LLMClient, LLMMessage
from app.storage.db import DatabaseManager
from app.tools.mcp_manager import MCPClientManager
from app.tools.registry import ToolRegistry
from app.wiki.service import WikiService, resolve_hybrid_weights
from app.workflow.models import WorkflowDefinition, WorkflowNode

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
MAX_NODE_RETRIES = 10


def _norm_opt_id(val: Any) -> str | None:
    if val is None:
        return None
    cleaned = str(val).strip()
    return cleaned or None


def _pick_node_or_override(cfg: dict[str, Any], overrides: dict[str, Any], key: str) -> Any:
    if key in cfg and cfg[key] is not None:
        return cfg[key]
    return overrides.get(key)


def _parse_str_list_cfg(val: Any, node_id: str, field_name: str) -> list[str] | None:
    if val is None:
        return None
    if isinstance(val, str):
        items = [part.strip() for part in val.split(",") if part.strip()]
        return items or None
    if isinstance(val, list):
        items = [str(part).strip() for part in val if str(part).strip()]
        return items or None
    raise ValidationError(
        f"Wiki node '{node_id}' config.{field_name} must be a list or comma-separated string."
    )


def _parse_bool_cfg(val: Any, node_id: str, field_name: str, default: bool = False) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        lowered = val.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ValidationError(f"Wiki node '{node_id}' config.{field_name} must be a boolean.")


def _parse_optional_float_cfg(val: Any, node_id: str, field_name: str) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise ValidationError(f"Wiki node '{node_id}' config.{field_name} must be a number.")
    try:
        parsed = float(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"Wiki node '{node_id}' has invalid {field_name} {val!r}."
        ) from exc
    if not math.isfinite(parsed):
        raise ValidationError(f"Wiki node '{node_id}' config.{field_name} must be finite.")
    return parsed


def _parse_optional_int_cfg(val: Any, node_id: str, field_name: str) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, (bool, float)):
        raise ValidationError(f"Wiki node '{node_id}' config.{field_name} must be an integer.")
    try:
        return int(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"Wiki node '{node_id}' has invalid {field_name} {val!r}."
        ) from exc


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_json_loads(raw: str | None, fallback: Any = None) -> Any:
    if raw is None or raw == "":
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _to_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        if isinstance(val.get("content"), str):
            return val["content"]
        if isinstance(val.get("text"), str):
            return val["text"]
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, (list, tuple)):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def _traverse_path(cur: Any, parts: list[str]) -> Any:
    for part in parts:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, (list, tuple)) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return ""
        else:
            return ""
    return cur


def _lookup_path(expr: str, ctx: dict[str, Any]) -> Any:
    if expr == "input":
        return ctx.get("input")
    if expr == "last_output":
        return ctx.get("last_output")
    if expr == "session_id":
        return ctx.get("session_id")
    if expr.startswith("input."):
        return _traverse_path(ctx.get("input"), expr.split(".")[1:])
    if expr.startswith("vars."):
        parts = expr.split(".")
        if len(parts) < 2:
            return ""
        variables = ctx.get("vars") or {}
        var_name = parts[1]
        if var_name not in variables:
            return ""
        return _traverse_path(variables[var_name], parts[2:])
    if expr.startswith("steps."):
        parts = expr.split(".")
        if len(parts) < 3:
            return ""
        node_id = parts[1]
        steps = ctx.get("steps") or {}
        if node_id not in steps:
            return ""
        if parts[2] != "output":
            return ""
        return _traverse_path(steps[node_id].get("output"), parts[3:])
    return ""


def render_template(value: Any, ctx: dict[str, Any]) -> Any:
    """Recursively interpolate {{input}} and {{steps.<id>.output}} expressions."""
    if isinstance(value, dict):
        return {k: render_template(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [render_template(item, ctx) for item in value]
    if not isinstance(value, str):
        return value

    stripped = value.strip()
    full_match = _TEMPLATE_RE.fullmatch(stripped)
    if full_match:
        resolved = _lookup_path(full_match.group(1), ctx)
        return resolved

    def _replace(match: re.Match[str]) -> str:
        resolved = _lookup_path(match.group(1), ctx)
        return _to_text(resolved)

    return _TEMPLATE_RE.sub(_replace, value)


def _format_sse(event: str, data: Any) -> str:
    payload = json.dumps(redact_obj(data), ensure_ascii=False)
    return f"event: {event}\ndata: {payload}\n\n"


@dataclass
class _RunStreamState:
    history: list[tuple[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue[tuple[str, Any] | None]] = field(default_factory=set)
    finished: bool = False
    finished_at: float | None = None

    def publish(self, event: str, data: Any) -> None:
        self.history.append((event, data))
        for q in list(self.subscribers):
            q.put_nowait((event, data))

    def finish(self) -> None:
        self.finished = True
        self.finished_at = time.monotonic()
        for q in list(self.subscribers):
            q.put_nowait(None)


class WorkflowEngine:
    """Manages workflow CRUD, DAG validation, step execution, checkpoints, and SSE."""

    def __init__(
        self,
        db: DatabaseManager,
        tracer: ObservabilityService,
        *,
        llm_client: LLMClient,
        wiki_service: WikiService,
        ocr_service: OCRService,
        context_manager: ContextManager,
        intent_router: IntentRouter,
        tool_registry: ToolRegistry,
        mcp_manager: MCPClientManager,
    ) -> None:
        self.db = db
        self.tracer = tracer
        self.llm_client = llm_client
        self.wiki_service = wiki_service
        self.ocr_service = ocr_service
        self.context_manager = context_manager
        self.intent_router = intent_router
        self.tool_registry = tool_registry
        self.mcp_manager = mcp_manager
        self._streams: dict[str, _RunStreamState] = {}
        self._bg_tasks: dict[str, asyncio.Task[Any]] = {}

    @staticmethod
    def _workflow_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "description": str(row["description"] or ""),
            "definition": _safe_json_loads(row["definition_json"], {"nodes": [], "edges": []}),
            "is_template": bool(row["is_template"]),
            "version": int(row["version"]),
            "last_run_status": row["last_run_status"],
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _step_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "step_index": int(row["step_index"]),
            "node_id": str(row["node_id"]),
            "node_name": str(row["node_name"]),
            "node_type": str(row["node_type"]),
            "status": str(row["status"]),
            "input": _safe_json_loads(row["input_json"]),
            "output": _safe_json_loads(row["output_json"]),
            "error_message": row["error_message"],
            "attempt": int(row["attempt"]),
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "latency_ms": float(row["latency_ms"]) if row["latency_ms"] is not None else None,
        }

    def _prune_finished_streams(
        self,
        *,
        max_finished: int = 128,
        ttl_s: float = 300.0,
    ) -> None:
        now = time.monotonic()
        finished_items: list[tuple[str, float]] = []
        for rid, state in list(self._streams.items()):
            if not state.finished or state.subscribers:
                continue
            finished_at = state.finished_at if state.finished_at is not None else now
            if (now - finished_at) >= ttl_s:
                self._streams.pop(rid, None)
            else:
                finished_items.append((rid, finished_at))
        if len(finished_items) > max_finished:
            finished_items.sort(key=lambda item: item[1])
            excess = len(finished_items) - max_finished
            for rid, _ in finished_items[:excess]:
                self._streams.pop(rid, None)

    @staticmethod
    def _validate_definition(raw_def: Any) -> WorkflowDefinition:
        if not isinstance(raw_def, dict):
            raise ValidationError("Workflow definition must be a JSON object.")
        try:
            return WorkflowDefinition.model_validate(raw_def)
        except (PydanticValidationError, TypeError, ValueError) as exc:
            details = (
                {"errors": _sanitize_validation_errors(list(exc.errors(include_url=False)))}
                if isinstance(exc, PydanticValidationError)
                else {}
            )
            raise ValidationError("Invalid workflow definition.", details=details) from exc

    @staticmethod
    def _canonicalize_definition(raw_def: dict[str, Any]) -> dict[str, Any]:
        definition = WorkflowEngine._validate_definition(raw_def)
        definition.validate_dag()
        edges = definition.normalized_edges()
        out = {
            "nodes": [n.model_dump() for n in definition.nodes],
            "edges": [
                {"source": e.source, "target": e.target, "condition": e.condition}
                for e in edges
            ],
        }
        if definition.entry_node_id is not None:
            out["entry_node_id"] = definition.entry_node_id
        return out

    async def list_workflows(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM workflows ORDER BY is_template DESC, updated_at DESC"
        )
        return [self._workflow_row_to_dict(r) for r in rows]

    async def get_workflow(self, workflow_id: str) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if row is None:
            raise NotFoundError(f"Workflow '{workflow_id}' not found.")
        return self._workflow_row_to_dict(row)

    async def create_workflow(
        self,
        *,
        name: str,
        description: str = "",
        definition: dict[str, Any],
        is_template: bool = False,
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValidationError("Workflow name must not be empty.")
        canonical = self._canonicalize_definition(definition)
        wf_id = str(uuid.uuid4())
        now = _now_iso()
        await self.db.execute(
            """
            INSERT INTO workflows (
                id, name, description, definition_json, is_template, version,
                last_run_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 1, NULL, ?, ?)
            """,
            (
                wf_id,
                clean_name,
                description or "",
                json.dumps(canonical, ensure_ascii=False),
                1 if is_template else 0,
                now,
                now,
            ),
        )
        return await self.get_workflow(wf_id)

    async def update_workflow(
        self,
        workflow_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        definition: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = await self.get_workflow(workflow_id)
        new_name = (name.strip() if name is not None else existing["name"])
        if not new_name:
            raise ValidationError("Workflow name must not be empty.")
        new_desc = existing["description"] if description is None else description
        new_def = (
            self._canonicalize_definition(definition)
            if definition is not None
            else existing["definition"]
        )
        now = _now_iso()
        await self.db.execute(
            """
            UPDATE workflows
            SET name = ?, description = ?, definition_json = ?,
                version = version + 1, updated_at = ?
            WHERE id = ?
            """,
            (
                new_name,
                new_desc,
                json.dumps(new_def, ensure_ascii=False),
                now,
                workflow_id,
            ),
        )
        return await self.get_workflow(workflow_id)

    async def delete_workflow(self, workflow_id: str) -> dict[str, Any]:
        await self.get_workflow(workflow_id)
        await self.db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        return {"deleted": True, "id": workflow_id}

    async def get_run(self, run_id: str) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM workflow_runs WHERE id = ?", (run_id,))
        if row is None:
            raise NotFoundError(f"Workflow run '{run_id}' not found.")
        step_rows = await self.db.fetchall(
            "SELECT * FROM workflow_step_logs WHERE run_id = ? ORDER BY step_index ASC",
            (run_id,),
        )
        return {
            "run_id": str(row["id"]),
            "workflow_id": str(row["workflow_id"]),
            "session_id": row["session_id"],
            "status": str(row["status"]),
            "step_logs": [self._step_row_to_dict(sr) for sr in step_rows],
            "final_output": _safe_json_loads(row["output_json"]),
            "error_message": row["error_message"],
            "trace_id": row["trace_id"],
            "started_at": str(row["started_at"]),
            "finished_at": row["finished_at"],
            "latency_ms": float(row["latency_ms"]) if row["latency_ms"] is not None else None,
        }

    async def cancel_run(self, run_id: str) -> dict[str, Any]:
        run = await self.get_run(run_id)
        if run["status"] in ("completed", "failed", "cancelled"):
            return run
        await self.db.execute(
            "UPDATE workflow_runs SET cancel_requested = 1 WHERE id = ?",
            (run_id,),
        )
        if run["status"] == "pending":
            now = _now_iso()
            await self.db.execute(
                """
                UPDATE workflow_runs
                SET status = 'cancelled', finished_at = ?, error_message = 'Cancelled before start.'
                WHERE id = ?
                """,
                (now, run_id),
            )
            await self.db.execute(
                "UPDATE workflows SET last_run_status = 'cancelled', updated_at = ? WHERE id = ?",
                (now, run["workflow_id"]),
            )
            updated = await self.get_run(run_id)
            stream_state = self._streams.get(run_id)
            if stream_state is not None:
                stream_state.publish(
                    "status",
                    {"run_id": run_id, "status": "cancelled", "trace_id": updated["trace_id"]},
                )
                stream_state.publish("done", updated)
                stream_state.finish()
                self._prune_finished_streams()
            return updated
        return await self.get_run(run_id)

    async def _is_cancel_requested(self, run_id: str) -> bool:
        row = await self.db.fetchone(
            "SELECT cancel_requested FROM workflow_runs WHERE id = ?",
            (run_id,),
        )
        return bool(row and int(row["cancel_requested"]) == 1)

    async def _execute_node(
        self,
        node: WorkflowNode,
        ctx: dict[str, Any],
        *,
        span: SpanHandle,
        default_llm_profile_id: str | None = None,
        rag_overrides: dict[str, Any] | None = None,
    ) -> Any:
        cfg = render_template(node.config or {}, ctx)
        if not isinstance(cfg, dict):
            cfg = {}
        overrides = rag_overrides or {}
        input_text = _to_text(ctx.get("input"))
        last_text = _to_text(ctx.get("last_output")) or input_text
        session_id = ctx.get("session_id")

        if node.type == "intent":
            query_text = _to_text(cfg.get("text")) or input_text
            node_pid = _norm_opt_id(cfg.get("llm_profile_id"))
            resolved_pid = node_pid if node_pid is not None else default_llm_profile_id
            return await self.intent_router.classify(
                query_text,
                session_id=session_id,
                llm_profile_id=resolved_pid,
                parent_span=span,
            )

        if node.type == "wiki":
            query = _to_text(cfg.get("query")) or input_text
            mode = str(cfg.get("mode") or "hybrid")
            raw_top_k = cfg.get("top_k")
            if raw_top_k is None or raw_top_k == "":
                top_k = 5
            else:
                if isinstance(raw_top_k, bool):
                    raise ValidationError(
                        f"Wiki node '{node.id}' config.top_k must be an integer."
                    )
                try:
                    top_k = int(raw_top_k)
                except (TypeError, ValueError) as exc:
                    raise ValidationError(
                        f"Wiki node '{node.id}' has invalid top_k {raw_top_k!r}."
                    ) from exc

            tags = _parse_str_list_cfg(
                _pick_node_or_override(cfg, overrides, "tags"), node.id, "tags"
            )
            source_types = _parse_str_list_cfg(
                _pick_node_or_override(cfg, overrides, "source_types"),
                node.id,
                "source_types",
            )
            document_ids = _parse_str_list_cfg(
                _pick_node_or_override(cfg, overrides, "document_ids"),
                node.id,
                "document_ids",
            )
            node_fts = _parse_optional_float_cfg(cfg.get("fts_weight"), node.id, "fts_weight")
            node_vec = _parse_optional_float_cfg(
                cfg.get("vector_weight"), node.id, "vector_weight"
            )
            node_alpha = _parse_optional_float_cfg(cfg.get("alpha"), node.id, "alpha")
            ov_fts = _parse_optional_float_cfg(
                overrides.get("fts_weight"), node.id, "fts_weight"
            )
            ov_vec = _parse_optional_float_cfg(
                overrides.get("vector_weight"), node.id, "vector_weight"
            )
            ov_alpha = _parse_optional_float_cfg(overrides.get("alpha"), node.id, "alpha")

            node_has_weights = node_fts is not None or node_vec is not None
            node_has_alpha = node_alpha is not None
            if node_has_weights and node_has_alpha:
                fts_weight, vector_weight, alpha = node_fts, node_vec, node_alpha
            elif node_has_alpha:
                fts_weight, vector_weight, alpha = None, None, node_alpha
            elif node_has_weights:
                fts_weight, vector_weight, alpha = node_fts, node_vec, None
            else:
                fts_weight, vector_weight, alpha = ov_fts, ov_vec, ov_alpha
            use_query_rewrite = _parse_bool_cfg(
                _pick_node_or_override(cfg, overrides, "use_query_rewrite"),
                node.id,
                "use_query_rewrite",
                default=False,
            )
            node_rw_pid = _norm_opt_id(cfg.get("rewrite_profile_id"))
            rewrite_profile_id = (
                node_rw_pid
                if node_rw_pid is not None
                else _norm_opt_id(overrides.get("rewrite_profile_id"))
            )
            use_rerank = _parse_bool_cfg(
                _pick_node_or_override(cfg, overrides, "use_rerank"),
                node.id,
                "use_rerank",
                default=False,
            )
            rerank_top_n = _parse_optional_int_cfg(
                _pick_node_or_override(cfg, overrides, "rerank_top_n"),
                node.id,
                "rerank_top_n",
            )
            node_rr_pid = _norm_opt_id(cfg.get("rerank_profile_id"))
            rerank_profile_id = (
                node_rr_pid
                if node_rr_pid is not None
                else _norm_opt_id(overrides.get("rerank_profile_id"))
            )

            return await self.wiki_service.search(
                query,
                mode=mode,
                top_k=top_k,
                tags=tags,
                source_types=source_types,
                document_ids=document_ids,
                fts_weight=fts_weight,
                vector_weight=vector_weight,
                alpha=alpha,
                use_query_rewrite=use_query_rewrite,
                rewrite_profile_id=rewrite_profile_id,
                session_id=session_id,
                use_rerank=use_rerank,
                rerank_top_n=rerank_top_n,
                rerank_profile_id=rerank_profile_id,
                parent_span=span,
            )

        if node.type == "ocr":
            job_id = str(cfg.get("job_id") or "").strip()
            if not job_id and isinstance(ctx.get("input"), dict):
                job_id = str(ctx["input"].get("ocr_job_id") or "").strip()
            if not job_id:
                raise BadRequestError(
                    f"OCR workflow node '{node.id}' requires 'job_id' in config or input."
                )
            return await self.ocr_service.get_job(job_id)

        if node.type == "tool":
            tool_name = str(cfg.get("tool_name") or cfg.get("name") or "").strip()
            if not tool_name:
                raise ValidationError(f"Tool node '{node.id}' requires config.tool_name.")
            arguments = cfg.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            return await self.tool_registry.invoke(
                tool_name,
                arguments,
                session_id=session_id,
                parent_span=span,
            )

        if node.type == "mcp":
            server_id = str(cfg.get("server_id") or "").strip()
            tool_name = str(cfg.get("tool_name") or cfg.get("name") or "").strip()
            arguments = cfg.get("arguments")
            if not isinstance(arguments, dict):
                arguments = {}
            auto_connect = bool(cfg.get("auto_connect", False))
            optional = bool(cfg.get("optional", False))

            if not server_id:
                raise ValidationError(f"MCP node '{node.id}' requires config.server_id.")
            if not tool_name:
                raise ValidationError(f"MCP node '{node.id}' requires config.tool_name.")

            try:
                srv = await self.mcp_manager.get_server(server_id)
                if srv["status"] != "connected" and auto_connect:
                    await self.mcp_manager.connect(server_id)
                return await self.mcp_manager.call_tool(
                    server_id,
                    tool_name,
                    arguments,
                    session_id=session_id,
                    parent_span=span,
                )
            except AppError as exc:
                if optional:
                    return {
                        "skipped": True,
                        "optional": True,
                        "reason": exc.message,
                        "server_id": server_id,
                        "tool_name": tool_name,
                    }
                raise

        if node.type == "llm":
            sys_prompt = _to_text(cfg.get("system_prompt") or cfg.get("system"))
            prompt = _to_text(cfg.get("prompt")) or last_text
            messages: list[LLMMessage] = []
            if sys_prompt:
                messages.append(LLMMessage(role="system", content=sys_prompt))
            messages.append(LLMMessage(role="user", content=prompt))
            raw_temp = cfg.get("temperature")
            if raw_temp is None or raw_temp == "":
                temp = None
            else:
                if isinstance(raw_temp, bool):
                    raise ValidationError(
                        f"LLM node '{node.id}' config.temperature must be a number."
                    )
                try:
                    temp = float(raw_temp)
                except (TypeError, ValueError) as exc:
                    raise ValidationError(
                        f"LLM node '{node.id}' has invalid temperature {raw_temp!r}."
                    ) from exc
                if not math.isfinite(temp) or temp < 0.0 or temp > 2.0:
                    raise ValidationError(
                        f"LLM node '{node.id}' config.temperature must be between 0.0 and 2.0."
                    )
            raw_max = cfg.get("max_tokens")
            if raw_max is None or raw_max == "":
                max_tok = None
            else:
                if isinstance(raw_max, bool):
                    raise ValidationError(
                        f"LLM node '{node.id}' config.max_tokens must be an integer."
                    )
                try:
                    max_tok = int(raw_max)
                except (TypeError, ValueError) as exc:
                    raise ValidationError(
                        f"LLM node '{node.id}' has invalid max_tokens {raw_max!r}."
                    ) from exc
                if max_tok < 1:
                    raise ValidationError(
                        f"LLM node '{node.id}' config.max_tokens must be >= 1."
                    )
            node_pid = _norm_opt_id(cfg.get("llm_profile_id"))
            resolved_pid = node_pid if node_pid is not None else default_llm_profile_id
            llm_profile = (
                await self.llm_client.registry.resolve_profile("llm", resolved_pid)
                if resolved_pid is not None
                else None
            )
            resp = await self.llm_client.complete(
                messages,
                profile=llm_profile,
                temperature=temp,
                max_tokens=max_tok,
                parent_span=span,
            )
            return {
                "content": resp.content,
                "model": resp.model,
                "provider": resp.provider,
                "usage": {
                    "prompt_tokens": resp.prompt_tokens,
                    "completion_tokens": resp.completion_tokens,
                    "total_tokens": resp.total_tokens,
                    "latency_ms": resp.latency_ms,
                },
            }

        if node.type == "condition":
            target_text = _to_text(cfg.get("value")) if "value" in cfg else last_text
            if not target_text:
                target_text = input_text
            matched = False
            if "contains" in cfg and cfg["contains"] is not None:
                matched = str(cfg["contains"]).lower() in target_text.lower()
            elif "equals" in cfg and cfg["equals"] is not None:
                matched = target_text.strip() == str(cfg["equals"]).strip()
            elif "regex" in cfg and cfg["regex"] is not None:
                try:
                    matched = bool(re.search(str(cfg["regex"]), target_text))
                except re.error as exc:
                    raise ValidationError(
                        f"Condition node '{node.id}' has invalid regex {cfg['regex']!r}: {exc}"
                    ) from exc
            elif "truthy" in cfg:
                matched = bool(cfg["truthy"])
            else:
                matched = bool(target_text.strip())
            return {
                "matched": matched,
                "branch": "true" if matched else "false",
                "evaluated_text": target_text[:200],
            }

        if node.type == "output":
            if "template" in cfg and cfg["template"] is not None and cfg["template"] != "":
                return cfg["template"]
            return ctx.get("last_output")

        raise ValidationError(f"Unsupported workflow node type '{node.type}'.")

    async def start_workflow_run(
        self,
        workflow_id: str,
        *,
        run_input: Any,
        session_id: str | None = None,
        async_run: bool = False,
        default_llm_profile_id: str | None = None,
        rag_overrides: dict[str, Any] | None = None,
        parent_span: SpanHandle | None = None,
        raise_on_error: bool = False,
    ) -> dict[str, Any]:
        workflow = await self.get_workflow(workflow_id)
        clean_sid = (session_id or "").strip() or None
        if clean_sid is not None:
            await self.context_manager.get_session(clean_sid)

        clean_default_llm = _norm_opt_id(default_llm_profile_id)
        if clean_default_llm is not None:
            await self.llm_client.registry.resolve_profile("llm", clean_default_llm)

        clean_rag_overrides = dict(rag_overrides or {})
        rw_pid = _norm_opt_id(clean_rag_overrides.get("rewrite_profile_id"))
        if rw_pid is not None:
            await self.llm_client.registry.resolve_profile("llm", rw_pid)
        rr_pid = _norm_opt_id(clean_rag_overrides.get("rerank_profile_id"))
        if rr_pid is not None:
            await self.llm_client.registry.resolve_profile("rerank", rr_pid)
        if (
            clean_rag_overrides.get("fts_weight") is not None
            or clean_rag_overrides.get("vector_weight") is not None
            or clean_rag_overrides.get("alpha") is not None
        ):
            resolve_hybrid_weights(
                clean_rag_overrides.get("fts_weight"),
                clean_rag_overrides.get("vector_weight"),
                clean_rag_overrides.get("alpha"),
            )

        definition = self._validate_definition(workflow["definition"])
        topo_order = definition.validate_dag()

        run_id = str(uuid.uuid4())
        started_at = _now_iso()
        await self.db.execute(
            """
            INSERT INTO workflow_runs (
                id, workflow_id, session_id, trace_id, status, input_json,
                output_json, error_message, cancel_requested, started_at
            ) VALUES (?, ?, ?, NULL, 'pending', ?, NULL, NULL, 0, ?)
            """,
            (
                run_id,
                workflow_id,
                clean_sid,
                json.dumps(redact_obj(run_input), ensure_ascii=False),
                started_at,
            ),
        )
        self._streams[run_id] = _RunStreamState()
        self._prune_finished_streams()

        if async_run:
            task = asyncio.create_task(
                self._execute_run(
                    run_id=run_id,
                    workflow=workflow,
                    definition=definition,
                    topo_order=topo_order,
                    run_input=run_input,
                    session_id=clean_sid,
                    default_llm_profile_id=clean_default_llm,
                    rag_overrides=clean_rag_overrides,
                    parent_span=parent_span,
                    raise_on_error=False,
                ),
                name=f"wf-run-{run_id}",
            )
            self._bg_tasks[run_id] = task
            task.add_done_callback(lambda _t: self._bg_tasks.pop(run_id, None))
            return await self.get_run(run_id)

        return await self._execute_run(
            run_id=run_id,
            workflow=workflow,
            definition=definition,
            topo_order=topo_order,
            run_input=run_input,
            session_id=clean_sid,
            default_llm_profile_id=clean_default_llm,
            rag_overrides=clean_rag_overrides,
            parent_span=parent_span,
            raise_on_error=raise_on_error,
        )

    async def _execute_run(
        self,
        *,
        run_id: str,
        workflow: dict[str, Any],
        definition: WorkflowDefinition,
        topo_order: list[str],
        run_input: Any,
        session_id: str | None,
        default_llm_profile_id: str | None = None,
        rag_overrides: dict[str, Any] | None = None,
        parent_span: SpanHandle | None,
        raise_on_error: bool,
    ) -> dict[str, Any]:
        stream_state = self._streams.setdefault(run_id, _RunStreamState())
        workflow_id = workflow["id"]
        nodes_by_id = {n.id: n for n in definition.nodes}
        edges = definition.normalized_edges()

        outgoing: dict[str, list[tuple[str, str | None]]] = {nid: [] for nid in nodes_by_id}
        indegree: dict[str, int] = {nid: 0 for nid in nodes_by_id}
        for edge in edges:
            outgoing[edge.source].append((edge.target, edge.condition))
            indegree[edge.target] += 1

        if definition.entry_node_id:
            active_nodes: set[str] = {definition.entry_node_id}
        else:
            active_nodes = {nid for nid, deg in indegree.items() if deg == 0}

        start_perf = time.perf_counter()
        span_cm = (
            parent_span.child(
                f"workflow.run:{workflow['name']}",
                "workflow",
                session_id=session_id,
                workflow_run_id=run_id,
                inputs={"workflow_id": workflow_id, "input": run_input},
            )
            if parent_span is not None
            else self.tracer.start_span(
                f"workflow.run:{workflow['name']}",
                "workflow",
                session_id=session_id,
                workflow_run_id=run_id,
                inputs={"workflow_id": workflow_id, "input": run_input},
            )
        )

        ctx: dict[str, Any] = {
            "input": run_input,
            "session_id": session_id,
            "steps": {},
            "vars": {},
            "last_output": None,
        }

        async with span_cm as root_span:
            trace_id = root_span.trace_id
            await self.db.execute(
                "UPDATE workflow_runs SET status = 'running', trace_id = ? WHERE id = ?",
                (trace_id, run_id),
            )
            await self.db.execute(
                "UPDATE workflows SET last_run_status = 'running', updated_at = ? WHERE id = ?",
                (_now_iso(), workflow_id),
            )
            stream_state.publish(
                "status",
                {"run_id": run_id, "status": "running", "trace_id": trace_id},
            )

            failed_exc: AppError | None = None
            cancelled = False
            final_error: str | None = None

            for step_idx, node_id in enumerate(topo_order):
                node = nodes_by_id[node_id]

                if await self._is_cancel_requested(run_id):
                    cancelled = True
                    final_error = "Workflow run cancelled."

                if cancelled or failed_exc is not None or node_id not in active_nodes:
                    now = _now_iso()
                    step_id = str(uuid.uuid4())
                    await self.db.execute(
                        """
                        INSERT INTO workflow_step_logs (
                            id, run_id, step_index, node_id, node_name, node_type,
                            status, input_json, output_json, error_message, attempt,
                            started_at, finished_at, latency_ms
                        ) VALUES (?, ?, ?, ?, ?, ?, 'skipped', NULL, NULL, NULL, 1, ?, ?, 0.0)
                        """,
                        (
                            step_id,
                            run_id,
                            step_idx,
                            node.id,
                            node.name or node.id,
                            node.type,
                            now,
                            now,
                        ),
                    )
                    skip_log = {
                        "id": step_id,
                        "step_index": step_idx,
                        "node_id": node.id,
                        "node_name": node.name or node.id,
                        "node_type": node.type,
                        "status": "skipped",
                        "input": None,
                        "output": None,
                        "error_message": None,
                        "attempt": 1,
                        "started_at": now,
                        "finished_at": now,
                        "latency_ms": 0.0,
                    }
                    stream_state.publish("step_update", skip_log)
                    continue

                step_id = str(uuid.uuid4())
                step_started = _now_iso()
                step_input = render_template(node.config or {}, ctx)
                await self.db.execute(
                    """
                    INSERT INTO workflow_step_logs (
                        id, run_id, step_index, node_id, node_name, node_type,
                        status, input_json, attempt, started_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, 1, ?)
                    """,
                    (
                        step_id,
                        run_id,
                        step_idx,
                        node.id,
                        node.name or node.id,
                        node.type,
                        json.dumps(redact_obj(step_input), ensure_ascii=False),
                        step_started,
                    ),
                )
                stream_state.publish(
                    "step_start",
                    {
                        "step_index": step_idx,
                        "node_id": node.id,
                        "node_name": node.name or node.id,
                        "node_type": node.type,
                        "input": step_input,
                    },
                )

                raw_retries = (node.config or {}).get("retries", 0)
                step_perf = time.perf_counter()
                last_err_exc: AppError | None = None
                node_output: Any = None
                attempt_used = 1

                try:
                    if isinstance(raw_retries, bool):
                        raise TypeError("retries must not be a boolean.")
                    retries_val = 0 if raw_retries is None else int(raw_retries)
                    if retries_val < 0 or retries_val > MAX_NODE_RETRIES:
                        raise ValidationError(
                            f"Node '{node.id}' config.retries must be between 0 and "
                            f"{MAX_NODE_RETRIES}.",
                            details={"retries": retries_val, "max_retries": MAX_NODE_RETRIES},
                        )
                    max_attempts = 1 + retries_val
                except ValidationError as exc:
                    max_attempts = 0
                    last_err_exc = exc
                except (TypeError, ValueError, OverflowError):
                    max_attempts = 0
                    last_err_exc = ValidationError(
                        f"Node '{node.id}' has invalid retries value {raw_retries!r}; "
                        "expected integer."
                    )

                for attempt in range(1, max_attempts + 1):
                    if attempt > 1 and await self._is_cancel_requested(run_id):
                        cancelled = True
                        final_error = "Workflow run cancelled."
                        break
                    attempt_used = attempt
                    try:
                        node_output = await self._execute_node(
                            node,
                            ctx,
                            span=root_span,
                            default_llm_profile_id=default_llm_profile_id,
                            rag_overrides=rag_overrides,
                        )
                        last_err_exc = None
                        break
                    except AppError as exc:
                        last_err_exc = exc
                    except Exception as exc:
                        last_err_exc = BadRequestError(
                            f"Node '{node.id}' failed: {redact_text(str(exc))}"
                        )
                    if attempt < max_attempts and await self._is_cancel_requested(run_id):
                        cancelled = True
                        final_error = "Workflow run cancelled."
                        break

                step_finished = _now_iso()
                step_latency = round((time.perf_counter() - step_perf) * 1000.0, 2)

                if last_err_exc is not None or cancelled:
                    if not cancelled:
                        assert last_err_exc is not None
                        failed_exc = last_err_exc
                        final_error = last_err_exc.message
                    err_text = (
                        final_error or "Workflow run cancelled."
                        if cancelled
                        else last_err_exc.message
                    )
                    err_code = "cancelled" if cancelled else last_err_exc.code
                    err_details = {} if cancelled else last_err_exc.details
                    await self.db.execute(
                        """
                        UPDATE workflow_step_logs
                        SET status = 'failed', error_message = ?, attempt = ?,
                            finished_at = ?, latency_ms = ?
                        WHERE id = ?
                        """,
                        (
                            redact_text(err_text),
                            attempt_used,
                            step_finished,
                            step_latency,
                            step_id,
                        ),
                    )
                    fail_log = {
                        "id": step_id,
                        "step_index": step_idx,
                        "node_id": node.id,
                        "node_name": node.name or node.id,
                        "node_type": node.type,
                        "status": "failed",
                        "input": step_input,
                        "output": None,
                        "error_message": err_text,
                        "attempt": attempt_used,
                        "started_at": step_started,
                        "finished_at": step_finished,
                        "latency_ms": step_latency,
                    }
                    stream_state.publish("step_end", fail_log)
                    stream_state.publish(
                        "error",
                        {
                            "code": err_code,
                            "message": err_text,
                            "node_id": node.id,
                            "details": err_details,
                        },
                    )
                    continue

                await self.db.execute(
                    """
                    UPDATE workflow_step_logs
                    SET status = 'completed', output_json = ?, attempt = ?,
                        finished_at = ?, latency_ms = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(redact_obj(node_output), ensure_ascii=False),
                        attempt_used,
                        step_finished,
                        step_latency,
                        step_id,
                    ),
                )
                ctx["steps"][node.id] = {"output": node_output}
                ctx["last_output"] = node_output
                resolved_output_key = _norm_opt_id(
                    node.output_key or (node.config or {}).get("output_key")
                )
                if resolved_output_key:
                    ctx["vars"][resolved_output_key] = node_output

                if node.type == "condition" and isinstance(node_output, dict):
                    chosen = str(node_output.get("branch") or "false").lower()
                    for tgt, edge_cond in outgoing[node.id]:
                        if edge_cond is None or edge_cond.lower() == chosen:
                            active_nodes.add(tgt)
                else:
                    for tgt, _edge_cond in outgoing[node.id]:
                        active_nodes.add(tgt)

                ok_log = {
                    "id": step_id,
                    "step_index": step_idx,
                    "node_id": node.id,
                    "node_name": node.name or node.id,
                    "node_type": node.type,
                    "status": "completed",
                    "input": step_input,
                    "output": node_output,
                    "error_message": None,
                    "attempt": attempt_used,
                    "started_at": step_started,
                    "finished_at": step_finished,
                    "latency_ms": step_latency,
                }
                stream_state.publish("step_end", ok_log)

            finished_at = _now_iso()
            total_latency = round((time.perf_counter() - start_perf) * 1000.0, 2)
            if cancelled:
                final_status = "cancelled"
                root_span.set_error(final_error or "Cancelled")
            elif failed_exc is not None:
                final_status = "failed"
                root_span.set_error(final_error or "Workflow failed")
            else:
                final_status = "completed"
                root_span.set_outputs({"final_output": ctx["last_output"]})

            await self.db.execute(
                """
                UPDATE workflow_runs
                SET status = ?, output_json = ?, error_message = ?,
                    finished_at = ?, latency_ms = ?
                WHERE id = ?
                """,
                (
                    final_status,
                    json.dumps(redact_obj(ctx["last_output"]), ensure_ascii=False)
                    if final_status == "completed"
                    else None,
                    redact_text(final_error) if final_error else None,
                    finished_at,
                    total_latency,
                    run_id,
                ),
            )
            await self.db.execute(
                "UPDATE workflows SET last_run_status = ?, updated_at = ? WHERE id = ?",
                (final_status, finished_at, workflow_id),
            )

            run_result = await self.get_run(run_id)
            stream_state.publish(
                "status",
                {"run_id": run_id, "status": final_status, "trace_id": trace_id},
            )
            stream_state.publish("done", run_result)
            stream_state.finish()
            self._prune_finished_streams()

            if failed_exc is not None and raise_on_error:
                raise failed_exc
            return run_result

    async def stream_run_events(self, run_id: str) -> AsyncIterator[str]:
        """Yield SSE chunks for either a live run or an already-finished run."""
        run = await self.get_run(run_id)
        stream_state = self._streams.get(run_id)

        if stream_state is None or (
            stream_state.finished and run["status"] in ("completed", "failed", "cancelled")
        ):
            # Replay deterministically from persisted SQLite logs
            yield _format_sse(
                "status",
                {"run_id": run_id, "status": run["status"], "trace_id": run["trace_id"]},
            )
            for step in run["step_logs"]:
                if step["status"] == "skipped":
                    yield _format_sse("step_update", step)
                else:
                    yield _format_sse(
                        "step_start",
                        {
                            "step_index": step["step_index"],
                            "node_id": step["node_id"],
                            "node_name": step["node_name"],
                            "node_type": step["node_type"],
                            "input": step["input"],
                        },
                    )
                    yield _format_sse("step_end", step)
            if run["status"] == "failed" and run["error_message"]:
                yield _format_sse(
                    "error",
                    {"code": "workflow_failed", "message": run["error_message"]},
                )
            yield _format_sse("done", run)
            return

        queue: asyncio.Queue[tuple[str, Any] | None] = asyncio.Queue()
        stream_state.subscribers.add(queue)
        try:
            for evt_name, evt_data in list(stream_state.history):
                yield _format_sse(evt_name, evt_data)
                if evt_name == "done":
                    return
            if stream_state.finished:
                return
            while True:
                item = await queue.get()
                if item is None:
                    break
                evt_name, evt_data = item
                yield _format_sse(evt_name, evt_data)
                if evt_name == "done":
                    break
        finally:
            stream_state.subscribers.discard(queue)
            with suppress(Exception):
                self._prune_finished_streams()
