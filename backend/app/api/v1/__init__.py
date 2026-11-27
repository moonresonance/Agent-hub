"""API v1 router aggregation."""

from fastapi import APIRouter

from app.api.v1 import (
    chat,
    config,
    context,
    health,
    intent,
    mcp,
    monitoring,
    ocr,
    tools,
    wiki,
    workflows,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(config.router)
api_router.include_router(monitoring.router)
api_router.include_router(ocr.router)
api_router.include_router(wiki.router)
api_router.include_router(context.router)
api_router.include_router(tools.router)
api_router.include_router(mcp.router)
api_router.include_router(intent.router)
api_router.include_router(workflows.router)
api_router.include_router(chat.router)

__all__ = ["api_router"]
