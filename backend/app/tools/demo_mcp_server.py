"""Built-in Demo MCP Server supporting both Streamable HTTP (/mcp) and stdio."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.core.errors import AppError
from app.tools.builtins import safe_eval_math


def build_demo_mcp_server() -> MCPServer:
    """Create a fresh MCPServer instance (required because session_manager.run() is single-use)."""
    server = MCPServer("agent-hub-demo")

    @server.tool(
        name="echo_note",
        description="Echo a UTF-8 CN/EN note with character length and metadata.",
    )
    def echo_note(note: str) -> dict[str, Any]:
        return {
            "note": note,
            "length": len(note),
            "source": "agent-hub-demo",
        }

    @server.tool(
        name="project_status",
        description="Return current status and capabilities for an Agent Hub component.",
    )
    def project_status(component: str = "agent-hub") -> dict[str, Any]:
        return {
            "project": "agent-hub",
            "component": component,
            "status": "ready",
            "capabilities": [
                "workflow",
                "context",
                "wiki",
                "ocr",
                "intent",
                "tools",
                "mcp",
                "observability",
            ],
        }

    @server.tool(
        name="math_eval",
        description="Safely evaluate an arithmetic expression via the MCP demo server.",
    )
    def math_eval(expression: str) -> dict[str, Any]:
        try:
            value = safe_eval_math(expression)
        except AppError as exc:
            raise ToolError(exc.message) from exc
        return {"expression": expression.strip(), "value": value}

    @server.resource(
        "demo://project/info",
        name="project_info",
        description="Agent Hub demo project metadata (UTF-8 CN/EN).",
        mime_type="application/json",
    )
    def project_info() -> str:
        return json.dumps(
            {
                "name": "agent-hub",
                "description": (
                    "工程级个人 Agent 编排工作台 / Personal Agent Orchestration Workbench"
                ),
                "transport_modes": ["stdio", "streamable_http", "sse"],
                "version": "0.1.0",
            },
            ensure_ascii=False,
        )

    @server.resource(
        "demo://guide/quickstart",
        name="quickstart",
        description="Quickstart guide for connecting and invoking Agent Hub MCP tools.",
        mime_type="text/markdown",
    )
    def quickstart_guide() -> str:
        return (
            "# Agent Hub Demo MCP Server\n\n"
            "- Tools: `echo_note`, `project_status`, `math_eval`\n"
            "- Resources: `demo://project/info`, `demo://guide/quickstart`\n"
            "- Transports: `stdio` (`python -m app.tools.demo_mcp_server`) & "
            "Streamable HTTP (`/mcp`)\n"
        )

    return server


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    demo_server = build_demo_mcp_server()
    demo_server.run(transport="stdio")
