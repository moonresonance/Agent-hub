"""Configurable model & external service providers (R3)."""

from app.providers.embedding_client import EmbeddingClient, EmbeddingResult
from app.providers.llm_client import LLMClient, LLMMessage, LLMResponse, LLMStreamChunk
from app.providers.ocr_client import (
    BaseOCRProvider,
    HttpCustomOCRProvider,
    MockOCRProvider,
    OCRBlock,
    OCRClient,
    OCRResult,
    VisionLLMOCRProvider,
)
from app.providers.registry import ProviderRegistry
from app.providers.rerank_client import RerankerClient, RerankHit, RerankResult

__all__ = [
    "BaseOCRProvider",
    "EmbeddingClient",
    "EmbeddingResult",
    "HttpCustomOCRProvider",
    "LLMClient",
    "LLMMessage",
    "LLMResponse",
    "LLMStreamChunk",
    "MockOCRProvider",
    "OCRBlock",
    "OCRClient",
    "OCRResult",
    "ProviderRegistry",
    "RerankHit",
    "RerankResult",
    "RerankerClient",
    "VisionLLMOCRProvider",
]
