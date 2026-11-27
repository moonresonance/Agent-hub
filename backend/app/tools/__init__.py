"""Native @tool registry, builtin tools, demo MCP server, and MCP client manager."""

from app.tools.builtins import register_builtin_tools, safe_eval_math
from app.tools.demo_mcp_server import build_demo_mcp_server
from app.tools.mcp_manager import MCPClientManager
from app.tools.registry import ToolContext, ToolRegistry, ToolSpec, tool

__all__ = [
    "MCPClientManager",
    "ToolContext",
    "ToolRegistry",
    "ToolSpec",
    "build_demo_mcp_server",
    "register_builtin_tools",
    "safe_eval_math",
    "tool",
]
