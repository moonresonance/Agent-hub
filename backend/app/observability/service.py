"""Monitoring aggregation service and LangSmith configuration facade."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.errors import NotFoundError
from app.core.logging import mask_secret
from app.observability.tracer import ObservabilityService
from app.storage.db import DatabaseManager
from app.storage.repositories import LangSmithConfigRepository, ObservabilityRepository


def _range_to_since_iso(range_str: str) -> str | None:
    now = datetime.now(UTC)
    normalized = (range_str or "24h").strip().lower()
    if normalized == "1h":
        return (now - timedelta(hours=1)).isoformat()
    if normalized == "24h":
        return (now - timedelta(hours=24)).isoformat()
    if normalized == "7d":
        return (now - timedelta(days=7)).isoformat()
    if normalized == "all":
        return None
    return (now - timedelta(hours=24)).isoformat()


def _percentile_95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1))
    return round(float(ordered[idx]), 2)


class MonitoringService:
    """Service powering /api/monitoring/* and /api/config/langsmith* endpoints."""

    def __init__(self, db: DatabaseManager, tracer: ObservabilityService) -> None:
        self.db = db
        self.tracer = tracer
        self._obs_repo = ObservabilityRepository(db)
        self._ls_repo = LangSmithConfigRepository(db)

    async def get_summary(
        self,
        *,
        range_str: str = "24h",
        run_type: str | None = None,
        status: str | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        since_iso = _range_to_since_iso(range_str)
        if run_type is not None and run_type not in ("llm", "embedding", "ocr", "rerank"):
            spans = await self._obs_repo.list_trace_spans_for_summary(
                since_iso=since_iso,
                run_type=run_type,
                status=status,
                model=model,
                provider=provider,
            )
            events: list[dict[str, Any]] = []
            for span in spans:
                p_tok = int(span["prompt_tokens"])
                c_tok = int(span["completion_tokens"])
                t_tok = int(span["total_tokens"])
                if t_tok == 0 and run_type in ("workflow", "chain"):
                    trace_spans = await self._obs_repo.get_trace_spans(span["trace_id"])
                    children_map: dict[str, list[dict[str, Any]]] = {}
                    for ts in trace_spans:
                        pid = ts.get("parent_run_id")
                        if pid:
                            children_map.setdefault(str(pid), []).append(ts)
                    descendants: list[dict[str, Any]] = []
                    queue = list(children_map.get(span["id"], []))
                    while queue:
                        cur = queue.pop(0)
                        descendants.append(cur)
                        queue.extend(children_map.get(cur["id"], []))
                    usage_spans = [
                        d
                        for d in descendants
                        if d["run_type"] in ("llm", "embedding", "ocr", "rerank")
                    ]
                    p_tok = sum(int(u["prompt_tokens"]) for u in usage_spans)
                    c_tok = sum(int(u["completion_tokens"]) for u in usage_spans)
                    t_tok = sum(int(u["total_tokens"]) for u in usage_spans)
                events.append(
                    {
                        "provider": span["provider"] or span["run_type"],
                        "model": span["model"] or span["name"],
                        "run_type": span["run_type"],
                        "prompt_tokens": p_tok,
                        "completion_tokens": c_tok,
                        "total_tokens": t_tok,
                        "latency_ms": float(span["latency_ms"]),
                        "status": span["status"],
                    }
                )
        else:
            events = await self._obs_repo.list_usage_events(
                since_iso=since_iso,
                run_type=run_type,
                status=status,
                model=model,
                provider=provider,
            )
        total_calls = len(events)
        prompt_tokens = sum(int(e["prompt_tokens"]) for e in events)
        completion_tokens = sum(int(e["completion_tokens"]) for e in events)
        total_tokens = sum(int(e["total_tokens"]) for e in events)
        latencies = [float(e["latency_ms"]) for e in events]
        avg_latency_ms = round(sum(latencies) / total_calls, 2) if total_calls else 0.0
        p95_latency_ms = _percentile_95(latencies)
        error_count = sum(1 for e in events if e["status"] == "error")
        error_rate = round((error_count / total_calls) * 100.0, 2) if total_calls else 0.0

        grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for ev in events:
            key = (str(ev["provider"]), str(ev["model"]), str(ev["run_type"]))
            grouped.setdefault(key, []).append(ev)

        by_model: list[dict[str, Any]] = []
        for (prov, mod, rtype), items in grouped.items():
            cnt = len(items)
            by_model.append(
                {
                    "provider": prov,
                    "model": mod,
                    "run_type": rtype,
                    "calls": cnt,
                    "prompt_tokens": sum(int(i["prompt_tokens"]) for i in items),
                    "completion_tokens": sum(int(i["completion_tokens"]) for i in items),
                    "total_tokens": sum(int(i["total_tokens"]) for i in items),
                    "avg_latency_ms": round(
                        sum(float(i["latency_ms"]) for i in items) / cnt, 2
                    ),
                    "error_count": sum(1 for i in items if i["status"] == "error"),
                }
            )
        by_model.sort(key=lambda item: item["total_tokens"], reverse=True)

        return {
            "range": range_str,
            "total_tokens": total_tokens,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_calls": total_calls,
            "avg_latency_ms": avg_latency_ms,
            "p95_latency_ms": p95_latency_ms,
            "error_rate": error_rate,
            "by_model": by_model,
        }

    async def list_traces(
        self,
        *,
        range_str: str = "24h",
        run_type: str | None = None,
        status: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        await self.tracer.reconcile_async_status()
        since_iso = _range_to_since_iso(range_str)
        roots = await self._obs_repo.list_trace_runs(
            since_iso=since_iso,
            run_type=run_type,
            status=status,
            model=model,
            provider=provider,
            limit=limit,
            offset=offset,
        )
        traces: list[dict[str, Any]] = []
        for root in roots:
            spans = await self._obs_repo.get_trace_spans(root["trace_id"])
            agg_prompt = sum(s["prompt_tokens"] for s in spans)
            agg_completion = sum(s["completion_tokens"] for s in spans)
            agg_total = sum(s["total_tokens"] for s in spans)
            # If root span also mirrored child totals, prefer leaf usage sum when nonzero
            if root["total_tokens"] > 0 and len(spans) > 1 and agg_total > root["total_tokens"]:
                child_total = sum(s["total_tokens"] for s in spans if s["id"] != root["id"])
                if child_total > 0:
                    agg_prompt = sum(s["prompt_tokens"] for s in spans if s["id"] != root["id"])
                    agg_completion = sum(
                        s["completion_tokens"] for s in spans if s["id"] != root["id"]
                    )
                    agg_total = child_total

            ls_status = root["langsmith_sync_status"]
            if any(s["langsmith_sync_status"] == "degraded" for s in spans):
                ls_status = "degraded"
            elif any(s["langsmith_sync_status"] == "pending" for s in spans):
                ls_status = "pending"

            traces.append(
                {
                    **root,
                    "prompt_tokens": agg_prompt,
                    "completion_tokens": agg_completion,
                    "total_tokens": agg_total,
                    "span_count": len(spans),
                    "langsmith_sync_status": ls_status,
                }
            )
        return {"traces": traces}

    async def get_trace_detail(self, trace_id: str) -> dict[str, Any]:
        await self.tracer.reconcile_async_status()
        spans = await self._obs_repo.get_trace_spans(trace_id)
        if not spans:
            raise NotFoundError(f"Trace '{trace_id}' not found.")
        root_run = next((s for s in spans if s["parent_run_id"] is None), spans[0])
        ls_status = root_run["langsmith_sync_status"]
        ls_error = root_run["langsmith_error"]
        for span in spans:
            if span["langsmith_sync_status"] == "degraded":
                ls_status = "degraded"
                ls_error = span["langsmith_error"] or ls_error
                break
        else:
            if any(s["langsmith_sync_status"] == "pending" for s in spans):
                ls_status = "pending"
        return {
            "trace_id": trace_id,
            "root_run": root_run,
            "spans": spans,
            "langsmith_sync": {
                "status": ls_status,
                "run_id": root_run["langsmith_run_id"],
                "url": root_run["langsmith_url"],
                "error": ls_error,
            },
        }

    async def get_langsmith_config(self) -> dict[str, Any]:
        cfg = await self._ls_repo.get_config()
        assert cfg is not None
        return {
            "enabled": cfg["enabled"],
            "api_key": mask_secret(cfg["api_key"]),
            "endpoint": cfg["endpoint"],
            "project": cfg["project"],
            "local_recording": cfg["local_recording"],
            "last_status": cfg["last_status"],
            "last_error": cfg["last_error"],
            "last_checked_at": cfg["last_checked_at"],
            "updated_at": cfg["updated_at"],
        }

    async def update_langsmith_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        await self._ls_repo.update_config(payload)
        self.tracer.invalidate_client()
        return await self.get_langsmith_config()

    async def test_langsmith(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        existing = await self._ls_repo.get_config()
        assert existing is not None
        endpoint = (
            str(payload.get("endpoint")).strip()
            if payload and payload.get("endpoint")
            else existing["endpoint"]
        )
        project = (
            str(payload.get("project")).strip()
            if payload and payload.get("project")
            else existing["project"]
        )
        incoming_key = payload.get("api_key") if payload else None
        if incoming_key and "***" not in str(incoming_key):
            api_key = str(incoming_key)
        else:
            api_key = existing["api_key"]

        result = await self.tracer.test_langsmith_connection(
            endpoint=endpoint,
            api_key=api_key,
            project=project,
        )
        is_unsaved_candidate = (
            endpoint != str(existing["endpoint"])
            or project != str(existing["project"])
            or api_key != str(existing["api_key"])
        )
        if not is_unsaved_candidate:
            await self._ls_repo.update_status(
                result["status"],
                None if result["healthy"] else result["message"],
            )
        return result

    async def get_langsmith_status(self) -> dict[str, Any]:
        await self.tracer.reconcile_async_status()
        cfg = await self._ls_repo.get_config()
        assert cfg is not None
        configured = bool(cfg["api_key"])
        status = (
            "local_only"
            if not cfg["enabled"] or not configured
            else cfg["last_status"]
        )
        return {
            "enabled": cfg["enabled"],
            "configured": configured,
            "status": status,
            "project": cfg["project"],
            "endpoint": cfg["endpoint"],
            "local_recording": cfg["local_recording"],
            "last_error": cfg["last_error"],
            "last_checked_at": cfg["last_checked_at"],
        }
