"""MCP Server registry, connection lifecycle, tool/resource inspection, and invocation endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/mcp", tags=["mcp"])


class McpServerCreateRequest(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1)
    transport: Literal["stdio", "sse", "streamable_http"]
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class McpServerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    transport: Literal["stdio", "sse", "streamable_http"] | None = None
    command: str | None = None
    args: list[str] | None = None
    env: dict[str, str] | None = None
    url: str | None = None
    headers: dict[str, str] | None = None
    enabled: bool | None = None


class McpCallToolRequest(BaseModel):
    tool_name: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


class McpReadResourceRequest(BaseModel):
    uri: str = Field(..., min_length=1)


@router.get("/servers")
async def list_mcp_servers(request: Request) -> dict[str, Any]:
    """List configured MCP servers and their connection status."""
    servers = await request.app.state.mcp_manager.list_servers()
    return {"servers": servers}


@router.post("/servers")
async def create_mcp_server(
    request: Request,
    payload: McpServerCreateRequest,
) -> dict[str, Any]:
    """Register a new stdio, SSE, or Streamable HTTP MCP server."""
    return await request.app.state.mcp_manager.create_server(payload.model_dump())


@router.put("/servers/{server_id}")
async def update_mcp_server(
    request: Request,
    server_id: str,
    payload: McpServerUpdateRequest,
) -> dict[str, Any]:
    """Update an existing MCP server configuration."""
    return await request.app.state.mcp_manager.update_server(
        server_id,
        payload.model_dump(exclude_unset=True),
    )


@router.delete("/servers/{server_id}")
async def delete_mcp_server(request: Request, server_id: str) -> dict[str, Any]:
    """Disconnect (if active) and delete an MCP server registration."""
    return await request.app.state.mcp_manager.delete_server(server_id)


@router.post("/servers/{server_id}/connect")
async def connect_mcp_server(request: Request, server_id: str) -> dict[str, Any]:
    """Connect and initialize an MCP ClientSession for the specified server."""
    return await request.app.state.mcp_manager.connect(server_id)


@router.post("/servers/{server_id}/disconnect")
async def disconnect_mcp_server(request: Request, server_id: str) -> dict[str, Any]:
    """Disconnect an active MCP server session cleanly."""
    return await request.app.state.mcp_manager.disconnect(server_id)


@router.get("/servers/{server_id}/tools")
async def list_mcp_server_tools(request: Request, server_id: str) -> dict[str, Any]:
    """List tools exposed by a connected MCP server."""
    tools = await request.app.state.mcp_manager.list_tools(server_id)
    return {"tools": tools}


@router.get("/servers/{server_id}/resources")
async def list_mcp_server_resources(request: Request, server_id: str) -> dict[str, Any]:
    """List resources exposed by a connected MCP server."""
    resources = await request.app.state.mcp_manager.list_resources(server_id)
    return {"resources": resources}


@router.post("/servers/{server_id}/call")
async def call_mcp_server_tool(
    request: Request,
    server_id: str,
    payload: McpCallToolRequest,
) -> dict[str, Any]:
    """Invoke a tool on a connected MCP server."""
    return await request.app.state.mcp_manager.call_tool(
        server_id,
        payload.tool_name,
        payload.arguments,
    )


@router.post("/servers/{server_id}/read-resource")
async def read_mcp_server_resource(
    request: Request,
    server_id: str,
    payload: McpReadResourceRequest,
) -> dict[str, Any]:
    """Read a resource URI from a connected MCP server."""
    return await request.app.state.mcp_manager.read_resource(server_id, payload.uri)
