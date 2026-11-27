"""Unified Embedding client supporting openai_compat, ollama, and local_deterministic."""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np

from app.core.errors import ProviderError
from app.core.logging import scrub_error_text
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.registry import ProviderRegistry, should_bypass_proxy

_FEATURE_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+|[A-Za-z0-9_]+")
_CJK_ONLY_RE = re.compile(r"^[\u4e00-\u9fff\u3400-\u4dbf]+$")
_ASCII_WORD_RE = re.compile(r"[a-z0-9_]+")

# Bilingual concept/synonym clusters for offline semantic paraphrase support
# under local_deterministic when surface lexical FTS5 tokens do not overlap.
_CONCEPT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "semantic": (
        "semantic",
        "meaning",
        "vector",
        "embedding",
        "embeddings",
        "cosine",
        "similarity",
        "paraphrase",
        "dense",
        "语义",
        "向量",
        "嵌入",
        "相似",
        "余弦",
    ),
    "search": (
        "search",
        "retrieve",
        "retrieval",
        "lookup",
        "query",
        "find",
        "fetch",
        "rag",
        "bm25",
        "rrf",
        "检索",
        "搜索",
        "查询",
        "召回",
        "查找",
    ),
    "ocr": (
        "ocr",
        "scan",
        "scanned",
        "image",
        "photo",
        "picture",
        "recognize",
        "recognition",
        "extract",
        "extraction",
        "pdf",
        "识别",
        "提取",
        "扫描",
        "图片",
        "图像",
        "文字提取",
    ),
    "context": (
        "context",
        "session",
        "memory",
        "window",
        "compact",
        "compaction",
        "summarize",
        "summary",
        "pin",
        "pinned",
        "attachment",
        "turn",
        "turns",
        "上下文",
        "会话",
        "记忆",
        "窗口",
        "压缩",
        "摘要",
        "置顶",
    ),
    "wiki": (
        "wiki",
        "knowledge",
        "document",
        "documents",
        "chunk",
        "chunks",
        "corpus",
        "index",
        "reindex",
        "知识库",
        "文档",
        "分块",
        "索引",
    ),
    "workflow": (
        "workflow",
        "orchestrate",
        "orchestration",
        "pipeline",
        "dag",
        "node",
        "step",
        "工作流",
        "编排",
        "流水线",
        "节点",
    ),
    "tool": (
        "tool",
        "tools",
        "mcp",
        "function",
        "plugin",
        "call",
        "invoke",
        "protocol",
        "工具",
        "调用",
        "协议",
    ),
    "latency": (
        "latency",
        "speed",
        "fast",
        "faster",
        "slow",
        "performance",
        "response",
        "delay",
        "throughput",
        "optimize",
        "optimization",
        "延迟",
        "耗时",
        "速度",
        "性能",
        "响应",
        "优化",
    ),
    "database": (
        "database",
        "sqlite",
        "fts5",
        "storage",
        "persist",
        "persistence",
        "sql",
        "数据库",
        "存储",
        "持久化",
    ),
    "observability": (
        "trace",
        "tracing",
        "telemetry",
        "monitor",
        "monitoring",
        "langsmith",
        "usage",
        "监控",
        "追踪",
        "用量",
        "链路",
    ),
}


@dataclass(slots=True)
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    provider: str
    dimensions: int
    prompt_tokens: int
    total_tokens: int
    latency_ms: float


