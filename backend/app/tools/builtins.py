"""Built-in starter tools: calculator, datetime_now, wiki_search_tool, read_session_context."""

from __future__ import annotations

import ast
import math
import operator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.context.service import ContextManager
from app.core.errors import BadRequestError, ValidationError
from app.tools.registry import ToolContext, ToolRegistry, tool
from app.wiki.service import WikiService

_MAX_INT_BITS = 8192
_MAX_POW_EXPONENT = 1000
_MAX_ROUND_NDIGITS = 100

_BINARY_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
}

# Fallback fixed offsets when OS/venv lacks tzdata package (e.g. minimal Windows Python)
_FALLBACK_IANA_HOURS: dict[str, float] = {
    "UTC": 0.0,
    "GMT": 0.0,
    "Asia/Shanghai": 8.0,
    "Asia/Hong_Kong": 8.0,
    "Asia/Taipei": 8.0,
    "Asia/Singapore": 8.0,
    "Asia/Tokyo": 9.0,
    "Asia/Seoul": 9.0,
    "Asia/Kolkata": 5.5,
    "Europe/London": 0.0,
    "Europe/Berlin": 1.0,
    "Europe/Paris": 1.0,
    "America/New_York": -5.0,
    "America/Chicago": -6.0,
    "America/Denver": -7.0,
    "America/Los_Angeles": -8.0,
}


def _ensure_safe_number(val: Any) -> int | float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise BadRequestError("Arithmetic result is not a real number.")
    if isinstance(val, float):
        if not math.isfinite(val):
            raise BadRequestError("Arithmetic result is infinite or undefined.")
        return val
    if val.bit_length() > _MAX_INT_BITS:
        raise BadRequestError(
            f"Integer magnitude exceeds safe limit ({_MAX_INT_BITS} bits)."
        )
    return val


def _eval_ast_node(node: ast.AST) -> int | float:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValidationError(
                "Only numeric constants are permitted in mathematical expressions."
            )
        return _ensure_safe_number(node.value)
    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValidationError("Unsupported unary operator.")
        return _ensure_safe_number(op_fn(_eval_ast_node(node.operand)))
    if isinstance(node, ast.BinOp):
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValidationError("Unsupported binary operator.")
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise BadRequestError("Division by zero is not allowed.")
        if isinstance(node.op, ast.Pow):
            if abs(right) > _MAX_POW_EXPONENT:
                raise BadRequestError(
                    f"Exponent magnitude exceeds safe limit ({_MAX_POW_EXPONENT})."
                )
            if left == 0 and right < 0:
                raise BadRequestError("Zero cannot be raised to a negative power.")
            if left < 0 and isinstance(right, float) and not right.is_integer():
                raise BadRequestError("Negative base cannot be raised to a fractional power.")
            if (
                isinstance(left, int)
                and isinstance(right, int)
                and abs(left) > 1
                and (abs(left).bit_length() - 1) * abs(right) >= _MAX_INT_BITS
            ):
                raise BadRequestError("Exponentiation result exceeds safe magnitude limit.")
            if (
                isinstance(left, int)
                and isinstance(right, float)
                and right != 0
                and abs(left).bit_length() > 1023
            ):
                raise BadRequestError("Base is too large for floating-point exponentiation.")
        elif (
            isinstance(node.op, ast.Mult)
            and isinstance(left, int)
            and isinstance(right, int)
            and left != 0
            and right != 0
            and (abs(left).bit_length() - 1) + (abs(right).bit_length() - 1) >= _MAX_INT_BITS
        ):
            raise BadRequestError("Multiplication result exceeds safe magnitude limit.")
        try:
            result = op_fn(left, right)
        except (OverflowError, ZeroDivisionError, ValueError) as exc:
            raise BadRequestError(f"Arithmetic error: {exc}") from exc
        return _ensure_safe_number(result)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _SAFE_FUNCS.get(node.func.id)
        if fn is None or node.keywords:
            raise ValidationError(f"Function '{node.func.id}' is not allowed.")
        args = [_eval_ast_node(arg) for arg in node.args]
        fname = node.func.id
        if fname == "abs":
            if len(args) != 1:
                raise ValidationError("abs() takes exactly 1 argument.")
        elif fname == "round":
            if len(args) not in (1, 2):
                raise ValidationError("round() takes 1 or 2 arguments.")
            if len(args) == 2:
                ndigits = args[1]
                if (
                    isinstance(ndigits, bool)
                    or not isinstance(ndigits, int)
                    or abs(ndigits) > _MAX_ROUND_NDIGITS
                ):
                    raise BadRequestError(
                        f"round() precision must be an integer within "
                        f"[-{_MAX_ROUND_NDIGITS}, {_MAX_ROUND_NDIGITS}]."
                    )
        elif fname in ("min", "max") and len(args) < 1:
            raise ValidationError(f"{fname}() requires at least 1 argument.")
        try:
            result = fn(*args)
        except (OverflowError, TypeError, ValueError) as exc:
            raise BadRequestError(f"Arithmetic error in {fname}(): {exc}") from exc
        return _ensure_safe_number(result)
    raise ValidationError("Unsupported syntax in mathematical expression.")


