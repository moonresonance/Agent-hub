"""Pluggable OCR provider interface and M1 adapters (mock, http_custom, vision_llm)."""

from __future__ import annotations

import base64
import inspect
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.errors import ProviderError
from app.core.logging import scrub_error_text
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.llm_client import LLMClient
from app.providers.registry import ProviderRegistry, should_bypass_proxy


@dataclass(slots=True)
class OCRBlock:
    text: str
    confidence: float
    page: int = 1


@dataclass(slots=True)
class OCRResult:
    text: str
    blocks: list[OCRBlock] = field(default_factory=list)
    mean_confidence: float = 0.0
    engine: str = "mock"
    latency_ms: float = 0.0
    char_count: int = 0


class BaseOCRProvider(ABC):
    """Abstract OCR provider contract extended in M2 by local RapidOCR/PyPDF/Tesseract."""

    name: str = "base"

    @abstractmethod
    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        """Extract text blocks and confidence from raw file bytes."""

    @abstractmethod
    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        """Verify provider readiness."""


class MockOCRProvider(BaseOCRProvider):
    name = "mock"

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        start_perf = time.perf_counter()
        text = ""
        if mime_type.startswith("text/") or filename.lower().endswith((".txt", ".md")):
            text = content_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            text = f"[mock-ocr] Extracted text from {filename} ({len(content_bytes)} bytes)"
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        blocks = [OCRBlock(text=text, confidence=0.98, page=1)]
        return OCRResult(
            text=text,
            blocks=blocks,
            mean_confidence=0.98,
            engine="mock",
            latency_ms=latency_ms,
            char_count=len(text),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        return {
            "healthy": True,
            "latency_ms": 0.1,
            "message": "Offline mock OCR provider ready.",
            "model": str(profile.get("model") or "mock-ocr-v1"),
        }


class HttpCustomOCRProvider(BaseOCRProvider):
    name = "http_custom"

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        endpoint_url = str(profile.get("endpoint_url") or profile.get("base_url") or "").strip()
        if not endpoint_url:
            raise ProviderError("http_custom OCR profile requires endpoint_url.")
        extra = profile.get("extra") if isinstance(profile.get("extra"), dict) else {}
        api_key = str(profile.get("api_key") or "")
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None
        headers: dict[str, str] = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        start_perf = time.perf_counter()
        try:
            timeout_s = float(profile.get("timeout_s", 60.0))
            async with httpx.AsyncClient(
                timeout=timeout_s,
                trust_env=not should_bypass_proxy(endpoint_url),
            ) as client:
                response = await client.post(
                    endpoint_url,
                    headers=headers,
                    files={"file": (filename, content_bytes, mime_type)},
                    data={"languages": languages},
                )

            if response.status_code >= 400:
                safe_body = scrub_error_text(
                    response.text[:300], api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"HTTP OCR endpoint returned {response.status_code}: {safe_body}",
                    details={"status_code": response.status_code, "provider": "http_custom"},
                )

            data = response.json()
            if not isinstance(data, dict):
                raise ProviderError(
                    "HTTP OCR endpoint returned a non-object JSON payload.",
                    details={"provider": "http_custom"},
                )
            raw_blocks = data.get("blocks") or []
            blocks = [
                OCRBlock(
                    text=str(b.get("text") or ""),
                    confidence=float(
                        b.get("confidence") if b.get("confidence") is not None else 0.9
                    ),
                    page=int(b.get("page") or 1),
                )
                for b in raw_blocks
                if isinstance(b, dict)
            ]
            text = str(data.get("text") or "\n".join(b.text for b in blocks)).strip()
            if not blocks and text:
                blocks = [OCRBlock(text=text, confidence=float(data.get("mean_confidence", 0.9)))]
            mean_conf = float(
                data.get("mean_confidence")
                or (sum(b.confidence for b in blocks) / len(blocks) if blocks else 0.0)
            )
        except ProviderError:
            raise
        except Exception as exc:
            detail_msg = str(exc) or type(exc).__name__
            raise ProviderError(
                scrub_error_text(
                    f"OCR provider '{self.name}' failed: {detail_msg}",
                    api_key=api_key,
                    extra_headers=extra_headers,
                ),
                details={"provider": self.name, "model": str(profile.get("model") or self.name)},
            ) from exc

        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return OCRResult(
            text=text,
            blocks=blocks,
            mean_confidence=round(mean_conf, 4),
            engine="http_custom",
            latency_ms=latency_ms,
            char_count=len(text),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        sample = b"\x89PNG\r\n\x1a\n"
        try:
            res = await self.extract(
                sample,
                filename="probe.png",
                mime_type="image/png",
                languages=str(profile.get("languages") or "ch,en"),
                profile=profile,
            )
            return {
                "healthy": True,
                "latency_ms": res.latency_ms,
                "message": "Custom HTTP OCR endpoint verified.",
                "model": str(profile.get("model") or "http_custom"),
            }
        except ProviderError as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": exc.message,
                "model": str(profile.get("model") or "http_custom"),
            }


_VALID_1X1_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


class VisionLLMOCRProvider(BaseOCRProvider):
    name = "vision_llm"

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        languages: str,
        profile: dict[str, Any],
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        start_perf = time.perf_counter()
        b64 = base64.b64encode(content_bytes).decode("ascii")
        prompt = (
            f"Extract all visible text verbatim from {filename} "
            f"(languages={languages}, mime={mime_type})."
        )
        if mime_type.startswith("image/"):
            message_content: str | list[dict[str, Any]] = [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                },
            ]
        else:
            message_content = f"{prompt} payload_b64_len={len(b64)}"

        llm_profile = None
        if profile.get("endpoint_url") or profile.get("base_url"):
            llm_profile = {
                "id": profile.get("id", "ocr-vision"),
                "provider_type": "openai_compat",
                "base_url": profile.get("endpoint_url") or profile.get("base_url") or "",
                "api_key": profile.get("api_key") or "",
                "model": profile.get("model") or "gpt-4o-mini",
                "temperature": 0.0,
                "max_tokens": 2048,
                "timeout_s": profile.get("timeout_s", 60.0),
                "extra": profile.get("extra") or {},
            }
        resp = await self.llm_client.complete(
            [{"role": "user", "content": message_content}],
            profile=llm_profile,
            parent_span=parent_span,
        )
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        blocks = [OCRBlock(text=resp.content, confidence=0.92, page=1)] if resp.content else []
        return OCRResult(
            text=resp.content,
            blocks=blocks,
            mean_confidence=0.92 if resp.content else 0.0,
            engine="vision_llm",
            latency_ms=latency_ms,
            char_count=len(resp.content),
        )

    async def health_check(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "vision-llm")
        try:
            res = await self.extract(
                _VALID_1X1_PNG,
                filename="probe.png",
                mime_type="image/png",
                languages="ch,en",
                profile=profile,
            )
            return {
                "healthy": True,
                "latency_ms": res.latency_ms,
                "message": f"Vision LLM OCR verified ({model}).",
                "model": model,
            }
        except ProviderError as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": exc.message,
                "model": model,
            }