def _deterministic_embed(text: str, dim: int) -> list[float]:
    """Deterministic L2-normalized float32 vector via CJK/ASCII n-gram + concept hashing."""
    vec = np.zeros(dim, dtype=np.float32)
    features: list[str] = []
    for seg in _FEATURE_RE.findall(text):
        if _CJK_ONLY_RE.match(seg):
            chars = list(seg)
            for idx, ch in enumerate(chars):
                features.append(ch)
                if idx + 1 < len(chars):
                    features.append(f"{ch}{chars[idx + 1]}")
        else:
            lowered = seg.lower()
            features.append(lowered)
            if len(lowered) >= 4:
                for i in range(len(lowered) - 2):
                    features.append(lowered[i : i + 3])

    lowered_text = text.lower()
    ascii_words = set(_ASCII_WORD_RE.findall(lowered_text))
    for concept, synonyms in _CONCEPT_SYNONYMS.items():
        matched = False
        for term in synonyms:
            if term.isascii():
                if term in ascii_words:
                    matched = True
                    break
            elif term in text:
                matched = True
                break
        if matched:
            concept_tok = f"__concept:{concept}__"
            features.extend([concept_tok, concept_tok, concept_tok])

    if not features:
        features = [text or "empty"]

    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign

    norm = float(np.linalg.norm(vec))
    if norm > 0.0:
        vec /= norm
    else:
        vec[0] = 1.0
    return vec.astype(np.float32).tolist()


