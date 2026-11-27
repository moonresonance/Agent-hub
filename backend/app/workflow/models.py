"""Pydantic models and DAG cycle/integrity validator for workflows."""

from __future__ import annotations

import re
from collections import deque
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.core.errors import ValidationError

ALLOWED_NODE_TYPES = (
    "intent",
    "llm",
    "wiki",
    "ocr",
    "tool",
    "mcp",
    "condition",
    "output",
)

WorkflowNodeType = Literal[
    "intent",
    "llm",
    "wiki",
    "ocr",
    "tool",
    "mcp",
    "condition",
    "output",
]


class WorkflowEdge(BaseModel):
    """Directed edge supporting both {source, target} and {from, to} input keys."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    source: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("source", "from"),
    )
    target: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("target", "to"),
    )
    condition: str | None = None


class WorkflowNode(BaseModel):
    """Declarative workflow node definition."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., min_length=1)
    name: str = ""
    type: WorkflowNodeType
    config: dict[str, Any] = Field(default_factory=dict)
    next: list[str] = Field(default_factory=list)
    branches: dict[str, list[str]] = Field(default_factory=dict)
    position: dict[str, float] | None = None
    output_key: str | None = None

    @field_validator("output_key", mode="before")
    @classmethod
    def _validate_output_key(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        if not cleaned:
            return None
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", cleaned):
            raise ValueError(
                "output_key must start with a letter or underscore and contain only "
                "letters, digits, underscores, or hyphens."
            )
        return cleaned

    @field_validator("next", mode="before")
    @classmethod
    def _coerce_next(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value.strip() else []
        if not isinstance(value, (list, tuple, set)):
            raise ValueError("next must be a list of node IDs.")
        return [str(v) for v in value]

    @field_validator("branches", mode="before")
    @classmethod
    def _coerce_branches(cls, value: Any) -> dict[str, list[str]]:
        if not value:
            return {}
        if not isinstance(value, dict):
            raise ValueError("branches must be a mapping of branch name to node IDs.")
        normalized: dict[str, list[str]] = {}
        for k, v in value.items():
            if v is None:
                normalized[str(k)] = []
            elif isinstance(v, str):
                normalized[str(k)] = [v] if v.strip() else []
            elif isinstance(v, (list, tuple, set)):
                normalized[str(k)] = [str(item) for item in v]
            else:
                raise ValueError(f"Branch '{k}' targets must be a list of node IDs.")
        return normalized


class WorkflowDefinition(BaseModel):
    """DAG definition validated for missing references and cycles."""

    model_config = ConfigDict(extra="ignore")

    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    entry_node_id: str | None = None

    def normalized_edges(self) -> list[WorkflowEdge]:
        """Combine explicit edges with node.next and node.branches without duplicates."""
        seen: set[tuple[str, str, str | None]] = set()
        combined: list[WorkflowEdge] = []

        def _add(src: str, tgt: str, cond: str | None) -> None:
            key = (src, tgt, cond)
            if key not in seen:
                seen.add(key)
                combined.append(WorkflowEdge(source=src, target=tgt, condition=cond))

        for edge in self.edges:
            _add(edge.source, edge.target, edge.condition)
        for node in self.nodes:
            for tgt in node.next:
                _add(node.id, tgt, None)
            for branch_key, targets in node.branches.items():
                for tgt in targets:
                    _add(node.id, tgt, branch_key)
        return combined

    def validate_dag(self) -> list[str]:
        """Validate DAG structure and return topological node order or raise 422 ValidationError."""
        if not self.nodes:
            raise ValidationError("Workflow definition must contain at least one node.")

        node_ids: list[str] = []
        seen_ids: set[str] = set()
        for node in self.nodes:
            if node.id in seen_ids:
                raise ValidationError(
                    f"Duplicate workflow node id '{node.id}'.",
                    details={"node_id": node.id},
                )
            seen_ids.add(node.id)
            node_ids.append(node.id)

        if self.entry_node_id is not None and self.entry_node_id not in seen_ids:
            raise ValidationError(
                f"entry_node_id '{self.entry_node_id}' does not match any node.",
                details={"entry_node_id": self.entry_node_id},
            )

        edges = self.normalized_edges()
        adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
        indegree: dict[str, int] = {nid: 0 for nid in node_ids}

        for edge in edges:
            if edge.source not in seen_ids:
                raise ValidationError(
                    f"Workflow edge references unknown source node '{edge.source}'.",
                    details={"source": edge.source, "target": edge.target},
                )
            if edge.target not in seen_ids:
                raise ValidationError(
                    f"Workflow edge references unknown target node '{edge.target}'.",
                    details={"source": edge.source, "target": edge.target},
                )
            if edge.source == edge.target:
                raise ValidationError(
                    f"Workflow graph contains a self-loop cycle on node '{edge.source}'.",
                    details={"cycle_nodes": [edge.source]},
                )
            adj[edge.source].append(edge.target)
            indegree[edge.target] += 1

        queue: deque[str] = deque(nid for nid in node_ids if indegree[nid] == 0)
        topo_order: list[str] = []
        while queue:
            curr = queue.popleft()
            topo_order.append(curr)
            for nxt in adj[curr]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        if len(topo_order) != len(node_ids):
            cycle_nodes = [nid for nid in node_ids if nid not in set(topo_order)]
            raise ValidationError(
                "Workflow graph contains a cycle.",
                details={"cycle_nodes": cycle_nodes},
            )
        return topo_order
