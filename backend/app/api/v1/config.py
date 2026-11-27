"""Provider and LangSmith configuration endpoints (R3 + Follow-up #4)."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Request
from pydantic import BaseModel, BeforeValidator, Field, field_validator, model_validator

from app.providers.registry import ALLOWED_PROVIDER_TYPES

router = APIRouter(prefix="/config", tags=["config"])


def _reject_bool_number(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean value is not allowed for numeric field.")
    return value


_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_number)]
_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_number)]


class ProviderProfilePayload(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    provider_type: str = Field(..., min_length=1)
    base_url: str = ""
    endpoint_url: str = ""
    api_key: str | None = ""
    model: str = ""
    temperature: _NonBoolFloat = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)
    max_tokens: _NonBoolInt = Field(default=2048, ge=1)
    timeout_s: _NonBoolFloat = Field(default=60.0, gt=0.0, allow_inf_nan=False)
    dimensions: _NonBoolInt = Field(default=384, ge=1)
    languages: str = "ch,en"
    extra: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class ActiveProvidersPayload(BaseModel):
    llm_id: str | None = None
    embedding_id: str | None = None
    ocr_id: str | None = None
    rerank_id: str | None = None


class ProvidersConfigUpdateRequest(BaseModel):
    llm_profiles: list[ProviderProfilePayload] = Field(default_factory=list)
    embedding_profiles: list[ProviderProfilePayload] = Field(default_factory=list)
    ocr_profiles: list[ProviderProfilePayload] = Field(default_factory=list)
    rerank_profiles: list[ProviderProfilePayload] = Field(default_factory=list)
    active: ActiveProvidersPayload | None = None


class ProviderTestProfilePayload(BaseModel):
    id: str | None = Field(default=None, min_length=1)
    name: str | None = Field(default=None, min_length=1)
    provider_type: str | None = Field(default=None, min_length=1)
    base_url: str = ""
    endpoint_url: str = ""
    api_key: str | None = ""
    model: str = ""
    temperature: _NonBoolFloat = Field(default=0.2, ge=0.0, le=2.0, allow_inf_nan=False)
    max_tokens: _NonBoolInt = Field(default=2048, ge=1)
    timeout_s: _NonBoolFloat = Field(default=60.0, gt=0.0, allow_inf_nan=False)
    dimensions: _NonBoolInt = Field(default=384, ge=1)
    languages: str = "ch,en"
    extra: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class ProviderTestRequest(BaseModel):
    category: Literal["llm", "embedding", "ocr", "rerank"]
    profile_id: str | None = None
    profile_payload: ProviderTestProfilePayload | None = None

    @model_validator(mode="after")
    def _validate_profile_payload_type(self) -> ProviderTestRequest:
        if self.profile_payload is not None and self.profile_payload.provider_type is not None:
            allowed = ALLOWED_PROVIDER_TYPES[self.category]
            if self.profile_payload.provider_type not in allowed:
                raise ValueError(
                    f"Unsupported {self.category} provider_type "
                    f"'{self.profile_payload.provider_type}'. Allowed: {sorted(allowed)}."
                )
        return self


class LangSmithConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    api_key: str | None = None
    endpoint: str | None = None
    project: str | None = None
    local_recording: bool | None = None

    @field_validator("endpoint")
    @classmethod
    def _validate_endpoint_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("LangSmith endpoint must be a valid http:// or https:// URL.")
        return cleaned


class LangSmithTestRequest(BaseModel):
    api_key: str | None = None
    endpoint: str | None = None
    project: str | None = None


@router.get("/providers")
async def get_providers_config(request: Request) -> dict[str, Any]:
    """Return all provider profiles with masked secrets and active selections."""
    return await request.app.state.registry.get_public_config()


def _dump_profile_payload(profile: ProviderProfilePayload) -> dict[str, Any]:
    dumped = profile.model_dump()
    if "extra" not in profile.model_fields_set:
        dumped["extra"] = None
    return dumped


@router.put("/providers")
async def put_providers_config(
    request: Request,
    payload: ProvidersConfigUpdateRequest,
) -> dict[str, Any]:
    """Upsert provider profiles and hot-switch active selections without restart."""
    data = {
        "llm_profiles": [_dump_profile_payload(p) for p in payload.llm_profiles],
        "embedding_profiles": [_dump_profile_payload(p) for p in payload.embedding_profiles],
        "ocr_profiles": [_dump_profile_payload(p) for p in payload.ocr_profiles],
        "rerank_profiles": [_dump_profile_payload(p) for p in payload.rerank_profiles],
        "active": payload.active.model_dump() if payload.active is not None else None,
    }
    return await request.app.state.registry.upsert_config(data)


@router.delete("/providers/{profile_id}")
async def delete_provider_profile(request: Request, profile_id: str) -> dict[str, Any]:
    """Delete a non-active, non-sole provider profile."""
    await request.app.state.registry.delete_profile(profile_id)
    return {"deleted": True, "id": profile_id}


@router.post("/providers/test")
async def test_provider_connection(
    request: Request,
    payload: ProviderTestRequest,
) -> dict[str, Any]:
    """Test connectivity/inference for a saved or candidate provider profile."""
    registry = request.app.state.registry
    profile_payload_dict = (
        payload.profile_payload.model_dump(exclude_unset=True)
        if payload.profile_payload is not None
        else None
    )
    profile = await registry.resolve_profile_for_test(
        payload.category,
        profile_id=payload.profile_id,
        profile_payload=profile_payload_dict,
    )
    if payload.category == "llm":
        return await request.app.state.llm_client.test_connection(profile)
    if payload.category == "embedding":
        return await request.app.state.embedding_client.test_connection(profile)
    if payload.category == "rerank":
        return await request.app.state.rerank_client.test_connection(profile)
    return await request.app.state.ocr_client.test_connection(profile)


@router.get("/langsmith")
async def get_langsmith_config(request: Request) -> dict[str, Any]:
    """Return LangSmith configuration with masked API key."""
    return await request.app.state.monitoring.get_langsmith_config()


@router.put("/langsmith")
async def put_langsmith_config(
    request: Request,
    payload: LangSmithConfigUpdateRequest,
) -> dict[str, Any]:
    """Update LangSmith tracing configuration while preserving blank/masked API keys."""
    data = payload.model_dump(exclude_none=True)
    return await request.app.state.monitoring.update_langsmith_config(data)


@router.post("/langsmith/test")
async def test_langsmith_connection(
    request: Request,
    payload: LangSmithTestRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Test LangSmith remote endpoint non-fatally."""
    data = payload.model_dump(exclude_none=True) if payload else None
    return await request.app.state.monitoring.test_langsmith(data)
