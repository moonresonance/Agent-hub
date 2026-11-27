"""Unified hot-swappable Reranker client supporting local_lexical and HTTP APIs."""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.errors import ProviderError
from app.core.logging import scrub_error_text
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.registry import ProviderRegistry, should_bypass_proxy

_SEGMENT_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]+|[A-Za-z0-9_]+")
_CJK_RE = re.compile(r"^[\u4e00-\u9fff\u3400-\u4dbf]+$")


@dataclass(slots=True)
class RerankHit:
    index: int
    score: float


@dataclass(slots=True)
class RerankResult:
    results: list[RerankHit]
    model: str
    provider: str
    prompt_tokens: int
    total_tokens: int
    latency_ms: float


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4 + text.count(" "))


def _extract_weighted_terms(text: str) -> dict[str, float]:
    """Extract CJK unigrams/bigrams and lowercase ASCII terms with base weights."""
    weights: dict[str, float] = {}
    for segment in _SEGMENT_RE.findall(text or ""):
        if _CJK_RE.match(segment):
            chars = list(segment)
            for idx, ch in enumerate(chars):
                weights[ch] = max(weights.get(ch, 0.0), 1.0)
                if idx + 1 < len(chars):
                    bigram = f"{ch}{chars[idx + 1]}"
                    weights[bigram] = max(weights.get(bigram, 0.0), 2.0)
        else:
            tok = segment.lower()
            base_w = 2.0 if len(tok) >= 2 else 1.0
            weights[tok] = max(weights.get(tok, 0.0), base_w)
    if not weights and (text or "").strip():
        for ch in text.strip().lower():
            if not ch.isspace():
                weights[ch] = 1.0
    return weights


def _scrub_error_text(
    text: str,
    *,
    api_key: str = "",
    extra_headers: dict[str, Any] | None = None,
) -> str:
    return scrub_error_text(text, api_key=api_key, extra_headers=extra_headers)


def _resolve_cohere_or_jina_url(base_url: str, endpoint_url: str, provider_type: str) -> str:
    explicit = endpoint_url.strip()
    if explicit:
        return explicit
    clean = base_url.strip().rstrip("/")
    if not clean:
        raise ProviderError(f"Rerank provider '{provider_type}' requires base_url or endpoint_url.")
    if clean.endswith("/rerank"):
        return clean
    if clean.endswith(("/v1", "/v2")):
        return f"{clean}/rerank"
    return f"{clean}/v1/rerank"


def _resolve_bge_url(base_url: str, endpoint_url: str) -> str:
    explicit = endpoint_url.strip()
    if explicit:
        return explicit
    clean = base_url.strip().rstrip("/")
    if not clean:
        raise ProviderError("Rerank provider 'bge_http' requires base_url or endpoint_url.")
    if clean.endswith("/rerank"):
        return clean
    return f"{clean}/rerank"


def _resolve_custom_url(base_url: str, endpoint_url: str) -> str:
    resolved = (endpoint_url or base_url).strip()
    if not resolved:
        raise ProviderError("Rerank provider 'http_custom' requires endpoint_url or base_url.")
    return resolved


def _parse_float_score(raw_val: Any, provider_type: str) -> float:
    if isinstance(raw_val, bool):
        raise ProviderError(f"Rerank provider '{provider_type}' returned boolean score.")
    try:
        val = float(raw_val)
    except (TypeError, ValueError) as exc:
        raise ProviderError(
            f"Rerank provider '{provider_type}' returned non-numeric score."
        ) from exc
    if not math.isfinite(val):
        raise ProviderError(f"Rerank provider '{provider_type}' returned non-finite score.")
    return val


