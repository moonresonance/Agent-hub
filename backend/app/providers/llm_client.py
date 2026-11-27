"""Unified hot-swappable LLM client supporting openai_compat, ollama, and mock."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.errors import ProviderError
from app.core.logging import scrub_error_text
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.registry import ProviderRegistry, should_bypass_proxy


@dataclass(slots=True)
class LLMMessage:
    role: str
    content: str | list[dict[str, Any]]


@dataclass(slots=True)
class LLMResponse:
    content: str
    model: str
    provider: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    finish_reason: str = "stop"


@dataclass(slots=True)
class LLMStreamChunk:
    delta: str
    done: bool = False
    usage: dict[str, int] | None = None


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text" or "text" in item:
                    text_val = item.get("text")
                    if text_val:
                        parts.append(str(text_val))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return "" if content is None else str(content)


def _truncate_data_uri(url: str) -> str:
    if url.startswith("data:") and ";base64," in url:
        prefix, b64 = url.split(";base64,", 1)
        return f"{prefix};base64,[OMITTED:{len(b64)}B]"
    return url


def _sanitize_messages_for_trace(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            new_items: list[Any] = []
            for item in content:
                if isinstance(item, dict):
                    item_copy = dict(item)
                    img_obj = item_copy.get("image_url")
                    if isinstance(img_obj, dict) and isinstance(img_obj.get("url"), str):
                        img_copy = dict(img_obj)
                        img_copy["url"] = _truncate_data_uri(img_copy["url"])
                        item_copy["image_url"] = img_copy
                    elif isinstance(img_obj, str):
                        item_copy["image_url"] = _truncate_data_uri(img_obj)
                    new_items.append(item_copy)
                else:
                    new_items.append(item)
            sanitized.append({"role": msg["role"], "content": new_items})
        elif isinstance(content, str):
            sanitized.append({"role": msg["role"], "content": _truncate_data_uri(content)})
        else:
            sanitized.append(dict(msg))
    return sanitized


def _estimate_tokens(content: Any) -> int:
    text = _content_to_text(content)
    if not text:
        return 0
    return max(1, len(text) // 4 + text.count(" "))


def _normalize_messages(messages: list[LLMMessage | dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for msg in messages:
        if isinstance(msg, LLMMessage):
            raw_content = msg.content
            role = msg.role
        else:
            raw_content = msg["content"]
            role = str(msg["role"])
        if isinstance(raw_content, list):
            items = [dict(it) if isinstance(it, dict) else it for it in raw_content]
            normalized.append({"role": role, "content": items})
        else:
            normalized.append({"role": role, "content": str(raw_content)})
    return normalized


def _to_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, list):
            text = _content_to_text(content)
            images: list[str] = []
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") == "image_url" or "image_url" in item:
                    img_val = item.get("image_url")
                    url = (
                        img_val.get("url", "")
                        if isinstance(img_val, dict)
                        else str(img_val or "")
                    )
                    if url.startswith("data:") and ";base64," in url:
                        _, b64 = url.split(";base64,", 1)
                        if b64:
                            images.append(b64)
            entry: dict[str, Any] = {"role": msg["role"], "content": text}
            if images:
                entry["images"] = images
            converted.append(entry)
        else:
            converted.append({"role": msg["role"], "content": str(content or "")})
    return converted


class LLMClient:
    """Async LLM client delegating to the active SQLite provider profile."""

    def __init__(self, registry: ProviderRegistry, tracer: ObservabilityService) -> None:
        self.registry = registry
        self.tracer = tracer

    async def complete(
        self,
        messages: list[LLMMessage | dict[str, Any]],
        *,
        profile: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
        parent_span: SpanHandle | None = None,
    ) -> LLMResponse:
        active_profile = profile or await self.registry.get_active_profile("llm")
        provider_type = str(active_profile["provider_type"])
        model = str(active_profile.get("model") or "mock-chat-v1")
        temp = (
            float(temperature)
            if temperature is not None
            else float(
                active_profile.get("temperature")
                if active_profile.get("temperature") is not None
                else 0.2
            )
        )
        max_tok = (
            int(max_tokens)
            if max_tokens is not None
            else int(active_profile.get("max_tokens") or 2048)
        )
        timeout_s = float(active_profile.get("timeout_s") or 60.0)
        norm_messages = _normalize_messages(messages)
        trace_messages = _sanitize_messages_for_trace(norm_messages)

        span_cm = (
            parent_span.child(
                "llm.complete",
                "llm",
                provider=provider_type,
                model=model,
                inputs={"messages": trace_messages},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "llm.complete",
                "llm",
                provider=provider_type,
                model=model,
                inputs={"messages": trace_messages},
            )
        )

        extra = active_profile.get("extra") if isinstance(active_profile.get("extra"), dict) else {}
        api_key = str(active_profile.get("api_key", ""))
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None

        start_perf = time.perf_counter()
        async with span_cm as span:
            try:
                if provider_type == "mock":
                    resp = self._complete_mock(norm_messages, model=model, start_perf=start_perf)
                elif provider_type == "openai_compat":
                    resp = await self._complete_openai_compat(
                        norm_messages,
                        base_url=str(active_profile.get("base_url", "")),
                        api_key=api_key,
                        model=model,
                        temperature=temp,
                        max_tokens=max_tok,
                        timeout_s=timeout_s,
                        response_format=response_format,
                        provider_label="openai_compat",
                        start_perf=start_perf,
                        extra_headers=extra_headers,
                    )
                elif provider_type == "ollama":
                    base_url = str(active_profile.get("base_url", "")).rstrip("/")
                    if base_url.endswith("/v1"):
                        resp = await self._complete_openai_compat(
                            norm_messages,
                            base_url=base_url,
                            api_key=api_key,
                            model=model,
                            temperature=temp,
                            max_tokens=max_tok,
                            timeout_s=timeout_s,
                            response_format=response_format,
                            provider_label="ollama",
                            start_perf=start_perf,
                            extra_headers=extra_headers,
                        )
                    else:
                        resp = await self._complete_ollama_native(
                            norm_messages,
                            base_url=base_url,
                            model=model,
                            temperature=temp,
                            max_tokens=max_tok,
                            timeout_s=timeout_s,
                            start_perf=start_perf,
                            api_key=api_key,
                            extra_headers=extra_headers,
                        )
                else:
                    raise ProviderError(f"Unsupported LLM provider_type '{provider_type}'.")

                span.set_usage(
                    prompt_tokens=resp.prompt_tokens,
                    completion_tokens=resp.completion_tokens,
                    total_tokens=resp.total_tokens,
                    provider=provider_type,
                    model=resp.model,
                )
                span.set_outputs({"content": resp.content, "finish_reason": resp.finish_reason})
                return resp
            except ProviderError:
                raise
            except Exception as exc:
                safe_msg = scrub_error_text(
                    str(exc), api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"LLM provider '{provider_type}' call failed: {safe_msg}",
                    details={"provider": provider_type, "model": model},
                ) from exc

    async def stream(
        self,
        messages: list[LLMMessage | dict[str, Any]],
        *,
        profile: dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        parent_span: SpanHandle | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        active_profile = profile or await self.registry.get_active_profile("llm")
        provider_type = str(active_profile["provider_type"])
        model = str(active_profile.get("model") or "mock-chat-v1")
        temp = (
            float(temperature)
            if temperature is not None
            else float(
                active_profile.get("temperature")
                if active_profile.get("temperature") is not None
                else 0.2
            )
        )
        max_tok = (
            int(max_tokens)
            if max_tokens is not None
            else int(active_profile.get("max_tokens") or 2048)
        )
        timeout_s = float(active_profile.get("timeout_s") or 60.0)
        norm_messages = _normalize_messages(messages)
        trace_messages = _sanitize_messages_for_trace(norm_messages)

        span_cm = (
            parent_span.child(
                "llm.stream",
                "llm",
                provider=provider_type,
                model=model,
                inputs={"messages": trace_messages},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "llm.stream",
                "llm",
                provider=provider_type,
                model=model,
                inputs={"messages": trace_messages},
            )
        )

        extra = active_profile.get("extra") if isinstance(active_profile.get("extra"), dict) else {}
        api_key = str(active_profile.get("api_key", ""))
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None

        async with span_cm as span:
            accumulated: list[str] = []
            prompt_tokens = sum(_estimate_tokens(m["content"]) for m in norm_messages)
            completion_tokens = 0
            total_tokens = 0
            try:
                if provider_type == "mock":
                    mock_resp = self._complete_mock(
                        norm_messages, model=model, start_perf=time.perf_counter()
                    )
                    words = mock_resp.content.split(" ")
                    for idx, word in enumerate(words):
                        piece = word if idx == len(words) - 1 else f"{word} "
                        accumulated.append(piece)
                        yield LLMStreamChunk(delta=piece, done=False)
                    usage = {
                        "prompt_tokens": mock_resp.prompt_tokens,
                        "completion_tokens": mock_resp.completion_tokens,
                        "total_tokens": mock_resp.total_tokens,
                    }
                    span.set_usage(**usage, provider=provider_type, model=model)
                    span.set_outputs({"content": mock_resp.content})
                    yield LLMStreamChunk(delta="", done=True, usage=usage)
                    return

                base_url = str(active_profile.get("base_url", "")).rstrip("/")
                if not base_url:
                    pid = active_profile.get("id")
                    raise ProviderError(f"LLM profile '{pid}' has empty base_url.")

                if provider_type == "openai_compat" or (
                    provider_type == "ollama" and base_url.endswith("/v1")
                ):
                    async for chunk in self._stream_openai_compat(
                        norm_messages,
                        base_url=base_url,
                        api_key=api_key,
                        model=model,
                        temperature=temp,
                        max_tokens=max_tok,
                        timeout_s=timeout_s,
                        extra_headers=extra_headers,
                    ):
                        if chunk.delta:
                            accumulated.append(chunk.delta)
                        if chunk.usage:
                            prompt_tokens = int(chunk.usage.get("prompt_tokens") or prompt_tokens)
                            completion_tokens = int(
                                chunk.usage.get("completion_tokens") or completion_tokens
                            )
                            total_tokens = int(
                                chunk.usage.get("total_tokens")
                                or (prompt_tokens + completion_tokens)
                            )
                        yield chunk
                elif provider_type == "ollama":
                    async for chunk in self._stream_ollama_native(
                        norm_messages,
                        base_url=base_url,
                        model=model,
                        temperature=temp,
                        max_tokens=max_tok,
                        timeout_s=timeout_s,
                        api_key=api_key,
                        extra_headers=extra_headers,
                    ):
                        if chunk.delta:
                            accumulated.append(chunk.delta)
                        if chunk.usage:
                            prompt_tokens = int(chunk.usage.get("prompt_tokens") or prompt_tokens)
                            completion_tokens = int(
                                chunk.usage.get("completion_tokens") or completion_tokens
                            )
                            total_tokens = int(
                                chunk.usage.get("total_tokens")
                                or (prompt_tokens + completion_tokens)
                            )
                        yield chunk
                else:
                    raise ProviderError(f"Unsupported LLM provider_type '{provider_type}'.")

                full_text = "".join(accumulated)
                if completion_tokens == 0:
                    completion_tokens = _estimate_tokens(full_text)
                if total_tokens == 0:
                    total_tokens = prompt_tokens + completion_tokens
                span.set_usage(
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    provider=provider_type,
                    model=model,
                )
                span.set_outputs({"content": full_text})
            except ProviderError:
                raise
            except Exception as exc:
                safe_msg = scrub_error_text(
                    str(exc), api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"LLM streaming failed for '{provider_type}': {safe_msg}",
                    details={"provider": provider_type, "model": model},
                ) from exc

    async def test_connection(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "mock-chat-v1")
        try:
            resp = await self.complete(
                [LLMMessage(role="user", content="Reply with OK")],
                profile=profile,
                max_tokens=16,
            )
            return {
                "healthy": True,
                "latency_ms": resp.latency_ms,
                "message": f"LLM connection verified ({resp.provider} · {resp.model}).",
                "model": resp.model,
            }
        except ProviderError as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": exc.message,
                "model": model,
            }

    @staticmethod
    def _complete_mock(
        messages: list[dict[str, Any]],
        *,
        model: str,
        start_perf: float,
    ) -> LLMResponse:
        last_user = next(
            (_content_to_text(m["content"]) for m in reversed(messages) if m["role"] == "user"),
            "",
        )
        prompt_text = "\n".join(_content_to_text(m["content"]) for m in messages)
        content = f"[mock:{model}] {last_user}".strip()
        p_tok = _estimate_tokens(prompt_text)
        c_tok = _estimate_tokens(content)
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return LLMResponse(
            content=content,
            model=model,
            provider="mock",
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=p_tok + c_tok,
            latency_ms=latency_ms,
        )

    @staticmethod
    async def _complete_openai_compat(
        messages: list[dict[str, Any]],
        *,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        response_format: dict[str, Any] | None,
        provider_label: str,
        start_perf: float,
        extra_headers: dict[str, Any] | None = None,
    ) -> LLMResponse:
        clean_base = base_url.rstrip("/")
        if not clean_base:
            raise ProviderError("OpenAI-compatible base_url is required.")
        url = f"{clean_base}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        async with httpx.AsyncClient(
            timeout=timeout_s,
            trust_env=not should_bypass_proxy(url),
        ) as client:
            response = await client.post(url, headers=headers, json=payload)

        if response.status_code >= 400:
            safe_body = scrub_error_text(
                response.text[:300], api_key=api_key, extra_headers=extra_headers
            )
            raise ProviderError(
                f"Upstream LLM HTTP {response.status_code}: {safe_body}",
                details={"status_code": response.status_code, "provider": provider_label},
            )

        data = response.json()
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("Upstream LLM returned no choices.")
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "")
        finish_reason = str(choices[0].get("finish_reason") or "stop")
        raw_usage = data.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        p_tok = int(usage.get("prompt_tokens") or _estimate_tokens(str(messages)))
        c_tok = int(usage.get("completion_tokens") or _estimate_tokens(content))
        t_tok = int(usage.get("total_tokens") or (p_tok + c_tok))
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return LLMResponse(
            content=content,
            model=str(data.get("model") or model),
            provider=provider_label,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            latency_ms=latency_ms,
            finish_reason=finish_reason,
        )

    @staticmethod
    async def _complete_ollama_native(
        messages: list[dict[str, Any]],
        *,
        base_url: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        start_perf: float,
        api_key: str = "",
        extra_headers: dict[str, Any] | None = None,
    ) -> LLMResponse:
        clean_base = base_url.rstrip("/")
        if not clean_base:
            raise ProviderError("Ollama base_url is required.")
        url = f"{clean_base}/api/chat"
        ollama_messages = _to_ollama_messages(messages)
        payload = {
            "model": model,
            "messages": ollama_messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        async with httpx.AsyncClient(
            timeout=timeout_s,
            trust_env=not should_bypass_proxy(url),
        ) as client:
            response = await client.post(url, json=payload)

        if response.status_code >= 400:
            safe_body = scrub_error_text(
                response.text[:300], api_key=api_key, extra_headers=extra_headers
            )
            raise ProviderError(
                f"Ollama HTTP {response.status_code}: {safe_body}",
                details={"status_code": response.status_code, "provider": "ollama"},
            )

        data = response.json()
        content = str((data.get("message") or {}).get("content") or "")
        fallback_prompt = "\n".join(_content_to_text(m["content"]) for m in messages)
        p_tok = int(data.get("prompt_eval_count") or _estimate_tokens(fallback_prompt))
        c_tok = int(data.get("eval_count") or _estimate_tokens(content))
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return LLMResponse(
            content=content,
            model=str(data.get("model") or model),
            provider="ollama",
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=p_tok + c_tok,
            latency_ms=latency_ms,
        )

    @staticmethod
    async def _stream_openai_compat(
        messages: list[dict[str, Any]],
        *,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        extra_headers: dict[str, Any] | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        url = f"{base_url}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        async with (
            httpx.AsyncClient(
                timeout=timeout_s,
                trust_env=not should_bypass_proxy(url),
            ) as client,
            client.stream("POST", url, headers=headers, json=payload) as response,
        ):
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", errors="replace")
                safe_body = scrub_error_text(
                    body[:300], api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"Upstream LLM stream HTTP {response.status_code}: {safe_body}"
                )
            last_usage: dict[str, int] | None = None
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    yield LLMStreamChunk(delta="", done=True, usage=last_usage)
                    return
                data = json.loads(raw)
                u = data.get("usage")
                if isinstance(u, dict) and u:
                    p_tok = int(u.get("prompt_tokens") or 0)
                    c_tok = int(u.get("completion_tokens") or 0)
                    t_tok = int(u.get("total_tokens") or (p_tok + c_tok))
                    last_usage = {
                        "prompt_tokens": p_tok,
                        "completion_tokens": c_tok,
                        "total_tokens": t_tok,
                    }
                choices = data.get("choices") or []
                if choices:
                    delta = str((choices[0].get("delta") or {}).get("content") or "")
                    if delta:
                        yield LLMStreamChunk(delta=delta, done=False)
            yield LLMStreamChunk(delta="", done=True, usage=last_usage)

    @staticmethod
    async def _stream_ollama_native(
        messages: list[dict[str, Any]],
        *,
        base_url: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        api_key: str = "",
        extra_headers: dict[str, Any] | None = None,
    ) -> AsyncIterator[LLMStreamChunk]:
        url = f"{base_url}/api/chat"
        ollama_messages = _to_ollama_messages(messages)
        payload = {
            "model": model,
            "messages": ollama_messages,
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        async with (
            httpx.AsyncClient(
                timeout=timeout_s,
                trust_env=not should_bypass_proxy(url),
            ) as client,
            client.stream("POST", url, json=payload) as response,
        ):
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", errors="replace")
                safe_body = scrub_error_text(
                    body[:300], api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"Ollama stream HTTP {response.status_code}: {safe_body}"
                )
            async for line in response.aiter_lines():
                if not line:
                    continue
                data = json.loads(line)
                delta = str((data.get("message") or {}).get("content") or "")
                done = bool(data.get("done", False))
                usage = None
                if done:
                    p_tok = int(data.get("prompt_eval_count") or 0)
                    c_tok = int(data.get("eval_count") or 0)
                    usage = {
                        "prompt_tokens": p_tok,
                        "completion_tokens": c_tok,
                        "total_tokens": p_tok + c_tok,
                    }
                yield LLMStreamChunk(delta=delta, done=done, usage=usage)
                if done:
                    return
