"""Observability monitoring summary, traces, and LangSmith status endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/summary")
async def get_monitoring_summary(
    request: Request,
    range: Literal["1h", "24h", "7d", "all"] = Query(default="24h"),
    run_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    model: str | None = Query(default=None),
    provider: str | None = Query(default=None),
) -> dict[str, Any]:
    """Aggregate token usage, call counts, latency, and error rate from local SQLite."""
    return await request.app.state.monitoring.get_summary(
        range_str=range,
        run_type=run_type,
        status=status,
        model=model,
        provider=provider,
    )


@router.get("/traces")
async def list_monitoring_traces(
    request: Request,
    range: Literal["1h", "24h", "7d", "all"] = Query(default="24h"),
    run_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    model: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List root trace runs with aggregated token counts and sync status."""
    return await request.app.state.monitoring.list_traces(
        range_str=range,
        run_type=run_type,
        status=status,
        model=model,
        provider=provider,
        limit=limit,
        offset=offset,
    )


@router.get("/traces/{trace_id}")
async def get_monitoring_trace_detail(request: Request, trace_id: str) -> dict[str, Any]:
    """Return full span waterfall and LangSmith sync metadata for a trace."""
    return await request.app.state.monitoring.get_trace_detail(trace_id)


@router.get("/langsmith/status")
async def get_langsmith_status(request: Request) -> dict[str, Any]:
    """Return current LangSmith sync state (local_only | synced | degraded)."""
    return await request.app.state.monitoring.get_langsmith_status()