def safe_eval_math(expression: str) -> int | float:
    """Evaluate a pure arithmetic expression safely via AST inspection."""
    clean = (expression or "").strip()
    if not clean:
        raise ValidationError("Expression must not be empty.")
    if len(clean) > 512:
        raise ValidationError("Expression exceeds maximum length (512).")
    try:
        tree = ast.parse(clean, mode="eval")
    except SyntaxError as exc:
        raise ValidationError(f"Invalid mathematical expression: {exc.msg}") from exc
    result = _ensure_safe_number(_eval_ast_node(tree))
    if isinstance(result, float) and result.is_integer():
        return _ensure_safe_number(int(result))
    return result


def register_builtin_tools(
    registry: ToolRegistry,
    *,
    wiki_service: WikiService,
    context_manager: ContextManager,
) -> None:
    """Register the four built-in starter tools on the ToolRegistry."""

    @tool(
        name="calculator",
        description="Safely evaluate an arithmetic expression (+, -, *, /, //, %, **, abs, round).",
    )
    def calculator(expression: str) -> dict[str, Any]:
        value = safe_eval_math(expression)
        return {"expression": expression.strip(), "value": value, "result": value}

    @tool(
        name="datetime_now",
        description="Return current date and time in ISO-8601 format for an IANA timezone.",
    )
    def datetime_now(tz: str = "UTC") -> dict[str, Any]:
        tz_name = (tz or "UTC").strip() or "UTC"
        try:
            zone: Any = UTC if tz_name.upper() == "UTC" else ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            if tz_name in _FALLBACK_IANA_HOURS:
                zone = timezone(timedelta(hours=_FALLBACK_IANA_HOURS[tz_name]), name=tz_name)
            else:
                raise BadRequestError(f"Unknown timezone '{tz_name}'.") from exc
        now = datetime.now(zone)
        return {
            "timezone": tz_name,
            "iso": now.isoformat(),
            "date": now.date().isoformat(),
            "unix_timestamp": int(now.timestamp()),
        }

    @tool(
        name="wiki_search_tool",
        description="Search the Agent Hub Wiki knowledge base using hybrid, FTS, or vector mode.",
    )
    async def wiki_search_tool(
        query: str,
        mode: Literal["hybrid", "fts", "vector"] = "hybrid",
        top_k: int = 5,
        ctx: ToolContext | None = None,
    ) -> dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            raise ValidationError("wiki_search_tool requires a non-empty query.")
        if top_k < 1 or top_k > 50:
            raise ValidationError("top_k must be between 1 and 50.")
        res = await wiki_service.search(
            clean_query,
            mode=mode,
            top_k=top_k,
            parent_span=ctx.parent_span if ctx else None,
        )
        hits = res.get("hits", [])
        return {
            "query": clean_query,
            "mode": mode,
            "count": len(hits),
            "hits": hits,
        }

    @tool(
        name="read_session_context",
        description=(
            "Inspect a chat session's token budget, summary, attachments, and recent turns."
        ),
    )
    async def read_session_context(session_id: str) -> dict[str, Any]:
        clean_sid = (session_id or "").strip()
        if not clean_sid:
            raise ValidationError("read_session_context requires a non-empty session_id.")
        ctx_data = await context_manager.get_context(clean_sid)
        return {
            "session_id": clean_sid,
            "title": ctx_data["session"]["title"],
            "system_prompt": ctx_data.get("system_prompt", ""),
            "budget": ctx_data["budget"],
            "summary": ctx_data["summary"],
            "attachments": [
                {
                    "id": att["id"],
                    "title": att["title"],
                    "source_type": att["source_type"],
                    "content": att["content"],
                    "is_pinned": att["is_pinned"],
                    "token_estimate": att["token_estimate"],
                }
                for att in ctx_data["attachments"]
            ],
            "message_count": len(ctx_data["messages"]),
            "recent_messages": [
                {
                    "id": msg["id"],
                    "role": msg["role"],
                    "content": msg["content"],
                }
                for msg in ctx_data["messages"][-6:]
            ],
        }

    registry.register(calculator)
    registry.register(datetime_now)
    registry.register(wiki_search_tool)
    registry.register(read_session_context)
