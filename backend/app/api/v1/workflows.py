"""Workflow CRUD, execution, cancellation, and SSE streaming endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from app.core.errors import ValidationError

router = APIRouter(tags=["workflows"])


class WorkflowUpsertRequest(BaseModel):
    """Accepts both {name, definition: {nodes, edges}} and top-level {name, nodes, edges}."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    description: str | None = None
    definition: dict[str, Any] | None = None
    nodes: list[dict[str, Any]] | None = None
    edges: list[dict[str, Any]] | None = None
    entry_node_id: str | None = None
    is_template: bool = False

    def resolve_definition(self) -> dict[str, Any] | None:
        if self.definition is not None:
            return self.definition
        if self.nodes is not None or self.edges is not None or self.entry_node_id is not None:
            defn: dict[str, Any] = {
                "nodes": self.nodes or [],
                "edges": self.edges or [],
            }
            if self.entry_node_id is not None:
                defn["entry_node_id"] = self.entry_node_id
            return defn
        return None


class WorkflowRunRequest(BaseModel):
    input: Any = ""
    session_id: str | None = None
    async_run: bool = False
    llm_profile_id: str | None = None


@router.get("/workflows")
async def list_workflows(request: Request) -> dict[str, Any]:
    """List saved workflows and seeded starter templates."""
    workflows = await request.app.state.workflow_engine.list_workflows()
    return {"workflows": workflows}


@router.post("/workflows")
async def create_workflow(
    request: Request,
    payload: WorkflowUpsertRequest,
) -> dict[str, Any]:
    """Validate DAG and create a new workflow."""
    definition = payload.resolve_definition()
    if definition is None:
        raise ValidationError("Workflow definition (or top-level nodes/edges) is required.")
    return await request.app.state.workflow_engine.create_workflow(
        name=payload.name or "",
        description=payload.description or "",
        definition=definition,
        is_template=payload.is_template,
    )


@router.get("/workflows/{workflow_id}")
async def get_workflow(request: Request, workflow_id: str) -> dict[str, Any]:
    """Get workflow definition and metadata by ID."""
    return await request.app.state.workflow_engine.get_workflow(workflow_id)


@router.put("/workflows/{workflow_id}")
async def update_workflow(
    request: Request,
    workflow_id: str,
    payload: WorkflowUpsertRequest,
) -> dict[str, Any]:
    """Update workflow metadata or DAG definition (validating cycles/node refs)."""
    return await request.app.state.workflow_engine.update_workflow(
        workflow_id,
        name=payload.name,
        description=payload.description,
        definition=payload.resolve_definition(),
    )


@router.delete("/workflows/{workflow_id}")
async def delete_workflow(request: Request, workflow_id: str) -> dict[str, Any]:
    """Delete a workflow by ID."""
    return await request.app.state.workflow_engine.delete_workflow(workflow_id)


@router.post("/workflows/{workflow_id}/run")
async def run_workflow(
    request: Request,
    workflow_id: str,
    payload: WorkflowRunRequest | None = Body(default=None),
) -> dict[str, Any]:
    """Execute a workflow synchronously (default) or asynchronously (async_run=true)."""
    req = payload or WorkflowRunRequest()
    return await request.app.state.workflow_engine.start_workflow_run(
        workflow_id,
        run_input=req.input,
        session_id=req.session_id,
        async_run=req.async_run,
        default_llm_profile_id=req.llm_profile_id,
    )


@router.get("/workflow-runs/{run_id}")
async def get_workflow_run(request: Request, run_id: str) -> dict[str, Any]:
    """Return workflow run status, step logs, and final output."""
    return await request.app.state.workflow_engine.get_run(run_id)


@router.post("/workflow-runs/{run_id}/cancel")
async def cancel_workflow_run(request: Request, run_id: str) -> dict[str, Any]:
    """Request cancellation of a running or pending workflow run."""
    return await request.app.state.workflow_engine.cancel_run(run_id)


@router.get("/workflow-runs/{run_id}/stream")
async def stream_workflow_run(request: Request, run_id: str) -> StreamingResponse:
    """Stream live or replayed SSE events for a workflow run."""
    # Validate run_id existence upfront so unknown ID returns 404 AppError JSON
    await request.app.state.workflow_engine.get_run(run_id)
    return StreamingResponse(
        request.app.state.workflow_engine.stream_run_events(run_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
