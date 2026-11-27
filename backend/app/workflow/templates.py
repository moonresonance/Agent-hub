"""Starter workflow templates seeded idempotently on empty database."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.storage.db import DatabaseManager

STARTER_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "tpl-e2e-research-assistant",
        "name": "E2E Research & Tool Assistant",
        "description": (
            "Full 6-module orchestration: Intent -> Wiki RAG -> Native Tool -> "
            "Demo MCP -> LLM Synthesis -> Output."
        ),
        "is_template": True,
        "definition": {
            "entry_node_id": "n_intent",
            "nodes": [
                {
                    "id": "n_intent",
                    "name": "Classify Intent",
                    "type": "intent",
                    "output_key": "intent_result",
                    "config": {"text": "{{input}}"},
                    "position": {"x": 60, "y": 140},
                },
                {
                    "id": "n_wiki",
                    "name": "Wiki Hybrid Search",
                    "type": "wiki",
                    "output_key": "wiki_context",
                    "config": {"query": "{{input}}", "mode": "hybrid", "top_k": 3},
                    "position": {"x": 400, "y": 140},
                },
                {
                    "id": "n_tool",
                    "name": "Native Wiki Tool",
                    "type": "tool",
                    "output_key": "tool_result",
                    "config": {
                        "tool_name": "wiki_search_tool",
                        "arguments": {"query": "{{input}}", "mode": "hybrid", "top_k": 2},
                    },
                    "position": {"x": 740, "y": 140},
                },
                {
                    "id": "n_mcp",
                    "name": "Demo MCP Status",
                    "type": "mcp",
                    "output_key": "mcp_status",
                    "config": {
                        "server_id": "mcp-demo-stdio",
                        "tool_name": "project_status",
                        "arguments": {"component": "agent-hub"},
                        "auto_connect": True,
                        "optional": True,
                    },
                    "position": {"x": 1080, "y": 140},
                },
                {
                    "id": "n_llm",
                    "name": "Synthesize Answer",
                    "type": "llm",
                    "output_key": "answer",
                    "config": {
                        "system_prompt": (
                            "You are the Agent Hub assistant. "
                            "Synthesize concise grounded answers."
                        ),
                        "prompt": (
                            "User Request: {{input}}\n\n"
                            "Intent: {{steps.n_intent.output}}\n"
                            "Wiki Hits: {{steps.n_wiki.output}}\n"
                            "MCP Status: {{steps.n_mcp.output}}"
                        ),
                    },
                    "position": {"x": 1420, "y": 140},
                },
                {
                    "id": "n_output",
                    "name": "Final Output",
                    "type": "output",
                    "output_key": "final_output",
                    "config": {"template": "{{steps.n_llm.output}}"},
                    "position": {"x": 1760, "y": 140},
                },
            ],
            "edges": [
                {"source": "n_intent", "target": "n_wiki"},
                {"source": "n_wiki", "target": "n_tool"},
                {"source": "n_tool", "target": "n_mcp"},
                {"source": "n_mcp", "target": "n_llm"},
                {"source": "n_llm", "target": "n_output"},
            ],
        },
    },
    {
        "id": "tpl-wiki-qa",
        "name": "Wiki Knowledge QA",
        "description": (
            "Retrieve relevant Wiki chunks via hybrid search and synthesize a grounded answer."
        ),
        "is_template": True,
        "definition": {
            "entry_node_id": "n_wiki",
            "nodes": [
                {
                    "id": "n_wiki",
                    "name": "Retrieve Wiki Knowledge",
                    "type": "wiki",
                    "output_key": "wiki_hits",
                    "config": {"query": "{{input}}", "mode": "hybrid", "top_k": 5},
                    "position": {"x": 80, "y": 140},
                },
                {
                    "id": "n_llm",
                    "name": "Generate Grounded Answer",
                    "type": "llm",
                    "output_key": "answer",
                    "config": {
                        "system_prompt": "Answer using the retrieved Wiki excerpts.",
                        "prompt": "Question: {{input}}\n\nContext:\n{{steps.n_wiki.output}}",
                    },
                    "position": {"x": 420, "y": 140},
                },
                {
                    "id": "n_output",
                    "name": "Answer Output",
                    "type": "output",
                    "output_key": "final_answer",
                    "config": {"template": "{{steps.n_llm.output}}"},
                    "position": {"x": 760, "y": 140},
                },
            ],
            "edges": [
                {"source": "n_wiki", "target": "n_llm"},
                {"source": "n_llm", "target": "n_output"},
            ],
        },
    },
    {
        "id": "tpl-conditional-router",
        "name": "Conditional Tool Router",
        "description": "Branch between arithmetic calculator and UTC clock based on user input.",
        "is_template": True,
        "definition": {
            "entry_node_id": "n_cond",
            "nodes": [
                {
                    "id": "n_cond",
                    "name": "Check Calc Request",
                    "type": "condition",
                    "output_key": "route_check",
                    "config": {"contains": "calc"},
                    "position": {"x": 80, "y": 170},
                },
                {
                    "id": "n_calc",
                    "name": "Run Calculator",
                    "type": "tool",
                    "output_key": "calc_result",
                    "config": {
                        "tool_name": "calculator",
                        "arguments": {"expression": "2 + 3 * 4"},
                    },
                    "position": {"x": 420, "y": 60},
                },
                {
                    "id": "n_clock",
                    "name": "Read UTC Clock",
                    "type": "tool",
                    "output_key": "clock_result",
                    "config": {
                        "tool_name": "datetime_now",
                        "arguments": {"tz": "UTC"},
                    },
                    "position": {"x": 420, "y": 280},
                },
                {
                    "id": "n_output",
                    "name": "Branch Result",
                    "type": "output",
                    "output_key": "final_output",
                    "config": {},
                    "position": {"x": 760, "y": 170},
                },
            ],
            "edges": [
                {"source": "n_cond", "target": "n_calc", "condition": "true"},
                {"source": "n_cond", "target": "n_clock", "condition": "false"},
                {"source": "n_calc", "target": "n_output"},
                {"source": "n_clock", "target": "n_output"},
            ],
        },
    },
]


async def seed_workflow_templates(db: DatabaseManager) -> None:
    """Idempotently seed starter workflow templates when none exist."""
    row = await db.fetchone("SELECT COUNT(*) AS cnt FROM workflows WHERE is_template = 1")
    if row is not None and int(row["cnt"]) > 0:
        return
    now = datetime.now(UTC).isoformat()
    async with db.transaction() as conn:
        for tpl in STARTER_TEMPLATES:
            await conn.execute(
                """
                INSERT OR IGNORE INTO workflows (
                    id, name, description, definition_json, is_template, version,
                    last_run_status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 1, 1, NULL, ?, ?)
                """,
                (
                    tpl["id"],
                    tpl["name"],
                    tpl["description"],
                    json.dumps(tpl["definition"], ensure_ascii=False),
                    now,
                    now,
                ),
            )
