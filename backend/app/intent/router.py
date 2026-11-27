"""Hybrid Intent Router: SQLite rules (priority DESC) + structured LLM + deterministic fallback."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from typing import Any

from app.core.errors import NotFoundError, ProviderError, ValidationError
from app.observability.tracer import ObservabilityService, SpanHandle
from app.providers.llm_client import LLMClient, LLMMessage
from app.storage.db import DatabaseManager

ALLOWED_STRATEGIES = frozenset({"hybrid_rules_llm", "rules_only", "llm_only"})
ALLOWED_MATCH_TYPES = frozenset({"keyword", "regex"})
ALLOWED_INTENTS = frozenset(
    {"chat", "wiki_qa", "ocr_ingest", "workflow_run", "tool_mcp_exec"}
)

_CONFIG_ROW_ID = "__router_config__"
_DEFAULT_CONFIG: dict[str, Any] = {
    "strategy": "hybrid_rules_llm",
    "confidence_threshold": 0.65,
    "fallback_route": "chat",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _match_rule(text: str, rule: dict[str, Any]) -> bool:
    pattern = str(rule.get("pattern") or "")
    if not pattern:
        return False
    mtype = str(rule.get("match_type") or "keyword")
    if mtype == "regex":
        return bool(re.search(pattern, text, flags=re.IGNORECASE))
    lowered = text.lower()
    tokens = [part.strip().lower() for part in re.split(r"[|,\n;]+", pattern) if part.strip()]
    return any(tok in lowered for tok in tokens)


class IntentRouter:
    """Classifies user utterances into actionable routes via rules, LLM, or fallback."""

    def __init__(
        self,
        db: DatabaseManager,
        llm_client: LLMClient,
        tracer: ObservabilityService,
    ) -> None:
        self.db = db
        self.llm_client = llm_client
        self.tracer = tracer

    async def seed_defaults(self) -> None:
        """Seed reserved router config and default low-priority rules idempotently."""
        now = _now_iso()
        cfg_row = await self.db.fetchone(
            "SELECT id FROM intent_rules WHERE id = ?",
            (_CONFIG_ROW_ID,),
        )
        if cfg_row is None:
            await self.db.execute(
                """
                INSERT INTO intent_rules (
                    id, name, intent, pattern, match_type, priority, confidence,
                    target_workflow_id, target_tools_json, enabled, description,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'config', 0, 1.0, NULL, '[]', 1, ?, ?, ?)
                """,
                (
                    _CONFIG_ROW_ID,
                    "Router Configuration",
                    "chat",
                    json.dumps(_DEFAULT_CONFIG),
                    "Reserved router strategy and threshold configuration",
                    now,
                    now,
                ),
            )

        cnt_row = await self.db.fetchone(
            "SELECT COUNT(*) AS cnt FROM intent_rules WHERE id != ? AND match_type != 'config'",
            (_CONFIG_ROW_ID,),
        )
        if cnt_row is not None and int(cnt_row["cnt"]) > 0:
            return

        wf_row = await self.db.fetchone(
            "SELECT id FROM workflows WHERE id = ?",
            ("tpl-e2e-research-assistant",),
        )
        e2e_wf_id = "tpl-e2e-research-assistant" if wf_row is not None else None

        defaults = [
            {
                "id": "rule-workflow-default",
                "name": "Workflow Execution Intent",
                "intent": "workflow_run",
                "pattern": "workflow|pipeline|工作流|编排|执行流程",
                "match_type": "keyword",
                "priority": 50,
                "confidence": 0.90,
                "target_workflow_id": e2e_wf_id,
                "target_tools": [],
                "enabled": True,
                "description": "Route explicit workflow/pipeline requests to workflow execution.",
            },
            {
                "id": "rule-ocr-default",
                "name": "OCR Document Extraction Intent",
                "intent": "ocr_ingest",
                "pattern": "ocr|提取文字|图片识别|扫描件|extract text",
                "match_type": "keyword",
                "priority": 40,
                "confidence": 0.88,
                "target_workflow_id": None,
                "target_tools": [],
                "enabled": True,
                "description": "Route OCR extraction queries.",
            },
            {
                "id": "rule-tool-mcp-default",
                "name": "Tool & MCP Execution Intent",
                "intent": "tool_mcp_exec",
                "pattern": (
                    "calculate|calculator|math_eval|datetime_now|"
                    "echo_note|project_status|计算|当前时间|调用工具"
                ),
                "match_type": "keyword",
                "priority": 35,
                "confidence": 0.88,
                "target_workflow_id": None,
                "target_tools": ["calculator", "datetime_now"],
                "enabled": True,
                "description": "Route tool calculation, clock, and MCP utility requests.",
            },
            {
                "id": "rule-wiki-default",
                "name": "Wiki Knowledge Retrieval Intent",
                "intent": "wiki_qa",
                "pattern": "wiki|knowledge base|知识库|检索|文档查询|rag",
                "match_type": "keyword",
                "priority": 30,
                "confidence": 0.86,
                "target_workflow_id": None,
                "target_tools": ["wiki_search_tool"],
                "enabled": True,
                "description": "Route knowledge retrieval requests to Wiki hybrid RAG.",
            },
        ]

        async with self.db.transaction() as conn:
            for item in defaults:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO intent_rules (
                        id, name, intent, pattern, match_type, priority, confidence,
                        target_workflow_id, target_tools_json, enabled, description,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["name"],
                        item["intent"],
                        item["pattern"],
                        item["match_type"],
                        int(item["priority"]),
                        float(item["confidence"]),
                        item["target_workflow_id"],
                        json.dumps(item["target_tools"], ensure_ascii=False),
                        1 if item["enabled"] else 0,
                        item["description"],
                        now,
                        now,
                    ),
                )

    @staticmethod
    def _row_to_rule(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "intent": str(row["intent"]),
            "pattern": str(row["pattern"]),
            "match_type": str(row["match_type"]),
            "priority": int(row["priority"]),
            "confidence": float(row["confidence"]),
            "target_workflow_id": row["target_workflow_id"],
            "target_tools": json.loads(row["target_tools_json"] or "[]"),
            "enabled": bool(row["enabled"]),
            "description": str(row["description"] or ""),
        }

    async def get_rules_config(self) -> dict[str, Any]:
        cfg_row = await self.db.fetchone(
            "SELECT pattern FROM intent_rules WHERE id = ?",
            (_CONFIG_ROW_ID,),
        )
        cfg = dict(_DEFAULT_CONFIG)
        if cfg_row is not None:
            try:
                loaded = json.loads(str(cfg_row["pattern"]))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except json.JSONDecodeError:
                pass

        rule_rows = await self.db.fetchall(
            """
            SELECT * FROM intent_rules
            WHERE id != ? AND match_type != 'config'
            ORDER BY priority DESC, created_at ASC
            """,
            (_CONFIG_ROW_ID,),
        )
        return {
            "strategy": str(cfg.get("strategy", "hybrid_rules_llm")),
            "confidence_threshold": float(cfg.get("confidence_threshold", 0.65)),
            "fallback_route": str(cfg.get("fallback_route", "chat")),
            "rules": [self._row_to_rule(r) for r in rule_rows],
        }

    async def update_rules_config(self, payload: dict[str, Any]) -> dict[str, Any]:
        current = await self.get_rules_config()
        raw_strategy = (
            payload["strategy"]
            if "strategy" in payload and payload["strategy"] is not None
            else current["strategy"]
        )
        strategy = str(raw_strategy).strip()
        if strategy not in ALLOWED_STRATEGIES:
            raise ValidationError(
                f"Unsupported intent strategy '{strategy}'.",
                details={"allowed": sorted(ALLOWED_STRATEGIES)},
            )

        raw_threshold = (
            payload["confidence_threshold"]
            if "confidence_threshold" in payload and payload["confidence_threshold"] is not None
            else current["confidence_threshold"]
        )
        if isinstance(raw_threshold, bool):
            raise ValidationError("confidence_threshold must be a number between 0 and 1.")
        try:
            threshold = float(raw_threshold)
        except (TypeError, ValueError) as exc:
            raise ValidationError("confidence_threshold must be a number between 0 and 1.") from exc
        if not math.isfinite(threshold) or threshold < 0.0 or threshold > 1.0:
            raise ValidationError(
                "confidence_threshold must be between 0.0 and 1.0.",
                details={"confidence_threshold": threshold},
            )

        raw_fallback = (
            payload["fallback_route"]
            if "fallback_route" in payload and payload["fallback_route"] is not None
            else current["fallback_route"]
        )
        fallback_route = str(raw_fallback).strip()
        if fallback_route not in ALLOWED_INTENTS:
            raise ValidationError(
                f"Unsupported fallback_route '{fallback_route}'.",
                details={"allowed": sorted(ALLOWED_INTENTS)},
            )

        incoming_rules = payload.get("rules")
        if incoming_rules is None:
            incoming_rules = current["rules"]

        validated_rules: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for idx, raw_rule in enumerate(incoming_rules):
            rid = str(raw_rule.get("id") or f"rule-{idx + 1}").strip()
            if not rid or rid == _CONFIG_ROW_ID:
                raise ValidationError(f"Invalid rule id '{rid}'.")
            if rid in seen_ids:
                raise ValidationError(f"Duplicate rule id '{rid}'.")
            seen_ids.add(rid)

            rname = str(raw_rule.get("name") or "").strip()
            if not rname:
                raise ValidationError(f"Rule '{rid}' name must not be empty.")
            rintent = str(raw_rule.get("intent") or "").strip()
            if not rintent:
                raise ValidationError(f"Rule '{rid}' intent must not be empty.")
            rpattern = str(raw_rule.get("pattern") or "")
            if not rpattern.strip():
                raise ValidationError(f"Rule '{rid}' pattern must not be empty.")
            rmatch = str(raw_rule.get("match_type") or "keyword").strip()
            if rmatch not in ALLOWED_MATCH_TYPES:
                raise ValidationError(
                    f"Unsupported match_type '{rmatch}' on rule '{rid}'.",
                    details={"allowed": sorted(ALLOWED_MATCH_TYPES)},
                )
            if rmatch == "regex":
                try:
                    re.compile(rpattern)
                except re.error as exc:
                    raise ValidationError(
                        f"Invalid regex pattern in rule '{rid}': {exc}",
                        details={"rule_id": rid, "pattern": rpattern},
                    ) from exc

            raw_conf = raw_rule.get("confidence", 0.92)
            if isinstance(raw_conf, bool):
                raise ValidationError(
                    f"Rule '{rid}' confidence must be between 0.0 and 1.0.",
                    details={"rule_id": rid},
                )
            try:
                rconf = float(raw_conf)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    f"Rule '{rid}' confidence must be a number between 0.0 and 1.0.",
                    details={"rule_id": rid},
                ) from exc
            if not math.isfinite(rconf) or rconf < 0.0 or rconf > 1.0:
                raise ValidationError(
                    f"Rule '{rid}' confidence must be between 0.0 and 1.0.",
                    details={"rule_id": rid, "confidence": rconf},
                )

            raw_prio = raw_rule.get("priority", 100)
            if isinstance(raw_prio, bool):
                raise ValidationError(
                    f"Rule '{rid}' priority must be an integer.",
                    details={"rule_id": rid},
                )
            try:
                rprio = int(raw_prio)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    f"Rule '{rid}' priority must be an integer.",
                    details={"rule_id": rid},
                ) from exc

            target_wf_id = raw_rule.get("target_workflow_id")
            if target_wf_id is not None:
                target_wf_id = str(target_wf_id).strip() or None
            if target_wf_id is not None:
                wf_row = await self.db.fetchone(
                    "SELECT id FROM workflows WHERE id = ?",
                    (target_wf_id,),
                )
                if wf_row is None:
                    raise ValidationError(
                        f"Rule '{rid}' references unknown target_workflow_id '{target_wf_id}'.",
                        details={"rule_id": rid, "target_workflow_id": target_wf_id},
                    )

            target_tools = [str(t) for t in (raw_rule.get("target_tools") or [])]
            validated_rules.append(
                {
                    "id": rid,
                    "name": rname,
                    "intent": rintent,
                    "pattern": rpattern,
                    "match_type": rmatch,
                    "priority": rprio,
                    "confidence": rconf,
                    "target_workflow_id": target_wf_id,
                    "target_tools": target_tools,
                    "enabled": bool(raw_rule.get("enabled", True)),
                    "description": str(raw_rule.get("description") or ""),
                }
            )

        now = _now_iso()
        cfg_json = json.dumps(
            {
                "strategy": strategy,
                "confidence_threshold": threshold,
                "fallback_route": fallback_route,
            },
            ensure_ascii=False,
        )
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO intent_rules (
                    id, name, intent, pattern, match_type, priority, confidence,
                    target_workflow_id, target_tools_json, enabled, description,
                    created_at, updated_at
                ) VALUES (
                    ?, 'Router Configuration', 'chat', ?, 'config',
                    0, 1.0, NULL, '[]', 1, '', ?, ?
                )
                ON CONFLICT(id) DO UPDATE SET
                    pattern = excluded.pattern,
                    updated_at = excluded.updated_at
                """,
                (_CONFIG_ROW_ID, cfg_json, now, now),
            )
            await conn.execute(
                "DELETE FROM intent_rules WHERE id != ? AND match_type != 'config'",
                (_CONFIG_ROW_ID,),
            )
            for item in validated_rules:
                await conn.execute(
                    """
                    INSERT INTO intent_rules (
                        id, name, intent, pattern, match_type, priority, confidence,
                        target_workflow_id, target_tools_json, enabled, description,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["name"],
                        item["intent"],
                        item["pattern"],
                        item["match_type"],
                        item["priority"],
                        item["confidence"],
                        item["target_workflow_id"],
                        json.dumps(item["target_tools"], ensure_ascii=False),
                        1 if item["enabled"] else 0,
                        item["description"],
                        now,
                        now,
                    ),
                )

        return await self.get_rules_config()

    @staticmethod
    def _deterministic_fallback(text: str, *, fallback_route: str) -> dict[str, Any]:
        lowered = text.lower()
        if any(k in lowered for k in ("workflow", "pipeline", "工作流", "编排")):
            return {
                "intent": "workflow_run",
                "confidence": 0.72,
                "method": "fallback",
                "target_workflow_id": None,
                "target_tools": [],
                "reasoning": "Deterministic keyword fallback matched workflow execution terms.",
            }
        if any(k in lowered for k in ("ocr", "提取文字", "图片识别", "扫描件")):
            return {
                "intent": "ocr_ingest",
                "confidence": 0.72,
                "method": "fallback",
                "target_workflow_id": None,
                "target_tools": [],
                "reasoning": "Deterministic keyword fallback matched OCR ingestion terms.",
            }
        tool_kw = ("calculate", "calculator", "math", "datetime", "计算", "当前时间", "mcp")
        if any(k in lowered for k in tool_kw):
            return {
                "intent": "tool_mcp_exec",
                "confidence": 0.72,
                "method": "fallback",
                "target_workflow_id": None,
                "target_tools": ["calculator"],
                "reasoning": "Deterministic keyword fallback matched tool/MCP execution terms.",
            }
        wiki_kw = ("wiki", "search", "knowledge", "知识", "检索", "文档", "资料")
        if any(k in lowered for k in wiki_kw):
            return {
                "intent": "wiki_qa",
                "confidence": 0.72,
                "method": "fallback",
                "target_workflow_id": None,
                "target_tools": ["wiki_search_tool"],
                "reasoning": "Deterministic keyword fallback matched Wiki retrieval terms.",
            }
        return {
            "intent": fallback_route,
            "confidence": 0.60,
            "method": "fallback",
            "target_workflow_id": None,
            "target_tools": [],
            "reasoning": f"No rule or LLM route matched; using fallback_route='{fallback_route}'.",
        }

    async def classify(
        self,
        text: str,
        *,
        session_id: str | None = None,
        llm_profile_id: str | None = None,
        parent_span: SpanHandle | None = None,
    ) -> dict[str, Any]:
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValidationError("Intent classification text must not be empty.")

        clean_sid = (session_id or "").strip() or None
        if clean_sid is not None:
            sess = await self.db.fetchone("SELECT id FROM sessions WHERE id = ?", (clean_sid,))
            if sess is None:
                raise NotFoundError(f"Session '{clean_sid}' not found.")

        clean_pid = (llm_profile_id or "").strip() or None
        override_llm: dict[str, Any] | None = None
        if clean_pid is not None:
            override_llm = await self.llm_client.registry.resolve_profile("llm", clean_pid)

        cfg = await self.get_rules_config()
        strategy = cfg["strategy"]
        threshold = float(cfg["confidence_threshold"])
        fallback_route = cfg["fallback_route"]
        rules = cfg["rules"]

        span_cm = (
            parent_span.child(
                "intent.classify",
                "intent",
                session_id=clean_sid,
                inputs={"text": clean_text, "strategy": strategy},
            )
            if parent_span is not None
            else self.tracer.start_span(
                "intent.classify",
                "intent",
                session_id=clean_sid,
                inputs={"text": clean_text, "strategy": strategy},
            )
        )

        async with span_cm as span:
            # 1. Rule-based fast path (evaluated in priority DESC order)
            if strategy in ("hybrid_rules_llm", "rules_only"):
                for rule in rules:
                    if not rule["enabled"]:
                        continue
                    try:
                        matched = _match_rule(clean_text, rule)
                    except re.error:
                        matched = False
                    if matched:
                        decision = {
                            "intent": rule["intent"],
                            "confidence": float(rule["confidence"]),
                            "method": "rule",
                            "target_workflow_id": rule["target_workflow_id"],
                            "target_tools": list(rule["target_tools"]),
                            "reasoning": (
                                f"Matched rule '{rule['name']}' (priority={rule['priority']})."
                            ),
                        }
                        span.set_outputs(decision)
                        return decision

            # 2. LLM structured RouteDecision classification
            if strategy in ("hybrid_rules_llm", "llm_only"):
                target_llm = (
                    override_llm
                    or await self.llm_client.registry.get_active_profile("llm")
                )
                provider_type = str(target_llm.get("provider_type", "mock"))
                if provider_type != "mock":
                    system_prompt = (
                        "You are the Agent Hub Intent Router. Produce a RouteDecision JSON object "
                        "classifying the user's intent. Allowed intents: "
                        "chat, wiki_qa, ocr_ingest, workflow_run, tool_mcp_exec. "
                        'Respond strictly with JSON keys: "intent", "confidence" (0..1), '
                        '"target_workflow_id" (string or null), "target_tools" (array of strings), '
                        '"reasoning" (string).'
                    )
                    user_prompt = (
                        f"RouteDecision intent json classification for user message:\n{clean_text}"
                    )
                    try:
                        llm_resp = await self.llm_client.complete(
                            [
                                LLMMessage(role="system", content=system_prompt),
                                LLMMessage(role="user", content=user_prompt),
                            ],
                            profile=target_llm,
                            response_format={"type": "json_object"},
                            temperature=0.0,
                            max_tokens=256,
                            parent_span=span,
                        )
                        parsed = _extract_json_object(llm_resp.content)
                        if parsed is not None and parsed.get("intent"):
                            intent_val = str(parsed["intent"]).strip()
                            conf_val = max(0.0, min(1.0, float(parsed.get("confidence", 0.8))))
                            if conf_val >= threshold:
                                raw_tools = parsed.get("target_tools")
                                decision = {
                                    "intent": intent_val,
                                    "confidence": conf_val,
                                    "method": "llm",
                                    "target_workflow_id": parsed.get("target_workflow_id"),
                                    "target_tools": [str(t) for t in raw_tools]
                                    if isinstance(raw_tools, list)
                                    else [],
                                    "reasoning": str(
                                        parsed.get("reasoning")
                                        or "Classified by structured LLM RouteDecision."
                                    ),
                                }
                                span.set_outputs(decision)
                                return decision
                    except ProviderError:
                        if strategy == "llm_only":
                            raise
                    except Exception as exc:
                        if strategy == "llm_only":
                            raise ProviderError(
                                "LLM intent classification returned invalid structured response."
                            ) from exc

            # 3. Deterministic fallback
            decision = self._deterministic_fallback(clean_text, fallback_route=fallback_route)
            span.set_outputs(decision)
            return decision