def _parse_rerank_items(
    raw_items: list[Any],
    doc_count: int,
    provider_type: str,
) -> list[RerankHit]:
    best_by_idx: dict[int, float] = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise ProviderError(
                f"Rerank provider '{provider_type}' returned malformed result entry."
            )
        raw_idx = entry.get("index")
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            raise ProviderError(
                f"Rerank provider '{provider_type}' returned invalid index {raw_idx!r}."
            )
        if raw_idx < 0 or raw_idx >= doc_count:
            raise ProviderError(
                f"Rerank provider '{provider_type}' returned out-of-range index {raw_idx} "
                f"for {doc_count} documents."
            )
        raw_score = entry.get("relevance_score")
        if raw_score is None:
            raw_score = entry.get("score")
        if raw_score is None:
            raise ProviderError(
                f"Rerank provider '{provider_type}' result missing relevance_score/score."
            )
        score = _parse_float_score(raw_score, provider_type)
        if raw_idx not in best_by_idx or score > best_by_idx[raw_idx]:
            best_by_idx[raw_idx] = score

    hits = [RerankHit(index=idx, score=sc) for idx, sc in best_by_idx.items()]
    hits.sort(key=lambda h: (-h.score, h.index))
    return hits


def _parse_flexible_rerank_response(
    data: Any,
    doc_count: int,
    provider_type: str,
) -> list[RerankHit]:
    if isinstance(data, list):
        return _parse_rerank_items(data, doc_count, provider_type)

    if isinstance(data, dict):
        if isinstance(data.get("results"), list):
            return _parse_rerank_items(data["results"], doc_count, provider_type)
        if isinstance(data.get("data"), list):
            return _parse_rerank_items(data["data"], doc_count, provider_type)
        if isinstance(data.get("scores"), list):
            scores_list = data["scores"]
            if not scores_list or len(scores_list) > doc_count:
                raise ProviderError(
                    f"Rerank provider '{provider_type}' returned invalid scores array length."
                )
            hits = [
                RerankHit(index=idx, score=_parse_float_score(val, provider_type))
                for idx, val in enumerate(scores_list)
            ]
            hits.sort(key=lambda h: (-h.score, h.index))
            return hits

    raise ProviderError(
        f"Rerank provider '{provider_type}' returned unexpected response format."
    )


def _extract_usage_tokens(data: Any) -> tuple[int, int]:
    if not isinstance(data, dict):
        return 0, 0
    usage = data.get("usage")
    if isinstance(usage, dict):
        prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        total = int(usage.get("total_tokens") or prompt)
        return max(0, prompt), max(0, total)
    meta = data.get("meta")
    if isinstance(meta, dict):
        tokens = meta.get("tokens")
        if isinstance(tokens, dict):
            inp = int(tokens.get("input_tokens") or 0)
            out = int(tokens.get("output_tokens") or 0)
            return max(0, inp), max(0, inp + out)
        billed = meta.get("billed_units")
        if isinstance(billed, dict):
            units = int(
                billed.get("input_tokens")
                or billed.get("search_units")
                or 0
            )
            return max(0, units), max(0, units)
    return 0, 0


