"""Persistent MCP Server registry & Windows-safe async ClientSession lifecycle manager."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from contextlib import AsyncExitStack, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx2
from mcp.client.session import ClientSession
from mcp.client.sse import sse_client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import BlobResourceContents, TextContent, TextResourceContents

from app.core.config import BACKEND_ROOT
from app.core.errors import (
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    ValidationError,
)
from app.core.logging import (
    _is_secret_key_name,
    is_masked_or_empty,
    is_secret_value,
    mask_secret,
    redact_text,
)
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.registry import should_bypass_proxy
from app.storage.db import DatabaseManager

_ALLOWED_TRANSPORTS = frozenset({"stdio", "sse", "streamable_http"})


def _is_mcp_secret_key(key: str) -> bool:
    lowered = key.lower().strip()
    if _is_secret_key_name(lowered):
        return True
    if lowered in {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "x-auth-token",
    }:
        return True
    return lowered.endswith(
        (
            "_token",
            "-token",
            "_key",
            "-key",
            "_secret",
            "-secret",
            "_password",
            "-password",
        )
    )


def _mask_kv_map(mapping: dict[str, Any]) -> dict[str, str]:
    masked: dict[str, str] = {}
    for raw_k, raw_v in mapping.items():
        k = str(raw_k)
        v = str(raw_v)
        if _is_mcp_secret_key(k) or is_secret_value(v):
            masked[k] = mask_secret(v)
        else:
            masked[k] = v
    return masked


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _validate_http_url(url: str | None) -> str:
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationError(
            "MCP HTTP/SSE transport requires a valid http:// or https:// url.",
            details={"url": clean},
        )
    return clean


@dataclass
class _ActiveMcpConnection:
    server_id: str
    session: ClientSession
    stop_event: asyncio.Event
    task: asyncio.Task[None]


class MCPClientManager:
    """Manages SQLite MCP server definitions and live ClientSession tasks."""

    def __init__(self, db: DatabaseManager, tracer: ObservabilityService) -> None:
        self.db = db
        self.tracer = tracer
        self._connections: dict[str, _ActiveMcpConnection] = {}
        self._lock = asyncio.Lock()

    async def seed_defaults(self) -> None:
        """Seed the built-in demo stdio MCP server idempotently when table is empty."""
        row = await self.db.fetchone("SELECT COUNT(*) AS cnt FROM mcp_servers")
        if row is not None and int(row["cnt"]) > 0:
            return
        now = _now_iso()
        await self.db.execute(
            """
            INSERT OR IGNORE INTO mcp_servers (
                id, name, transport, command, args_json, env_json, url, headers_json,
                is_builtin_demo, enabled, last_status, last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 'disconnected', NULL, ?, ?)
            """,
            (
                "mcp-demo-stdio",
                "Built-in Demo MCP (stdio)",
                "stdio",
                sys.executable,
                json.dumps(["-m", "app.tools.demo_mcp_server"]),
                "{}",
                None,
                "{}",
                now,
                now,
            ),
        )

    @staticmethod
    def _row_to_dict(
        row: Any,
        *,
        active_connected: bool = False,
        mask_secrets: bool = True,
    ) -> dict[str, Any]:
        status_val = "connected" if active_connected else str(row["last_status"])
        raw_env = json.loads(row["env_json"] or "{}")
        raw_headers = json.loads(row["headers_json"] or "{}")
        env = (
            _mask_kv_map(raw_env)
            if mask_secrets
            else {str(k): str(v) for k, v in raw_env.items()}
        )
        headers = (
            _mask_kv_map(raw_headers)
            if mask_secrets
            else {str(k): str(v) for k, v in raw_headers.items()}
        )
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "transport": str(row["transport"]),
            "command": row["command"],
            "args": json.loads(row["args_json"] or "[]"),
            "env": env,
            "url": row["url"],
            "headers": headers,
            "is_builtin_demo": bool(row["is_builtin_demo"]),
            "enabled": bool(row["enabled"]),
            "status": status_val,
            "last_status": status_val,
            "last_error": row["last_error"],
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def _is_live(self, server_id: str) -> bool:
        conn = self._connections.get(server_id)
        return conn is not None and not conn.task.done()

    def connected_count(self) -> int:
        return sum(1 for conn in self._connections.values() if not conn.task.done())

    async def list_servers(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM mcp_servers ORDER BY is_builtin_demo DESC, created_at ASC"
        )
        return [
            self._row_to_dict(r, active_connected=self._is_live(str(r["id"])), mask_secrets=True)
            for r in rows
        ]

    async def get_server(self, server_id: str, *, mask_secrets: bool = True) -> dict[str, Any]:
        row = await self.db.fetchone("SELECT * FROM mcp_servers WHERE id = ?", (server_id,))
        if row is None:
            raise NotFoundError(f"MCP server '{server_id}' not found.")
        return self._row_to_dict(
            row,
            active_connected=self._is_live(server_id),
            mask_secrets=mask_secrets,
        )

    @staticmethod
    def _validate_server_fields(
        *,
        name: str,
        transport: str,
        command: str | None,
        url: str | None,
    ) -> tuple[str, str | None, str | None]:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValidationError("MCP server name must not be empty.")
        if transport not in _ALLOWED_TRANSPORTS:
            raise ValidationError(
                f"Unsupported MCP transport '{transport}'.",
                details={"allowed": sorted(_ALLOWED_TRANSPORTS)},
            )
        clean_cmd = (command or "").strip() or None
        clean_url = (url or "").strip() or None
        if transport == "stdio":
            if not clean_cmd:
                raise ValidationError("MCP stdio transport requires a non-empty command.")
            return clean_name, clean_cmd, None
        valid_url = _validate_http_url(clean_url)
        return clean_name, None, valid_url

    async def create_server(self, payload: dict[str, Any]) -> dict[str, Any]:
        transport = str(payload.get("transport") or "").strip()
        clean_name, clean_cmd, clean_url = self._validate_server_fields(
            name=str(payload.get("name") or ""),
            transport=transport,
            command=payload.get("command"),
            url=payload.get("url"),
        )
        existing = await self.db.fetchone(
            "SELECT id FROM mcp_servers WHERE name = ?",
            (clean_name,),
        )
        if existing is not None:
            raise ConflictError(f"MCP server named '{clean_name}' already exists.")

        raw_id = str(payload.get("id") or "").strip()
        server_id = raw_id or str(uuid.uuid4())
        if raw_id:
            dup_id = await self.db.fetchone(
                "SELECT id FROM mcp_servers WHERE id = ?",
                (server_id,),
            )
            if dup_id is not None:
                raise ConflictError(f"MCP server id '{server_id}' already exists.")
        args = [str(a) for a in (payload.get("args") or [])]
        env = {str(k): str(v) for k, v in (payload.get("env") or {}).items()}
        headers = {str(k): str(v) for k, v in (payload.get("headers") or {}).items()}
        enabled = 1 if payload.get("enabled", True) else 0
        now = _now_iso()

        await self.db.execute(
            """
            INSERT INTO mcp_servers (
                id, name, transport, command, args_json, env_json, url, headers_json,
                is_builtin_demo, enabled, last_status, last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'disconnected', NULL, ?, ?)
            """,
            (
                server_id,
                clean_name,
                transport,
                clean_cmd,
                json.dumps(args, ensure_ascii=False),
                json.dumps(env, ensure_ascii=False),
                clean_url,
                json.dumps(headers, ensure_ascii=False),
                enabled,
                now,
                now,
            ),
        )
        return await self.get_server(server_id)

    async def update_server(self, server_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        existing = await self.get_server(server_id, mask_secrets=False)
        transport = str(payload.get("transport") or existing["transport"]).strip()
        raw_name = (
            payload["name"]
            if "name" in payload and payload["name"] is not None
            else existing["name"]
        )
        raw_cmd = payload["command"] if "command" in payload else existing["command"]
        raw_url = payload["url"] if "url" in payload else existing["url"]

        clean_name, clean_cmd, clean_url = self._validate_server_fields(
            name=str(raw_name),
            transport=transport,
            command=raw_cmd,
            url=raw_url,
        )
        dup = await self.db.fetchone(
            "SELECT id FROM mcp_servers WHERE name = ? AND id != ?",
            (clean_name, server_id),
        )
        if dup is not None:
            raise ConflictError(f"MCP server named '{clean_name}' already exists.")

        args = (
            [str(a) for a in (payload.get("args") or [])]
            if "args" in payload and payload["args"] is not None
            else existing["args"]
        )
        if "env" in payload and payload["env"] is not None:
            existing_env = existing["env"]
            env = {
                str(k): (
                    existing_env[str(k)]
                    if str(k) in existing_env and is_masked_or_empty(str(v))
                    else str(v)
                )
                for k, v in (payload.get("env") or {}).items()
            }
        else:
            env = existing["env"]
        if "headers" in payload and payload["headers"] is not None:
            existing_headers = existing["headers"]
            headers = {
                str(k): (
                    existing_headers[str(k)]
                    if str(k) in existing_headers and is_masked_or_empty(str(v))
                    else str(v)
                )
                for k, v in (payload.get("headers") or {}).items()
            }
        else:
            headers = existing["headers"]
        raw_enabled = (
            payload.get("enabled")
            if "enabled" in payload and payload["enabled"] is not None
            else existing["enabled"]
        )
        enabled = 1 if bool(raw_enabled) else 0

        if self._is_live(server_id):
            await self.disconnect(server_id)

        now = _now_iso()
        await self.db.execute(
            """
            UPDATE mcp_servers
            SET name = ?, transport = ?, command = ?, args_json = ?, env_json = ?,
                url = ?, headers_json = ?, enabled = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                clean_name,
                transport,
                clean_cmd,
                json.dumps(args, ensure_ascii=False),
                json.dumps(env, ensure_ascii=False),
                clean_url,
                json.dumps(headers, ensure_ascii=False),
                enabled,
                now,
                server_id,
            ),
        )
        return await self.get_server(server_id)

    async def delete_server(self, server_id: str) -> dict[str, Any]:
        await self.get_server(server_id)
        if self._is_live(server_id):
            await self.disconnect(server_id)
        await self.db.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
        return {"deleted": True, "id": server_id}

    async def _set_status(
        self,
        server_id: str,
        status: str,
        error_msg: str | None = None,
    ) -> None:
        safe_err = redact_text(error_msg) if error_msg else None
        await self.db.execute(
            """
            UPDATE mcp_servers
            SET last_status = ?, last_error = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, safe_err, _now_iso(), server_id),
        )

    @staticmethod
    async def _connection_loop(
        server: dict[str, Any],
        ready_future: asyncio.Future[ClientSession],
        stop_event: asyncio.Event,
    ) -> None:
        """Own the AsyncExitStack inside a dedicated Task so enter/exit stay on one Task."""
        transport = str(server["transport"])
        errlog_file: Any = None
        try:
            async with AsyncExitStack() as stack:
                if transport == "stdio":
                    env = os.environ.copy()
                    env.update({str(k): str(v) for k, v in (server.get("env") or {}).items()})
                    env.setdefault("PYTHONIOENCODING", "utf-8")
                    env.setdefault("PYTHONUTF8", "1")
                    errlog_file = stack.enter_context(
                        tempfile.TemporaryFile(  # noqa: SIM115
                            mode="w+",
                            encoding="utf-8",
                            errors="replace",
                        )
                    )
                    params = StdioServerParameters(
                        command=str(server["command"]),
                        args=[str(a) for a in (server.get("args") or [])],
                        env=env,
                        cwd=str(BACKEND_ROOT),
                        encoding="utf-8",
                        encoding_error_handler="replace",
                    )
                    read_stream, write_stream = await stack.enter_async_context(
                        stdio_client(params, errlog=errlog_file)
                    )
                elif transport == "streamable_http":
                    url = str(server["url"])
                    headers = {str(k): str(v) for k, v in (server.get("headers") or {}).items()}
                    bypass = should_bypass_proxy(url)
                    http_client = await stack.enter_async_context(
                        httpx2.AsyncClient(
                            timeout=httpx2.Timeout(30.0, read=300.0),
                            headers=headers or None,
                            trust_env=not bypass,
                        )
                    )
                    read_stream, write_stream = await stack.enter_async_context(
                        streamable_http_client(url, http_client=http_client)
                    )
                elif transport == "sse":
                    url = str(server["url"])
                    headers = {str(k): str(v) for k, v in (server.get("headers") or {}).items()}
                    bypass = should_bypass_proxy(url)

                    def _httpx_factory(
                        headers: dict[str, str] | None = None,
                        timeout: httpx2.Timeout | None = None,
                        auth: httpx2.Auth | None = None,
                    ) -> httpx2.AsyncClient:
                        merged = dict(server.get("headers") or {})
                        if headers:
                            merged.update(headers)
                        return httpx2.AsyncClient(
                            headers=merged or None,
                            timeout=timeout or httpx2.Timeout(30.0, read=300.0),
                            auth=auth,
                            trust_env=not bypass,
                        )

                    read_stream, write_stream = await stack.enter_async_context(
                        sse_client(
                            url,
                            headers=headers or None,
                            timeout=15.0,
                            sse_read_timeout=300.0,
                            httpx_client_factory=_httpx_factory,
                        )
                    )
                else:
                    raise ValidationError(f"Unsupported MCP transport '{transport}'.")

                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
                await asyncio.wait_for(session.initialize(), timeout=15.0)
                if not ready_future.done():
                    ready_future.set_result(session)
                await stop_event.wait()
        except Exception as exc:
            err_detail = str(exc) or type(exc).__name__
            if errlog_file is not None:
                with suppress(Exception):
                    errlog_file.seek(0)
                    stderr_tail = errlog_file.read().strip()
                    if stderr_tail:
                        err_detail = f"{err_detail} ({stderr_tail[-400:]})"
            if not ready_future.done():
                ready_future.set_exception(RuntimeError(err_detail))

    async def connect(self, server_id: str) -> dict[str, Any]:
        async with self._lock:
            server = await self.get_server(server_id, mask_secrets=False)
            if self._is_live(server_id):
                await self._set_status(server_id, "connected", None)
                return await self.get_server(server_id)

            # Clean up stale done task if present
            stale = self._connections.pop(server_id, None)
            if stale is not None:
                stale.stop_event.set()
                with suppress(Exception):
                    await stale.task

            loop = asyncio.get_running_loop()
            ready_future: asyncio.Future[ClientSession] = loop.create_future()
            stop_event = asyncio.Event()
            task = asyncio.create_task(
                self._connection_loop(server, ready_future, stop_event),
                name=f"mcp-conn-{server_id}",
            )
            try:
                session = await asyncio.wait_for(ready_future, timeout=20.0)
            except Exception as exc:
                stop_event.set()
                with suppress(Exception):
                    await asyncio.wait_for(task, timeout=3.0)
                if not task.done():
                    task.cancel()
                    with suppress(BaseException):
                        await task
                err_msg = redact_text(str(exc) or type(exc).__name__)
                await self._set_status(server_id, "error", err_msg)
                raise ExternalServiceError(
                    f"Failed to connect to MCP server '{server['name']}': {err_msg}",
                    details={"server_id": server_id, "transport": server["transport"]},
                ) from exc

            self._connections[server_id] = _ActiveMcpConnection(
                server_id=server_id,
                session=session,
                stop_event=stop_event,
                task=task,
            )
            await self._set_status(server_id, "connected", None)
            return await self.get_server(server_id)

    async def disconnect(self, server_id: str) -> dict[str, Any]:
        async with self._lock:
            await self.get_server(server_id)
            conn = self._connections.pop(server_id, None)
            if conn is not None:
                conn.stop_event.set()
                try:
                    await asyncio.wait_for(conn.task, timeout=5.0)
                except (TimeoutError, asyncio.CancelledError):
                    conn.task.cancel()
                    with suppress(BaseException):
                        await conn.task
            await self._set_status(server_id, "disconnected", None)
            return await self.get_server(server_id)

    async def close_all(self) -> None:
        """Close all live MCP client connections cleanly during app shutdown."""
        async with self._lock:
            conns = list(self._connections.values())
            self._connections.clear()
            for conn in conns:
                conn.stop_event.set()
            for conn in conns:
                try:
                    await asyncio.wait_for(conn.task, timeout=5.0)
                except (TimeoutError, asyncio.CancelledError):
                    conn.task.cancel()
                    with suppress(BaseException):
                        await conn.task
                with suppress(Exception):
                    await self._set_status(conn.server_id, "disconnected", None)

    async def _require_session(self, server_id: str) -> tuple[dict[str, Any], ClientSession]:
        server = await self.get_server(server_id)
        conn = self._connections.get(server_id)
        if conn is None or conn.task.done():
            if conn is not None and conn.task.done():
                self._connections.pop(server_id, None)
                await self._set_status(server_id, "disconnected", "MCP session closed.")
            raise ConflictError(
                f"MCP server '{server['name']}' is not connected.",
                details={"server_id": server_id, "status": "disconnected"},
            )
        return server, conn.session

    async def list_tools(self, server_id: str) -> list[dict[str, Any]]:
        _server, session = await self._require_session(server_id)
        try:
            res = await asyncio.wait_for(session.list_tools(), timeout=15.0)
        except Exception as exc:
            raise ExternalServiceError(
                f"Failed to list MCP tools: {redact_text(str(exc))}",
                details={"server_id": server_id},
            ) from exc
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": dict(t.input_schema or {}),
            }
            for t in res.tools
        ]

    async def list_resources(self, server_id: str) -> list[dict[str, Any]]:
        _server, session = await self._require_session(server_id)
        try:
            res = await asyncio.wait_for(session.list_resources(), timeout=15.0)
        except Exception as exc:
            raise ExternalServiceError(
                f"Failed to list MCP resources: {redact_text(str(exc))}",
                details={"server_id": server_id},
            ) from exc
        return [
            {
                "uri": str(r.uri),
                "name": r.name,
                "description": r.description,
                "mime_type": r.mime_type,
            }
            for r in res.resources
        ]

    @staticmethod
    def _normalize_tool_result(res: Any) -> Any:
        if getattr(res, "structured_content", None) is not None:
            return res.structured_content
        texts: list[Any] = []
        for item in getattr(res, "content", []) or []:
            if isinstance(item, TextContent):
                raw_text = item.text
                try:
                    texts.append(json.loads(raw_text))
                except json.JSONDecodeError:
                    texts.append(raw_text)
            elif hasattr(item, "model_dump"):
                texts.append(item.model_dump())
            else:
                texts.append(str(item))
        if len(texts) == 1:
            return texts[0]
        return texts

    async def call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        server, session = await self._require_session(server_id)
        clean_tool = (tool_name or "").strip()
        if not clean_tool:
            raise ValidationError("tool_name must not be empty.")
        args = arguments if arguments is not None else {}

        span_inputs = {
            "server_id": server_id,
            "server_name": server["name"],
            "tool_name": clean_tool,
            "arguments": args,
        }
        span_cm = (
            parent_span.child(
                f"mcp.{clean_tool}",
                "mcp",
                provider=server["transport"],
                model=server["name"],
                session_id=session_id,
                inputs=span_inputs,
            )
            if parent_span is not None
            else self.tracer.start_span(
                f"mcp.{clean_tool}",
                "mcp",
                provider=server["transport"],
                model=server["name"],
                session_id=session_id,
                inputs=span_inputs,
            )
        )

        start_perf = time.perf_counter()
        async with span_cm as span:
            try:
                res = await asyncio.wait_for(
                    session.call_tool(clean_tool, arguments=args),
                    timeout=30.0,
                )
            except MCPError as exc:
                raise ExternalServiceError(
                    f"MCP tool '{clean_tool}' failed: {redact_text(str(exc))}",
                    details={"server_id": server_id, "tool_name": clean_tool},
                ) from exc
            except Exception as exc:
                raise ExternalServiceError(
                    f"MCP call '{clean_tool}' transport error: {redact_text(str(exc))}",
                    details={"server_id": server_id, "tool_name": clean_tool},
                ) from exc

            normalized = self._normalize_tool_result(res)
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            is_err = bool(getattr(res, "is_error", False))
            if is_err:
                span.set_error(str(normalized))
            else:
                span.set_outputs({"result": normalized, "is_error": is_err})
            return {
                "result": normalized,
                "latency_ms": latency_ms,
                "is_error": is_err,
            }

    async def read_resource(self, server_id: str, uri: str) -> dict[str, Any]:
        _server, session = await self._require_session(server_id)
        clean_uri = (uri or "").strip()
        if not clean_uri:
            raise ValidationError("Resource uri must not be empty.")
        try:
            res = await asyncio.wait_for(session.read_resource(clean_uri), timeout=15.0)
        except MCPError as exc:
            msg = str(exc)
            lowered = msg.lower()
            if "not found" in lowered or "unknown resource" in lowered:
                raise NotFoundError(
                    f"MCP resource '{clean_uri}' not found: {redact_text(msg)}",
                    details={"server_id": server_id, "uri": clean_uri},
                ) from exc
            raise ExternalServiceError(
                f"MCP read_resource failed: {redact_text(msg)}",
                details={"server_id": server_id, "uri": clean_uri},
            ) from exc
        except Exception as exc:
            raise ExternalServiceError(
                f"MCP read_resource transport error: {redact_text(str(exc))}",
                details={"server_id": server_id, "uri": clean_uri},
            ) from exc

        contents_out: list[Any] = []
        mime_type: str | None = None
        for item in getattr(res, "contents", []) or []:
            if isinstance(item, TextResourceContents):
                mime_type = mime_type or item.mime_type
                try:
                    contents_out.append(json.loads(item.text))
                except json.JSONDecodeError:
                    contents_out.append(item.text)
            elif isinstance(item, BlobResourceContents):
                mime_type = mime_type or item.mime_type
                contents_out.append({"blob": item.blob, "mime_type": item.mime_type})
            elif hasattr(item, "model_dump"):
                contents_out.append(item.model_dump())
            else:
                contents_out.append(str(item))

        final_contents: Any = contents_out[0] if len(contents_out) == 1 else contents_out
        return {
            "uri": clean_uri,
            "contents": final_contents,
            "mime_type": mime_type,
        }
