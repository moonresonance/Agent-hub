"""Pydantic-validated native @tool decorator and execution registry."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, get_type_hints

from pydantic import BaseModel, ConfigDict, create_model
from pydantic import ValidationError as PydanticValidationError

from app.core.errors import AppError, BadRequestError, NotFoundError, ValidationError
from app.observability.tracer import ObservabilityService, SpanHandle


@dataclass(slots=True)
class ToolContext:
    """Execution context optionally injected into @tool functions."""

    session_id: str | None = None
    parent_span: SpanHandle | None = None


@dataclass(slots=True)
class ToolSpec:
    """Registered native tool metadata and callable."""

    name: str
    description: str
    args_model: type[BaseModel]
    input_schema: dict[str, Any]
    fn: Callable[..., Any]
    accepts_context: bool = False
    single_model_param: str | None = None


def _is_context_param(param: inspect.Parameter, hint: Any) -> bool:
    if param.name in {"ctx", "tool_ctx", "tool_context"}:
        return True
    if hint is ToolContext:
        return True
    hint_str = str(hint)
    return "ToolContext" in hint_str


def _build_args_model(
    tool_name: str,
    fn: Callable[..., Any],
) -> tuple[type[BaseModel], bool, str | None]:
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}

    accepts_context = False
    params_to_model: list[tuple[str, Any, Any]] = []

    for pname, param in sig.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        hint = hints.get(pname, param.annotation)
        if _is_context_param(param, hint):
            accepts_context = True
            continue
        resolved_type = Any if hint is inspect.Parameter.empty else hint
        default = ... if param.default is inspect.Parameter.empty else param.default
        params_to_model.append((pname, resolved_type, default))

    if (
        len(params_to_model) == 1
        and isinstance(params_to_model[0][1], type)
        and issubclass(params_to_model[0][1], BaseModel)
    ):
        single_name, single_cls, _ = params_to_model[0]
        return single_cls, accepts_context, single_name

    fields: dict[str, tuple[Any, Any]] = {
        pname: (ptype, default) for pname, ptype, default in params_to_model
    }
    model_cls = create_model(
        f"{tool_name}_Args",
        __config__=ConfigDict(extra="forbid"),
        **fields,  # type: ignore[call-overload]
    )
    return model_cls, accepts_context, None


def tool(
    name: str | None = None,
    description: str | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator converting a typed sync/async function into a schema-backed ToolSpec."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        resolved_name = (name or fn.__name__).strip()
        resolved_desc = (
            description
            if description is not None
            else (inspect.getdoc(fn) or f"Execute tool {resolved_name}")
        )
        args_model, accepts_context, single_model_param = _build_args_model(resolved_name, fn)
        spec = ToolSpec(
            name=resolved_name,
            description=resolved_desc,
            args_model=args_model,
            input_schema=args_model.model_json_schema(),
            fn=fn,
            accepts_context=accepts_context,
            single_model_param=single_model_param,
        )
        fn.__tool_spec__ = spec  # type: ignore[attr-defined]
        return fn

    return _decorator


class ToolRegistry:
    """In-memory registry for native @tool definitions with Pydantic validation and tracing."""

    def __init__(self, tracer: ObservabilityService) -> None:
        self.tracer = tracer
        self._tools: dict[str, ToolSpec] = {}

    def register(self, target: ToolSpec | Callable[..., Any]) -> ToolSpec:
        if isinstance(target, ToolSpec):
            spec = target
        else:
            spec_attr = getattr(target, "__tool_spec__", None)
            if isinstance(spec_attr, ToolSpec):
                spec = spec_attr
            else:
                decorated = tool()(target)
                spec = decorated.__tool_spec__  # type: ignore[attr-defined]
        self._tools[spec.name] = spec
        return spec

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> ToolSpec:
        spec = self._tools.get(name)
        if spec is None:
            raise NotFoundError(f"Tool '{name}' not found.")
        return spec

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "input_schema": spec.input_schema,
            }
            for spec in self._tools.values()
        ]

    async def invoke(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        spec = self.get(name)
        raw_args = arguments if arguments is not None else {}
        if not isinstance(raw_args, dict):
            raise ValidationError(
                f"Tool '{name}' arguments must be a JSON object.",
                details={"tool": name},
            )
        try:
            validated = spec.args_model.model_validate(raw_args)
        except PydanticValidationError as exc:
            raise ValidationError(
                f"Invalid arguments for tool '{name}'.",
                details={"tool": name, "errors": exc.errors(include_url=False)},
            ) from exc

        span_inputs = {"tool": name, "arguments": validated.model_dump()}
        span_cm = (
            parent_span.child(
                f"tool.{name}",
                "tool",
                session_id=session_id,
                inputs=span_inputs,
            )
            if parent_span is not None
            else self.tracer.start_span(
                f"tool.{name}",
                "tool",
                session_id=session_id,
                inputs=span_inputs,
            )
        )

        start_perf = time.perf_counter()
        async with span_cm as span:
            try:
                if spec.single_model_param is not None:
                    call_kwargs: dict[str, Any] = {spec.single_model_param: validated}
                else:
                    call_kwargs = {
                        field_name: getattr(validated, field_name)
                        for field_name in type(validated).model_fields
                    }
                if spec.accepts_context:
                    call_kwargs["ctx"] = ToolContext(
                        session_id=session_id,
                        parent_span=span,
                    )

                if inspect.iscoroutinefunction(spec.fn):
                    result = await spec.fn(**call_kwargs)
                else:
                    result = await asyncio.to_thread(spec.fn, **call_kwargs)

                latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
                span.set_outputs({"result": result, "status": "ok"})
                return {
                    "tool": name,
                    "result": result,
                    "latency_ms": latency_ms,
                    "status": "ok",
                }
            except AppError:
                raise
            except Exception as exc:
                raise BadRequestError(
                    f"Tool '{name}' execution failed: {exc}",
                    details={"tool": name},
                ) from exc
