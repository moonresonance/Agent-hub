"""Intent routing configuration and classification endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, BeforeValidator, Field

router = APIRouter(prefix="/intent", tags=["intent"])


def _reject_bool_number(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean value is not allowed for numeric field.")
    return value


_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_number)]
_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_number)]


class IntentRulePayload(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    intent: str = Field(..., min_length=1)
    pattern: str = Field(..., min_length=1)
    match_type: str = "keyword"
    priority: _NonBoolInt = 100
    confidence: _NonBoolFloat = 0.92
    target_workflow_id: str | None = None
    target_tools: list[str] = Field(default_factory=list)
    enabled: bool = True
    description: str = ""


class IntentRulesUpdateRequest(BaseModel):
    strategy: str | None = None
    confidence_threshold: _NonBoolFloat | None = None
    fallback_route: str | None = None
    rules: list[IntentRulePayload] | None = None


class IntentClassifyRequest(BaseModel):
    text: str
    session_id: str | None = None
    llm_profile_id: str | None = None


@router.get("/rules")
async def get_intent_rules(request: Request) -> dict[str, Any]:
    """Return router strategy, threshold, fallback route, and ordered intent rules."""
    return await request.app.state.intent_router.get_rules_config()


@router.put("/rules")
async def put_intent_rules(
    request: Request,
    payload: IntentRulesUpdateRequest,
) -> dict[str, Any]:
    """Validate and update intent routing rules and configuration."""
    return await request.app.state.intent_router.update_rules_config(
        payload.model_dump(exclude_unset=True)
    )


@router.post("/classify")
async def classify_intent(
    request: Request,
    payload: IntentClassifyRequest,
) -> dict[str, Any]:
    """Classify user input using rule fast-path, structured LLM, or fallback."""
    return await request.app.state.intent_router.classify(
        payload.text,
        session_id=payload.session_id,
        llm_profile_id=payload.llm_profile_id,
    )
