"""Native @tool listing and invocation endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/tools", tags=["tools"])


class ToolInvokeRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("")
async def list_tools(request: Request) -> dict[str, Any]:
    """List registered native @tool definitions with Pydantic JSON input schemas."""
    tools = request.app.state.tool_registry.list_tools()
    return {"tools": tools}


@router.post("/{name}/invoke")
async def invoke_tool(
    request: Request,
    name: str,
    payload: ToolInvokeRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Validate arguments and execute a registered native tool."""
    args = payload.arguments if payload is not None else {}
    return await request.app.state.tool_registry.invoke(name, args)