class RerankerClient:
    """Async reranker client delegating to active or override SQLite rerank profile."""

    def __init__(self, registry: ProviderRegistry, tracer: ObservabilityService) -> None:
        self.registry = registry
        self.tracer = tracer

    async def rerank(
        self,
        query: str,
        documents: list[str],
        *,
        top_n: int | None = None,
        profile: dict[str, Any] | None = None,
        parent_span: SpanHandle | None = None,
    ) -> RerankResult:
        active_profile = profile or await self.registry.get_active_profile("rerank")
        provider_type = str(active_profile["provider_type"])
        model = str(active_profile.get("model") or "local-lexical-v1")
        timeout_s = float(active_profile.get("timeout_s", 30.0))

        if not documents:
            return RerankResult(
                results=[],
                model=model,
                provider=provider_type,
                prompt_tokens=0,
                total_tokens=0,
                latency_ms=0.0,
            )

        resolved_top_n = (
            min(len(documents), max(1, int(top_n))) if top_n is not None else len(documents)
        )

        span_inputs = {
            "query": query,
            "document_count": len(documents),
            "top_n": resolved_top_n,
        }
        span_cm = (
            parent_span.child(
                "wiki.rerank",
                "rerank",
                provider=provider_type,
                model=model,
                inputs=span_inputs,
            )
            if parent_span is not None
            else self.tracer.start_span(
                "wiki.rerank",
                "rerank",
                provider=provider_type,
                model=model,
                inputs=span_inputs,
            )
        )

        extra = active_profile.get("extra") if isinstance(active_profile.get("extra"), dict) else {}
        api_key = str(active_profile.get("api_key", ""))
        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else None

        start_perf = time.perf_counter()
        async with span_cm as span:
            try:
                if provider_type == "local_lexical":
                    result = self._rerank_local_lexical(
                        query,
                        documents,
                        top_n=resolved_top_n,
                        model=model,
                        start_perf=start_perf,
                    )
                elif provider_type in ("cohere_compat", "jina_compat", "bge_http", "http_custom"):
                    result = await self._rerank_http(
                        query,
                        documents,
                        top_n=resolved_top_n,
                        provider_type=provider_type,
                        base_url=str(active_profile.get("base_url", "")),
                        endpoint_url=str(active_profile.get("endpoint_url", "")),
                        api_key=api_key,
                        model=model,
                        timeout_s=timeout_s,
                        extra=extra,
                        start_perf=start_perf,
                    )
                else:
                    raise ProviderError(f"Unsupported rerank provider_type '{provider_type}'.")

                span.set_usage(
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=0,
                    total_tokens=result.total_tokens,
                    provider=provider_type,
                    model=result.model,
                )
                span.set_outputs(
                    {
                        "hit_count": len(result.results),
                        "top_score": result.results[0].score if result.results else None,
                    }
                )
                return result
            except ProviderError:
                raise
            except Exception as exc:
                safe_msg = _scrub_error_text(
                    str(exc), api_key=api_key, extra_headers=extra_headers
                )
                raise ProviderError(
                    f"Rerank provider '{provider_type}' failed: {safe_msg}",
                    details={"provider": provider_type, "model": model},
                ) from exc

    async def test_connection(self, profile: dict[str, Any]) -> dict[str, Any]:
        model = str(profile.get("model") or "local-lexical-v1")
        try:
            res = await self.rerank(
                "agent hub test",
                ["agent hub rerank probe", "unrelated text"],
                top_n=2,
                profile=profile,
            )
            return {
                "healthy": True,
                "latency_ms": res.latency_ms,
                "message": f"Reranker connection verified ({res.provider} · {res.model}).",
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
    def _rerank_local_lexical(
        query: str,
        documents: list[str],
        *,
        top_n: int,
        model: str,
        start_perf: float,
    ) -> RerankResult:
        clean_query = (query or "").strip()
        q_terms = _extract_weighted_terms(clean_query)
        doc_term_sets = [set(_extract_weighted_terms(doc).keys()) for doc in documents]
        n_docs = len(documents)

        df: Counter[str] = Counter()
        for terms in doc_term_sets:
            for t in terms:
                df[t] += 1

        term_idf_weights: dict[str, float] = {}
        total_q_weight = 0.0
        for term, base_w in q_terms.items():
            idf = math.log(1.0 + (n_docs + 1.0) / (df.get(term, 0) + 0.5))
            w = base_w * idf
            term_idf_weights[term] = w
            total_q_weight += w

        q_lower = clean_query.lower()
        hits: list[RerankHit] = []
        for idx, (doc, doc_terms) in enumerate(zip(documents, doc_term_sets, strict=True)):
            matched_weight = sum(
                w for term, w in term_idf_weights.items() if term in doc_terms
            )
            coverage = (matched_weight / total_q_weight) if total_q_weight > 0.0 else 0.0
            phrase_match = 1.0 if (len(q_lower) >= 2 and q_lower in (doc or "").lower()) else 0.0
            score = min(1.0, max(0.0, 0.8 * coverage + 0.2 * phrase_match))
            hits.append(RerankHit(index=idx, score=round(score, 6)))

        hits.sort(key=lambda h: (-h.score, h.index))
        prompt_tokens = sum(_estimate_tokens(t) for t in [clean_query, *documents])
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return RerankResult(
            results=hits[:top_n],
            model=model,
            provider="local_lexical",
            prompt_tokens=prompt_tokens,
            total_tokens=prompt_tokens,
            latency_ms=latency_ms,
        )

    @staticmethod
    async def _rerank_http(
        query: str,
        documents: list[str],
        *,
        top_n: int,
        provider_type: str,
        base_url: str,
        endpoint_url: str,
        api_key: str,
        model: str,
        timeout_s: float,
        extra: dict[str, Any],
        start_perf: float,
    ) -> RerankResult:
        if provider_type in ("cohere_compat", "jina_compat"):
            url = _resolve_cohere_or_jina_url(base_url, endpoint_url, provider_type)
        elif provider_type == "bge_http":
            url = _resolve_bge_url(base_url, endpoint_url)
        else:
            url = _resolve_custom_url(base_url, endpoint_url)

        extra_headers = extra.get("headers") if isinstance(extra.get("headers"), dict) else {}
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        for hk, hv in extra_headers.items():
            hk_str = str(hk).strip()
            if hk_str and hv is not None:
                headers[hk_str] = str(hv)

        payload_style = str(extra.get("payload_style", "")).lower()
        if provider_type == "cohere_compat":
            body: dict[str, Any] = {
                "model": model,
                "query": query,
                "documents": documents,
                "top_n": top_n,
                "return_documents": False,
            }
        elif provider_type == "jina_compat":
            body = {
                "model": model,
                "query": query,
                "documents": documents,
                "top_n": top_n,
            }
        elif payload_style == "tei":
            body = {
                "query": query,
                "texts": documents,
            }
        else:
            body = {
                "model": model,
                "query": query,
                "documents": documents,
                "top_n": top_n,
            }

        extra_body = extra.get("extra_body")
        if isinstance(extra_body, dict):
            body.update(extra_body)

        try:
            async with httpx.AsyncClient(
                timeout=timeout_s,
                trust_env=not should_bypass_proxy(url),
            ) as client:
                resp = await client.post(url, headers=headers, json=body)
        except httpx.HTTPError as exc:
            safe_err = _scrub_error_text(str(exc), api_key=api_key, extra_headers=extra_headers)
            raise ProviderError(
                f"Rerank provider '{provider_type}' HTTP request failed: {safe_err}",
                details={"provider": provider_type, "model": model},
            ) from exc

        if resp.status_code >= 400:
            snippet = _scrub_error_text(
                resp.text[:300], api_key=api_key, extra_headers=extra_headers
            )
            raise ProviderError(
                f"Rerank provider '{provider_type}' returned HTTP {resp.status_code}: {snippet}",
                details={"status_code": resp.status_code, "provider": provider_type},
            )

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError(
                f"Rerank provider '{provider_type}' returned invalid JSON.",
                details={"provider": provider_type},
            ) from exc

        if provider_type in ("cohere_compat", "jina_compat"):
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise ProviderError(
                    f"Rerank provider '{provider_type}' response missing 'results' list."
                )
            parsed_hits = _parse_rerank_items(data["results"], len(documents), provider_type)
        else:
            parsed_hits = _parse_flexible_rerank_response(data, len(documents), provider_type)

        prompt_tokens, total_tokens = _extract_usage_tokens(data)
        latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
        return RerankResult(
            results=parsed_hits[:top_n],
            model=model,
            provider=provider_type,
            prompt_tokens=prompt_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
        )
