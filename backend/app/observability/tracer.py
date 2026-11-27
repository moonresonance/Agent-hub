"""Observability tracer: always-on SQLite telemetry + optional standalone LangSmith RunTree."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Any

import anyio
import requests
from langsmith import Client, RunTree
from urllib3.util.retry import Retry

from app.core.logging import redact_obj, redact_text, scrub_error_text
from app.storage.db import DatabaseManager
from app.storage.repositories import LangSmithConfigRepository, ObservabilityRepository

logger = logging.getLogger(__name__)

_LANGSMITH_RUN_TYPE_MAP: dict[str, str] = {
    "chain": "chain",
    "workflow": "chain",
    "intent": "chain",
    "context": "chain",
    "query_rewrite": "chain",
    "wiki": "retriever",
    "rerank": "retriever",
    "ocr": "tool",
    "tool": "tool",
    "mcp": "tool",
    "llm": "llm",
    "embedding": "embedding",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def default_langsmith_client_factory(
    endpoint: str,
    api_key: str,
    on_error: Callable[[Exception], None],
) -> Client:
    """Create a standalone langsmith.Client with bounded timeouts and loopback proxy bypass."""
    session = requests.Session()
    if endpoint.startswith(("http://127.0.0.1", "http://localhost")):
        session.trust_env = False
    return Client(
        api_url=endpoint,
        api_key=api_key,
        timeout_ms=(1500, 3000),
        retry_config=Retry(total=0, connect=0, read=0, status=0),
        auto_batch_tracing=True,
        session=session,
        tracing_error_callback=on_error,
    )


class SpanHandle:
    """Active observability span handle passed into async with blocks."""

    def __init__(
        self,
        service: ObservabilityService,
        *,
        run_id: str,
        trace_id: str,
        parent_run_id: str | None,
        run_type: str,
        provider: str | None,
        model: str | None,
        ls_run: RunTree | None,
    ) -> None:
        self._service = service
        self.run_id = run_id
        self.trace_id = trace_id
        self.parent_run_id = parent_run_id
        self.run_type = run_type
        self.provider = provider
        self.model = model
        self._ls_run = ls_run
        self.outputs: dict[str, Any] = {}
        self.prompt_tokens: int = 0
        self.completion_tokens: int = 0
        self.total_tokens: int = 0
        self.error_message: str | None = None
        self.metadata: dict[str, Any] = {}

    def set_outputs(self, outputs: dict[str, Any]) -> None:
        self.outputs = dict(outputs)

    def set_usage(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> None:
        self.prompt_tokens = max(0, int(prompt_tokens))
        self.completion_tokens = max(0, int(completion_tokens))
        self.total_tokens = (
            max(0, int(total_tokens))
            if total_tokens is not None
            else self.prompt_tokens + self.completion_tokens
        )
        if provider is not None:
            self.provider = provider
        if model is not None:
            self.model = model

    def set_error(self, error: str) -> None:
        self.error_message = redact_text(str(error))

    def set_metadata(self, metadata: dict[str, Any]) -> None:
        self.metadata.update(metadata)

    def child(
        self,
        name: str,
        run_type: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        session_id: str | None = None,
        workflow_run_id: str | None = None,
        inputs: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Any:
        """Create a child span sharing this span's trace_id and parent_run_id."""
        return self._service.start_span(
            name=name,
            run_type=run_type,
            trace_id=self.trace_id,
            parent_run_id=self.run_id,
            provider=provider,
            model=model,
            session_id=session_id,
            workflow_run_id=workflow_run_id,
            inputs=inputs,
            metadata=metadata,
            parent_ls_run=self._ls_run,
        )


