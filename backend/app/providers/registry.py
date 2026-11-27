"""SQLite-persisted provider profile registry with secret masking and hot-reload."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from app.core.config import Settings
from app.core.errors import BadRequestError, ConflictError, NotFoundError, ValidationError
from app.core.logging import is_masked_or_empty, is_secret_key_name, is_secret_value, mask_secret
from app.storage.db import DatabaseManager
from app.storage.repositories import LangSmithConfigRepository, ProviderRepository

ALLOWED_PROVIDER_TYPES: dict[str, set[str]] = {
    "llm": {"openai_compat", "ollama", "mock"},
    "embedding": {"openai_compat", "ollama", "local_deterministic"},
    "ocr": {"rapidocr", "pypdf", "vision_llm", "http_custom", "tesseract", "mock"},
    "rerank": {"cohere_compat", "jina_compat", "bge_http", "http_custom", "local_lexical"},
}


def should_bypass_proxy(url: str) -> bool:
    """Bypass local OS proxy env vars when calling loopback addresses."""
    if not url:
        return False
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


class ProviderRegistry:
    """Manages R3 hot-swappable LLM, Embedding, and OCR profiles."""

    def __init__(self, db: DatabaseManager, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self._repo = ProviderRepository(db)
        self._ls_repo = LangSmithConfigRepository(db)

    async def seed_defaults(self) -> None:
        """Seed default offline-ready profiles on empty DB and ensure LangSmith row."""
        if await self._repo.count_profiles("llm") == 0:
            await self._repo.upsert_profile(
                {
                    "id": "llm-mock",
                    "category": "llm",
                    "name": "Offline Mock LLM",
                    "provider_type": self.settings.default_llm_provider,
                    "base_url": self.settings.default_llm_base_url,
                    "api_key": self.settings.default_llm_api_key,
                    "model": self.settings.default_llm_model,
                    "temperature": 0.2,
                    "max_tokens": 2048,
                    "timeout_s": 60.0,
                    "is_active": True,
                    "is_default": True,
                }
            )

        if await self._repo.count_profiles("embedding") == 0:
            await self._repo.upsert_profile(
                {
                    "id": "emb-local",
                    "category": "embedding",
                    "name": "Local Deterministic Embedding",
                    "provider_type": self.settings.default_embedding_provider,
                    "base_url": self.settings.default_embedding_base_url,
                    "api_key": self.settings.default_embedding_api_key,
                    "model": self.settings.default_embedding_model,
                    "dimensions": self.settings.default_embedding_dimensions,
                    "timeout_s": 30.0,
                    "is_active": True,
                    "is_default": True,
                }
            )

        if await self._repo.count_profiles("ocr") == 0:
            await self._repo.upsert_profile(
                {
                    "id": "ocr-mock",
                    "category": "ocr",
                    "name": "Offline Mock OCR",
                    "provider_type": self.settings.default_ocr_provider,
                    "endpoint_url": self.settings.default_ocr_endpoint_url,
                    "api_key": self.settings.default_ocr_api_key,
                    "model": self.settings.default_ocr_model,
                    "languages": "ch,en",
                    "timeout_s": 60.0,
                    "is_active": True,
                    "is_default": True,
                }
            )

        if await self._repo.count_profiles("rerank") == 0:
            await self._repo.upsert_profile(
                {
                    "id": "rerank-local",
                    "category": "rerank",
                    "name": "Local Lexical Reranker",
                    "provider_type": self.settings.default_rerank_provider,
                    "base_url": self.settings.default_rerank_base_url,
                    "endpoint_url": self.settings.default_rerank_endpoint_url,
                    "api_key": self.settings.default_rerank_api_key,
                    "model": self.settings.default_rerank_model,
                    "timeout_s": 30.0,
                    "is_active": True,
                    "is_default": True,
                }
            )

        await self._ls_repo.ensure_default(
            {
                "enabled": self.settings.langsmith_enabled,
                "api_key": self.settings.langsmith_api_key,
                "endpoint": self.settings.langsmith_endpoint,
                "project": self.settings.langsmith_project,
                "local_recording": self.settings.langsmith_local_recording,
            }
        )

    @staticmethod
    def _mask_profile(profile: dict[str, Any]) -> dict[str, Any]:
        masked = dict(profile)
        masked["api_key"] = mask_secret(profile.get("api_key", ""))
        extra = profile.get("extra")
        if isinstance(extra, dict):
            extra_copy = dict(extra)
            headers = extra_copy.get("headers")
            if isinstance(headers, dict):
                headers_copy: dict[str, Any] = {}
                for hk, hv in headers.items():
                    hk_str = str(hk)
                    if (
                        hv is not None
                        and str(hv) != ""
                        and (is_secret_key_name(hk_str) or is_secret_value(str(hv)))
                    ):
                        headers_copy[hk_str] = mask_secret(str(hv))
                    else:
                        headers_copy[hk_str] = hv
                extra_copy["headers"] = headers_copy
            masked["extra"] = extra_copy
        return masked

    async def get_public_config(self) -> dict[str, Any]:
        """Return all profiles grouped by category with masked API keys."""
        llm_profiles = [self._mask_profile(p) for p in await self._repo.list_profiles("llm")]
        emb_profiles = [
            self._mask_profile(p) for p in await self._repo.list_profiles("embedding")
        ]
        ocr_profiles = [self._mask_profile(p) for p in await self._repo.list_profiles("ocr")]
        rerank_profiles = [
            self._mask_profile(p) for p in await self._repo.list_profiles("rerank")
        ]

        active_llm = next((p["id"] for p in llm_profiles if p["is_active"]), None)
        active_emb = next((p["id"] for p in emb_profiles if p["is_active"]), None)
        active_ocr = next((p["id"] for p in ocr_profiles if p["is_active"]), None)
        active_rerank = next((p["id"] for p in rerank_profiles if p["is_active"]), None)

        return {
            "llm_profiles": llm_profiles,
            "embedding_profiles": emb_profiles,
            "ocr_profiles": ocr_profiles,
            "rerank_profiles": rerank_profiles,
            "active": {
                "llm_id": active_llm,
                "embedding_id": active_emb,
                "ocr_id": active_ocr,
                "rerank_id": active_rerank,
            },
        }

    async def upsert_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Atomically upsert profiles and update active profile IDs per category."""
        profiles_by_cat: dict[str, list[dict[str, Any]]] = {
            "llm": list(payload.get("llm_profiles") or []),
            "embedding": list(payload.get("embedding_profiles") or []),
            "ocr": list(payload.get("ocr_profiles") or []),
            "rerank": list(payload.get("rerank_profiles") or []),
        }
        for category, items in profiles_by_cat.items():
            allowed = ALLOWED_PROVIDER_TYPES[category]
            for item in items:
                ptype = str(item.get("provider_type", ""))
                if ptype not in allowed:
                    raise BadRequestError(
                        f"Unsupported {category} provider_type '{ptype}'.",
                        details={"allowed": sorted(allowed)},
                    )

        active_payload = payload.get("active") or {}
        active_ids: dict[str, str | None] = {
            "llm": active_payload.get("llm_id"),
            "embedding": active_payload.get("embedding_id"),
            "ocr": active_payload.get("ocr_id"),
            "rerank": active_payload.get("rerank_id"),
        }
        await self._repo.upsert_batch(profiles_by_cat, active_ids)
        return await self.get_public_config()

    async def delete_profile(self, profile_id: str) -> None:
        await self._repo.delete_profile(profile_id)

    async def get_active_profile(self, category: str) -> dict[str, Any]:
        profile = await self._repo.get_active_profile(category)
        if profile is None:
            raise NotFoundError(f"No active provider profile found for category '{category}'.")
        return profile

    async def resolve_profile(
        self,
        category: str,
        profile_id: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an unmasked profile by ID (or active profile when omitted/blank)."""
        if category not in ALLOWED_PROVIDER_TYPES:
            raise BadRequestError(f"Unknown provider category '{category}'.")
        clean_id = (profile_id or "").strip() or None
        if clean_id is None:
            return await self.get_active_profile(category)
        stored = await self._repo.get_profile(clean_id)
        if stored is None or stored["category"] != category:
            raise NotFoundError(f"{category} profile '{clean_id}' not found.")
        return stored

    async def resolve_profile_for_test(
        self,
        category: str,
        *,
        profile_id: str | None = None,
        profile_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Resolve an unmasked profile for connection testing."""
        if category not in ALLOWED_PROVIDER_TYPES:
            raise BadRequestError(f"Unknown provider category '{category}'.")

        if profile_payload is not None:
            resolved = dict(profile_payload)
            resolved["category"] = category
            pid = resolved.get("id")
            existing = await self._repo.get_profile(str(pid)) if pid else None
            if existing is not None:
                if str(existing["category"]) != category:
                    raise ConflictError(
                        f"Provider profile '{pid}' already belongs to category "
                        f"'{existing['category']}', not '{category}'."
                    )
                for key in (
                    "provider_type",
                    "base_url",
                    "endpoint_url",
                    "model",
                    "temperature",
                    "max_tokens",
                    "timeout_s",
                    "dimensions",
                    "languages",
                    "extra",
                ):
                    if key not in resolved:
                        resolved[key] = existing[key]
                if is_masked_or_empty(resolved.get("api_key")):
                    resolved["api_key"] = existing["api_key"]
                # Preserve masked/empty secret headers when testing unsaved form edits
                if (
                    isinstance(resolved.get("extra"), dict)
                    and isinstance(resolved["extra"].get("headers"), dict)
                    and isinstance(existing.get("extra"), dict)
                    and isinstance(existing["extra"].get("headers"), dict)
                ):
                    existing_lower = {
                        str(k).lower(): str(v)
                        for k, v in existing["extra"]["headers"].items()
                        if v is not None
                    }
                    new_headers = dict(resolved["extra"]["headers"])
                    for hk, hv in list(new_headers.items()):
                        hk_str = str(hk)
                        hv_str = None if hv is None else str(hv)
                        prev = existing_lower.get(hk_str.lower())
                        if (
                            prev is not None
                            and is_masked_or_empty(hv_str)
                            and (is_secret_key_name(hk_str) or is_secret_value(prev))
                        ):
                            new_headers[hk] = prev
                    resolved["extra"] = {**resolved["extra"], "headers": new_headers}
            if not resolved.get("provider_type"):
                raise ValidationError(
                    "profile_payload requires provider_type.",
                    details={"category": category},
                )
            ptype = str(resolved["provider_type"])
            if ptype not in ALLOWED_PROVIDER_TYPES[category]:
                raise ValidationError(
                    f"Unsupported {category} provider_type '{ptype}'.",
                    details={"allowed": sorted(ALLOWED_PROVIDER_TYPES[category])},
                )
            return resolved

        if profile_id:
            stored = await self._repo.get_profile(profile_id)
            if stored is None or stored["category"] != category:
                raise NotFoundError(f"{category} profile '{profile_id}' not found.")
            return stored

        return await self.get_active_profile(category)