class OCRClient:
    """Facade routing OCR extraction and connection checks to registered OCR adapters."""

    def __init__(
        self,
        registry: ProviderRegistry,
        tracer: ObservabilityService,
        llm_client: LLMClient,
    ) -> None:
        self.registry = registry
        self.tracer = tracer
        self._providers: dict[str, BaseOCRProvider] = {
            "mock": MockOCRProvider(),
            "http_custom": HttpCustomOCRProvider(),
            "vision_llm": VisionLLMOCRProvider(llm_client),
        }

    def register_provider(self, provider: BaseOCRProvider) -> None:
        self._providers[provider.name] = provider

    def available_engines(self) -> list[str]:
        return sorted(self._providers.keys())

    async def extract(
        self,
        content_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        engine: str | None = None,
        languages: str | None = None,
        profile: dict[str, Any] | None = None,
        parent_span: SpanHandle | None = None,
    ) -> OCRResult:
        active_profile = profile or await self.registry.get_active_profile("ocr")
        resolved_engine = engine or str(active_profile["provider_type"])
        resolved_langs = languages or str(active_profile.get("languages") or "ch,en")
        adapter = self._providers.get(resolved_engine)
        if adapter is None:
            raise ProviderError(
                f"OCR engine '{resolved_engine}' is not registered in this runtime.",
                details={"available_engines": self.available_engines()},
            )

        extra = active_profile.get("extra") if isinstance(active_profile.get("extra"), dict) else {}
        api_key = str(active_profile.get("api_key") or "")
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None
        model = str(active_profile.get("model") or resolved_engine)
        span_cm = (
            parent_span.child(
                "ocr.extract",
                "ocr",
                provider=resolved_engine,
                model=model,
                inputs={"filename": filename, "mime_type": mime_type, "languages": resolved_langs},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "ocr.extract",
                "ocr",
                provider=resolved_engine,
                model=model,
                inputs={"filename": filename, "mime_type": mime_type, "languages": resolved_langs},
            )
        )
        async with span_cm as span:
            try:
                extract_kwargs: dict[str, Any] = {}
                if "parent_span" in inspect.signature(adapter.extract).parameters:
                    extract_kwargs["parent_span"] = span
                result = await adapter.extract(
                    content_bytes,
                    filename=filename,
                    mime_type=mime_type,
                    languages=resolved_langs,
                    profile=active_profile,
                    **extract_kwargs,
                )
                span.set_outputs(
                    {
                        "engine": result.engine,
                        "char_count": result.char_count,
                        "mean_confidence": result.mean_confidence,
                    }
                )
                return result
            except ProviderError as exc:
                span.set_error(exc.message)
                raise
            except Exception as exc:
                detail_msg = str(exc) or type(exc).__name__
                safe_msg = scrub_error_text(
                    f"OCR provider '{resolved_engine}' failed: {detail_msg}",
                    api_key=api_key,
                    extra_headers=extra_headers,
                )
                span.set_error(safe_msg)
                raise ProviderError(
                    safe_msg,
                    details={"provider": resolved_engine, "model": model},
                ) from exc

    async def test_connection(self, profile: dict[str, Any]) -> dict[str, Any]:
        engine = str(profile.get("provider_type") or "mock")
        adapter = self._providers.get(engine)
        if adapter is None:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": f"OCR engine '{engine}' is not registered.",
                "model": str(profile.get("model") or engine),
            }
        return await adapter.health_check(profile)