class EmbeddingClient:
    """Async embedding client delegating to the active SQLite embedding profile."""

    def __init__(self, registry: ProviderRegistry, tracer: ObservabilityService) -> None:
        self.registry = registry
        self.tracer = tracer

    async def embed(
        self,
        texts: list[str],
        *,
        profile: dict[str, Any] | None = None,
        parent_span: SpanHandle | None = None,
    ) -> EmbeddingResult:
        active_profile = profile or await self.registry.get_active_profile("embedding")
        provider_type = str(active_profile["provider_type"])
        model = str(active_profile.get("model") or "local-hash-384")
        raw_dim = active_profile.get("dimensions")
        configured_dim: int | None = None
        if raw_dim is not None and raw_dim != "":
            parsed_dim = int(raw_dim)
            if parsed_dim > 0:
                configured_dim = parsed_dim
        dim = configured_dim or 384
        timeout_s = float(active_profile.get("timeout_s", 30.0))
        extra = active_profile.get("extra") if isinstance(active_profile.get("extra"), dict) else {}
        api_key = str(active_profile.get("api_key", ""))
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None

        if not texts:
            return EmbeddingResult(
                vectors=[],
                model=model,
                provider=provider_type,
                dimensions=dim,
                prompt_tokens=0,
                total_tokens=0,
                latency_ms=0.0,
            )

        span_cm = (
            parent_span.child(
                "embedding.embed",
                "embedding",
                provider=provider_type,
                model=model,
                inputs={"count": len(texts)},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "embedding.embed",
                "embedding",
                provider=provider_type,
                model=model,
                inputs={"count": len(texts)},
            )
        )

        start_perf = time.perf_counter()
        async with span_cm as span:
            try:
                if provider_type == "local_deterministic":
                    vectors = [_deterministic_embed(t, dim) for t in texts]
                    tok = sum(max(1, len(t) // 4) for t in texts)
                    latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
                    result = EmbeddingResult(
                        vectors=vectors,
                        model=model,
                        provider="local_deterministic",
                        dimensions=dim,
                        prompt_tokens=tok,
                        total_tokens=tok,
                        latency_ms=latency_ms,
                    )
                elif provider_type == "openai_compat":
                    result = await self._embed_openai_compat(
                        texts,
                        base_url=str(active_profile.get("base_url", "")),
                        api_key=api_key,
                        model=model,
                        timeout_s=timeout_s,
                        provider_label="openai_compat",
                        start_perf=start_perf,
                        dimensions=configured_dim,
                        extra_headers=extra_headers,
                    )
                elif provider_type == "ollama":
                    base_url = str(active_profile.get("base_url", "")).rstrip("/")
                    if base_url.endswith("/v1"):
                        result = await self._embed_openai_compat(
                            texts,
                            base_url=base_url,
                            api_key=api_key,
                            model=model,
                            timeout_s=timeout_s,
                            provider_label="ollama",
                            start_perf=start_perf,
                            dimensions=configured_dim,
                            extra_headers=extra_headers,
                        )
                    else:
                        result = await self._embed_ollama_native(
                            texts,
                            base_url=base_url,
                            model=model,
                            timeout_s=timeout_s,
                            start_perf=start_perf,
                            dimensions=configured_dim,
                            api_key=api_key,
                            extra_headers=extra_headers,
                        )
                else:
                    raise ProviderError(
                        f"Unsupported embedding provider_type '{provider_type}'."
                    )

                span.set_usage(
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=0,
                    total_tokens=result.total_tokens,
                    provider=provider_type,
                    model=result.model,
                )
                span.set_outputs(
                    {"count": len(result.vectors), "dimensions": result.dimensions}
                )
                return result
            except ProviderError:
                raise
            except Exception as exc:
                safe_msg = scrub_error_text(
                    str(exc), api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"Embedding provider '{provider_type}' failed: {safe_msg}",
                    details={"provider": provider_type, "model": model},
                ) from exc

    async def test_connection(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "local-hash-384")
        try:
            res = await self.embed(["agent-hub embedding probe"], profile=profile)
            return {
                "healthy": True,
                "latency_ms": res.latency_ms,
                "message": (
                    f"Embedding verified ({res.provider} · {res.model}, dim={res.dimensions})."
                ),
                "model": res.model,
            }
        except ProviderError as exc:
            return {
                "healthy": False,
                "latency_ms": 0.0,
                "message": exc.message,
                "model": model,
            }

    @staticmethod
    async def _embed_openai_compat(
        texts: list[str],
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_s: float,
        provider_label: str,
        start_perf: float,
        dimensions: int | None = None,
        extra_headers: dict[str, Any] | None = None,
    ) -> EmbeddingResult:
        clean_base = base_url.rstrip("/")
        if not clean_base:
            raise ProviderError("Embedding base_url is required.")
        url = f"{clean_base}/embeddings"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {"model": model, "input": texts}
        if dimensions is not None:
            payload["dimensions"] = dimensions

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
                f"Upstream embedding HTTP {response.status_code}: {safe_body}",
                details={"status_code": response.status_code, "provider": provider_label},
            )

        data = response.json()
        items = sorted(data.get("data") or [], key=lambda item: int(item.get("index") or 0))
        if not items:
            raise ProviderError("Upstream embedding returned empty data.")
        vectors = [
            np.asarray(item["embedding"], dtype=np.float32).tolist() for item in items
        ]
        dim = len(vectors[0])
        raw_usage = data.get("usage")
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        p_tok = int(usage.get("prompt_tokens") or sum(max(1, len(t) // 4) for t in texts))
        t_tok = int(usage.get("total_tokens") or p_tok)
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return EmbeddingResult(
            vectors=vectors,
            model=str(data.get("model") or model),
            provider=provider_label,
            dimensions=dim,
            prompt_tokens=p_tok,
            total_tokens=t_tok,
            latency_ms=latency_ms,
        )

    @staticmethod
    async def _embed_ollama_native(
        texts: list[str],
        *,
        base_url: str,
        model: str,
        timeout_s: float,
        start_perf: float,
        dimensions: int | None = None,
        api_key: str = "",
        extra_headers: dict[str, Any] | None = None,
    ) -> EmbeddingResult:
        clean_base = base_url.rstrip("/")
        if not clean_base:
            raise ProviderError("Ollama base_url is required.")
        url = f"{clean_base}/api/embed"
        payload: dict[str, Any] = {"model": model, "input": texts}
        if dimensions is not None:
            payload["dimensions"] = dimensions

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
                f"Ollama embed HTTP {response.status_code}: {safe_body}",
                details={"status_code": response.status_code, "provider": "ollama"},
            )

        data = response.json()
        raw_vecs = data.get("embeddings")
        if raw_vecs is None and data.get("embedding") is not None:
            raw_vecs = [data["embedding"]]
        if not raw_vecs:
            raise ProviderError("Ollama embed returned no embeddings.")

        vectors = [np.asarray(v, dtype=np.float32).tolist() for v in raw_vecs]
        dim = len(vectors[0])
        tok = int(data.get("prompt_eval_count") or sum(max(1, len(t) // 4) for t in texts))
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return EmbeddingResult(
            vectors=vectors,
            model=str(data.get("model") or model),
            provider="ollama",
            dimensions=dim,
            prompt_tokens=tok,
            total_tokens=tok,
            latency_ms=latency_ms,
        )
