"""Health and system capabilities endpoints."""

from __future__ import annotations

import platform
from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(tags=["system"])


@router.get("/health")
async def get_health(request: Request) -> dict[str, Any]:
    """Return database, FTS5, vector engine, and service version health."""
    db = request.app.state.db
    settings = request.app.state.settings
    health = await db.check_health()
    status = "ok" if (health["db_ok"] and health["fts5_ok"]) else "degraded"
    return {
        "status": status,
        "db_ok": health["db_ok"],
        "fts5_ok": health["fts5_ok"],
        "vector_backend": health["vector_backend"],
        "version": settings.app_version,
    }


@router.get("/system/capabilities")
async def get_system_capabilities(request: Request) -> dict[str, Any]:
    """Return runtime capabilities, active providers, and LangSmith status."""
    db = request.app.state.db
    registry = request.app.state.registry
    ocr_client = request.app.state.ocr_client
    monitoring = request.app.state.monitoring

    health = await db.check_health()
    public_cfg = await registry.get_public_config()
    active_ids = public_cfg["active"]

    def _find_active(items: list[dict[str, Any]], active_id: str | None) -> dict[str, Any] | None:
        if not active_id:
            return None
        match = next((p for p in items if p["id"] == active_id), None)
        if not match:
            return None
        return {
            "id": match["id"],
            "name": match["name"],
            "provider_type": match["provider_type"],
            "model": match["model"],
        }

    ls_status = await monitoring.get_langsmith_status()
    mcp_manager = getattr(request.app.state, "mcp_manager", None)
    mcp_connected = mcp_manager.connected_count() if mcp_manager is not None else 0
    return {
        "python_version": platform.python_version(),
        "sqlite_version": health["sqlite_version"],
        "fts5_ok": health["fts5_ok"],
        "vector_backend": health["vector_backend"],
        "ocr_engines": ocr_client.available_engines(),
        "mcp_connected_count": mcp_connected,
        "active_providers": {
            "llm": _find_active(public_cfg["llm_profiles"], active_ids["llm_id"]),
            "embedding": _find_active(
                public_cfg["embedding_profiles"], active_ids["embedding_id"]
            ),
            "ocr": _find_active(public_cfg["ocr_profiles"], active_ids["ocr_id"]),
            "rerank": _find_active(
                public_cfg["rerank_profiles"], active_ids.get("rerank_id")
            ),
        },
        "langsmith_status": ls_status,
    }