class ObservabilityService:
    """Records trace spans and usage events in SQLite, with optional LangSmith mirroring."""

    def __init__(
        self,
        db: DatabaseManager,
        langsmith_client_factory: Callable[
            [str, str, Callable[[Exception], None]], Any
        ]
        | None = None,
    ) -> None:
        self.db = db
        self._obs_repo = ObservabilityRepository(db)
        self._ls_repo = LangSmithConfigRepository(db)
        self._client_factory = langsmith_client_factory or default_langsmith_client_factory
        self._cached_client_key: tuple[str, str] | None = None
        self._cached_client: Any = None
        self._client_gen: int = 0
        self._async_ls_error: str | None = None
        self._bg_flush_tasks: set[asyncio.Task[Any]] = set()

    def invalidate_client(self) -> None:
        """Clear cached LangSmith client after configuration changes."""
        self._client_gen += 1
        self._cached_client_key = None
        self._cached_client = None
        self._async_ls_error = None
        for task in list(self._bg_flush_tasks):
            task.cancel()
        self._bg_flush_tasks.clear()

    async def shutdown(self) -> None:
        """Cancel and await any pending background LangSmith reconciliation tasks."""
        tasks = list(self._bg_flush_tasks)
        self._bg_flush_tasks.clear()
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(BaseException):
                await task

    def consume_async_error(self) -> str | None:
        """Return and clear any asynchronous batch-worker LangSmith error."""
        err = self._async_ls_error
        self._async_ls_error = None
        return err

    def _on_langsmith_error(self, exc: Exception, *, api_key: str = "") -> None:
        resolved_key = api_key or (
            self._cached_client_key[1] if self._cached_client_key else ""
        )
        safe_msg = scrub_error_text(str(exc), api_key=resolved_key)
        self._async_ls_error = safe_msg
        logger.warning("LangSmith background tracing error (degraded): %s", safe_msg)

    def _get_client(self, endpoint: str, api_key: str) -> Any:
        key = (endpoint, api_key)
        if self._cached_client is not None and self._cached_client_key == key:
            return self._cached_client
        gen = self._client_gen

        def _on_error(exc: Exception) -> None:
            if gen != self._client_gen:
                return
            self._on_langsmith_error(exc, api_key=api_key)

        client = self._client_factory(endpoint, api_key, _on_error)
        self._cached_client = client
        self._cached_client_key = key
        return client

    @staticmethod
    def _is_client_queue_drained(client: Any) -> bool:
        queue = getattr(client, "tracing_queue", None)
        unfinished = int(getattr(queue, "unfinished_tasks", 0)) if queue is not None else 0
        buf = getattr(client, "_run_ops_buffer", None)
        buf_len = len(buf) if buf is not None else 0
        return unfinished == 0 and buf_len == 0

    async def _flush_client_bounded(
        self,
        client: Any,
        timeout_s: float | None,
        expected_gen: int | None = None,
        api_key: str = "",
    ) -> None:
        flush_fn = getattr(client, "flush", None)
        if not callable(flush_fn):
            return
        try:
            if timeout_s is None:
                await asyncio.to_thread(flush_fn)
            else:
                try:
                    await asyncio.to_thread(flush_fn, timeout_s)
                except TypeError:
                    await asyncio.to_thread(flush_fn)
        except Exception as exc:
            if expected_gen is None or expected_gen == self._client_gen:
                resolved_key = api_key or (
                    self._cached_client_key[1] if self._cached_client_key else ""
                )
                self._async_ls_error = scrub_error_text(str(exc), api_key=resolved_key)

    def _schedule_bg_reconcile(
        self,
        client: Any,
        trace_id: str,
        expected_gen: int,
        api_key: str = "",
    ) -> None:
        async def _worker() -> None:
            await self._flush_client_bounded(
                client, 6.0, expected_gen=expected_gen, api_key=api_key
            )
            if expected_gen != self._client_gen:
                return
            await self.reconcile_async_status(
                trace_id=trace_id,
                client=client,
                expected_gen=expected_gen,
            )

        task = asyncio.create_task(_worker(), name=f"ls-reconcile-{trace_id[:8]}")
        self._bg_flush_tasks.add(task)
        task.add_done_callback(self._bg_flush_tasks.discard)

    async def reconcile_async_status(
        self,
        *,
        trace_id: str | None = None,
        client: Any = None,
        expected_gen: int | None = None,
    ) -> str | None:
        """Apply any captured async LangSmith error or drained batch state to SQLite."""
        if expected_gen is not None and expected_gen != self._client_gen:
            return None
        err = self.consume_async_error()
        if err:
            await self._ls_repo.update_status("degraded", err)
            await self._obs_repo.reconcile_pending_traces("degraded", err)
            return err
        if client is not None and self._is_client_queue_drained(client):
            err_after = self.consume_async_error()
            if err_after:
                await self._ls_repo.update_status("degraded", err_after)
                await self._obs_repo.reconcile_pending_traces("degraded", err_after)
                return err_after
            if trace_id:
                has_deg, deg_err = await self._obs_repo.get_trace_degraded_error(trace_id)
                if has_deg:
                    await self._obs_repo.update_trace_sync_status(trace_id, "degraded", deg_err)
                    await self._ls_repo.update_status("degraded", deg_err)
                    return deg_err
            ls_cfg = await self._ls_repo.get_config()
            if ls_cfg and ls_cfg["enabled"] and ls_cfg["api_key"]:
                if trace_id:
                    await self._obs_repo.update_trace_sync_status(trace_id, "synced", None)
                    await self._ls_repo.update_status("synced", None)
                else:
                    updated_pending = await self._obs_repo.reconcile_pending_traces("synced", None)
                    if updated_pending > 0 or ls_cfg.get("last_status") != "degraded":
                        await self._ls_repo.update_status("synced", None)
        return None

    @staticmethod
    def _create_run_tree(
        *,
        run_id: str,
        trace_id: str,
        name: str,
        run_type: str,
        project: str,
        inputs: dict[str, Any],
        metadata: dict[str, Any],
        client: Any,
        parent_ls_run: RunTree | None,
    ) -> RunTree:
        ls_run_type = _LANGSMITH_RUN_TYPE_MAP.get(run_type, "chain")
        safe_inputs = redact_obj(inputs)
        safe_meta = redact_obj(metadata)
        if parent_ls_run is not None:
            child = parent_ls_run.create_child(
                name=name,
                run_type=ls_run_type,
                run_id=uuid.UUID(run_id),
                inputs=safe_inputs,
                extra={"metadata": safe_meta},
            )
            return child
        return RunTree(
            id=uuid.UUID(run_id),
            trace_id=uuid.UUID(trace_id),
            name=name,
            run_type=ls_run_type,
            inputs=safe_inputs,
            project_name=project,
            extra={"metadata": safe_meta},
            client=client,
        )

    @asynccontextmanager
    async def start_span(
        self,
        name: str,
        run_type: str,
        *,
        trace_id: str | None = None,
        parent_run_id: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        session_id: str | None = None,
        workflow_run_id: str | None = None,
        inputs: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        parent_ls_run: RunTree | None = None,
    ) -> AsyncIterator[SpanHandle]:
        """Context manager recording a span in SQLite and optionally forwarding to LangSmith."""
        run_id = str(uuid.uuid4())
        resolved_trace_id = trace_id or run_id
        started_at = _now_iso()
        start_perf = time.perf_counter()
        safe_inputs = redact_obj(inputs or {})
        safe_meta = redact_obj(metadata or {})

        ls_cfg = await self._ls_repo.get_config()
        local_recording = True if ls_cfg is None else bool(ls_cfg["local_recording"])
        ls_enabled = bool(ls_cfg and ls_cfg["enabled"] and ls_cfg["api_key"])
        ls_api_key = str(ls_cfg["api_key"]) if (ls_enabled and ls_cfg is not None) else ""

        ls_run: RunTree | None = None
        ls_sync_status = "pending" if ls_enabled else "disabled"
        ls_run_id: str | None = None
        ls_url: str | None = None
        ls_error: str | None = None
        span_client: Any = None
        span_gen: int = self._client_gen

        if ls_enabled and ls_cfg is not None:
            try:
                span_client = self._get_client(ls_cfg["endpoint"], ls_api_key)
                span_gen = self._client_gen
                ls_meta = {**safe_meta}
                if provider:
                    ls_meta["ls_provider"] = provider
                if model:
                    ls_meta["ls_model_name"] = model
                ls_run = self._create_run_tree(
                    run_id=run_id,
                    trace_id=resolved_trace_id,
                    name=name,
                    run_type=run_type,
                    project=ls_cfg["project"],
                    inputs=safe_inputs,
                    metadata=ls_meta,
                    client=span_client,
                    parent_ls_run=parent_ls_run,
                )
                ls_run_id = str(ls_run.id)
                await asyncio.to_thread(ls_run.post, True)
                if self._async_ls_error:
                    ls_sync_status = "degraded"
                    ls_error = self.consume_async_error()
                    await self._ls_repo.update_status("degraded", ls_error)
                    await self._obs_repo.reconcile_pending_traces("degraded", ls_error)
            except Exception as exc:
                ls_sync_status = "degraded"
                ls_error = scrub_error_text(str(exc), api_key=ls_api_key)
                ls_run = None
                logger.warning("LangSmith span start degraded: %s", ls_error)
                await self._ls_repo.update_status("degraded", ls_error)
                await self._obs_repo.reconcile_pending_traces("degraded", ls_error)

        if local_recording:
            await self._obs_repo.insert_trace_run(
                {
                    "id": run_id,
                    "trace_id": resolved_trace_id,
                    "parent_run_id": parent_run_id,
                    "name": name,
                    "run_type": run_type,
                    "status": "running",
                    "provider": provider,
                    "model": model,
                    "session_id": session_id,
                    "workflow_run_id": workflow_run_id,
                    "inputs": safe_inputs,
                    "metadata": safe_meta,
                    "langsmith_sync_status": ls_sync_status,
                    "langsmith_run_id": ls_run_id,
                    "langsmith_url": ls_url,
                    "started_at": started_at,
                }
            )

        handle = SpanHandle(
            self,
            run_id=run_id,
            trace_id=resolved_trace_id,
            parent_run_id=parent_run_id,
            run_type=run_type,
            provider=provider,
            model=model,
            ls_run=ls_run,
        )

        raised_exc: BaseException | None = None
        try:
            yield handle
        except BaseException as exc:
            raised_exc = exc
            err_msg = str(exc).strip()
            if isinstance(exc, (asyncio.CancelledError, GeneratorExit)):
                err_msg = f"Cancelled ({type(exc).__name__})"
            elif not err_msg:
                err_msg = type(exc).__name__
            handle.set_error(err_msg)
            raise
        finally:
            with anyio.CancelScope(shield=True):
                ended_at = _now_iso()
                latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
                final_status = (
                    "error" if (raised_exc is not None or handle.error_message) else "ok"
                )

                is_batched = (
                    bool(
                        getattr(ls_run.client, "auto_batch_tracing", False)
                        or getattr(ls_run.client, "tracing_queue", None) is not None
                        or getattr(ls_run.client, "compressed_traces", None) is not None
                    )
                    if ls_run is not None
                    else False
                )

                if ls_run is not None:
                    try:
                        ls_update_meta: dict[str, Any] = {}
                        if handle.provider:
                            ls_update_meta["ls_provider"] = handle.provider
                        if handle.model:
                            ls_update_meta["ls_model_name"] = handle.model
                        usage_meta: dict[str, int] | None = None
                        if handle.total_tokens > 0 or handle.prompt_tokens > 0:
                            usage_meta = {
                                "input_tokens": handle.prompt_tokens,
                                "output_tokens": handle.completion_tokens,
                                "total_tokens": handle.total_tokens,
                            }
                        if ls_update_meta or usage_meta:
                            if usage_meta:
                                ls_run.set(metadata=ls_update_meta, usage_metadata=usage_meta)
                            else:
                                ls_run.set(metadata=ls_update_meta)
                        ls_run.end(
                            outputs=redact_obj(handle.outputs),
                            error=handle.error_message,
                        )
                        await asyncio.to_thread(ls_run.patch)
                        if self._async_ls_error:
                            ls_sync_status = "degraded"
                            ls_error = self.consume_async_error()
                            await self._ls_repo.update_status("degraded", ls_error)
                            await self._obs_repo.reconcile_pending_traces("degraded", ls_error)
                        elif not is_batched and ls_sync_status != "degraded":
                            ls_sync_status = "synced"
                            await self._ls_repo.update_status("synced", None)
                            try:
                                get_url = getattr(ls_run, "get_url", None)
                                if callable(get_url):
                                    candidate_url = await asyncio.to_thread(get_url)
                                    if candidate_url:
                                        ls_url = str(candidate_url)
                            except Exception:
                                ls_url = None
                    except Exception as exc:
                        ls_sync_status = "degraded"
                        ls_error = scrub_error_text(str(exc), api_key=ls_api_key)
                        logger.warning("LangSmith span end degraded: %s", ls_error)
                        if self.db._conn is not None:
                            await self._ls_repo.update_status("degraded", ls_error)
                            await self._obs_repo.reconcile_pending_traces("degraded", ls_error)

                if local_recording and self.db._conn is not None:
                    await self._obs_repo.finish_trace_run(
                        run_id,
                        status=final_status,
                        outputs=handle.outputs,
                        error_message=handle.error_message,
                        prompt_tokens=handle.prompt_tokens,
                        completion_tokens=handle.completion_tokens,
                        total_tokens=handle.total_tokens,
                        latency_ms=latency_ms,
                        langsmith_sync_status=ls_sync_status,
                        langsmith_run_id=ls_run_id,
                        langsmith_url=ls_url,
                        langsmith_error=ls_error,
                        ended_at=ended_at,
                    )
                    if run_type in ("llm", "embedding", "ocr", "rerank"):
                        await self._obs_repo.insert_usage_event(
                            {
                                "id": str(uuid.uuid4()),
                                "trace_id": resolved_trace_id,
                                "run_id": run_id,
                                "run_type": run_type,
                                "provider": handle.provider or "unknown",
                                "model": handle.model or "unknown",
                                "prompt_tokens": handle.prompt_tokens,
                                "completion_tokens": handle.completion_tokens,
                                "total_tokens": handle.total_tokens,
                                "latency_ms": latency_ms,
                                "status": final_status,
                                "error_message": handle.error_message,
                                "created_at": ended_at,
                            }
                        )

                if (
                    ls_run is not None
                    and is_batched
                    and parent_run_id is None
                    and ls_sync_status == "pending"
                    and span_gen == self._client_gen
                    and not isinstance(raised_exc, (asyncio.CancelledError, GeneratorExit))
                ):
                    active_client = ls_run.client
                    await self._flush_client_bounded(
                        active_client, 0.25, expected_gen=span_gen, api_key=ls_api_key
                    )
                    if span_gen == self._client_gen:
                        if self._async_ls_error:
                            err = self.consume_async_error()
                            await self._ls_repo.update_status("degraded", err)
                            await self._obs_repo.reconcile_pending_traces("degraded", err)
                        elif self._is_client_queue_drained(active_client):
                            has_deg, deg_err = await self._obs_repo.get_trace_degraded_error(
                                resolved_trace_id
                            )
                            if has_deg:
                                await self._obs_repo.update_trace_sync_status(
                                    resolved_trace_id, "degraded", deg_err
                                )
                                await self._ls_repo.update_status("degraded", deg_err)
                            else:
                                await self._obs_repo.update_trace_sync_status(
                                    resolved_trace_id, "synced", None
                                )
                                await self._ls_repo.update_status("synced", None)
                                if local_recording:
                                    try:
                                        get_url = getattr(ls_run, "get_url", None)
                                        if callable(get_url):
                                            candidate_url = await asyncio.to_thread(get_url)
                                            if candidate_url:
                                                await self._obs_repo.update_trace_run_url(
                                                    run_id, str(candidate_url)
                                                )
                                    except Exception:
                                        pass
                        else:
                            self._schedule_bg_reconcile(
                                active_client, resolved_trace_id, span_gen, api_key=ls_api_key
                            )

    async def flush_langsmith(self) -> str | None:
        """Flush any buffered LangSmith batch runs and persist any async error."""
        if self._cached_client is not None:
            client = self._cached_client
            gen = self._client_gen
            cached_key = self._cached_client_key[1] if self._cached_client_key else ""
            await self._flush_client_bounded(
                client, None, expected_gen=gen, api_key=cached_key
            )
            return await self.reconcile_async_status(client=client, expected_gen=gen)
        return await self.reconcile_async_status(client=self._cached_client)

    async def test_langsmith_connection(
        self,
        *,
        endpoint: str,
        api_key: str,
        project: str,
    ) -> dict[str, Any]:
        """Test LangSmith connectivity cleanly without raising on unreachable endpoints."""
        start_perf = time.perf_counter()
        if not api_key:
            return {
                "healthy": False,
                "status": "local_only",
                "latency_ms": 0.0,
                "message": "No LangSmith API key configured; local SQLite recording is active.",
            }
        try:
            def _isolated_probe_error(_exc: Exception) -> None:
                return

            client = self._client_factory(endpoint, api_key, _isolated_probe_error)

            def _probe() -> Any:
                return list(client.list_projects(limit=1))

            await asyncio.to_thread(_probe)
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            return {
                "healthy": True,
                "status": "synced",
                "latency_ms": latency_ms,
                "message": f"Connected to LangSmith project '{project}'.",
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            safe_msg = scrub_error_text(str(exc), api_key=api_key)
            return {
                "healthy": False,
                "status": "degraded",
                "latency_ms": latency_ms,
                "message": (
                    f"LangSmith unreachable ({safe_msg}); local SQLite recording remains active."
                ),
            }
