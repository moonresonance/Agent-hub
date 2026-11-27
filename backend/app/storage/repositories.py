"""Typed async SQLite repositories for M1 configuration and observability."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any

from app.core.errors import ConflictError, NotFoundError
from app.core.logging import (
    is_masked_or_empty,
    is_secret_key_name,
    is_secret_value,
    redact_obj,
    redact_text,
)
from app.storage.db import DatabaseManager


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _json_safe_value(val: Any) -> Any:
    if isinstance(val, dict):
        return {str(k): _json_safe_value(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_safe_value(item) for item in val]
    if isinstance(val, float):
        if not math.isfinite(val):
            return str(val)
        return val
    if isinstance(val, int) and not isinstance(val, bool) and val.bit_length() > 10000:
        return f"<int:{val.bit_length()} bits>"
    return val


def _safe_json_dumps(obj: Any) -> str:
    redacted = redact_obj(obj)
    try:
        return json.dumps(redacted, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError):
        try:
            return json.dumps(
                _json_safe_value(redacted),
                ensure_ascii=False,
                allow_nan=False,
                default=str,
            )
        except Exception:
            return json.dumps(
                {"_serialization_fallback": redact_text(str(redacted))},
                ensure_ascii=False,
            )


def _merge_extra_preserving_secrets(
    incoming_extra: Any,
    existing_extra_json: str | None,
) -> dict[str, Any]:
    """Preserve stored extra when omitted, and preserve blank/masked secret header values."""
    existing_extra: dict[str, Any] = {}
    if existing_extra_json:
        try:
            parsed = json.loads(existing_extra_json or "{}")
            if isinstance(parsed, dict):
                existing_extra = parsed
        except json.JSONDecodeError:
            existing_extra = {}

    if incoming_extra is None:
        return existing_extra
    if not isinstance(incoming_extra, dict):
        return {}
    merged = dict(incoming_extra)
    incoming_headers = merged.get("headers")
    if isinstance(incoming_headers, dict) and isinstance(existing_extra.get("headers"), dict):
        existing_lower = {
            str(k).lower(): str(v)
            for k, v in existing_extra["headers"].items()
            if v is not None
        }
        new_headers = dict(incoming_headers)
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
        merged["headers"] = new_headers
    return merged


class ProviderRepository:
    """Data access layer for provider_profiles table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def count_profiles(self, category: str | None = None) -> int:
        if category:
            row = await self.db.fetchone(
                "SELECT COUNT(*) AS cnt FROM provider_profiles WHERE category = ?",
                (category,),
            )
        else:
            row = await self.db.fetchone("SELECT COUNT(*) AS cnt FROM provider_profiles")
        return int(row["cnt"]) if row else 0

    async def list_profiles(self, category: str | None = None) -> list[dict[str, Any]]:
        if category:
            rows = await self.db.fetchall(
                """
                SELECT * FROM provider_profiles
                WHERE category = ?
                ORDER BY is_active DESC, is_default DESC, created_at ASC
                """,
                (category,),
            )
        else:
            rows = await self.db.fetchall(
                """
                SELECT * FROM provider_profiles
                ORDER BY category ASC, is_active DESC, is_default DESC, created_at ASC
                """
            )
        return [self._row_to_dict(r) for r in rows]

    async def get_profile(self, profile_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            "SELECT * FROM provider_profiles WHERE id = ?",
            (profile_id,),
        )
        return self._row_to_dict(row) if row else None

    async def get_active_profile(self, category: str) -> dict[str, Any] | None:
        row = await self.db.fetchone(
            "SELECT * FROM provider_profiles WHERE category = ? AND is_active = 1 LIMIT 1",
            (category,),
        )
        return self._row_to_dict(row) if row else None

    async def upsert_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        """Upsert a single provider profile while preserving masked/empty api_key."""
        now = _now_iso()
        profile_id = str(data["id"])
        category = str(data["category"])
        async with self.db.transaction() as conn:
            cur = await conn.execute(
                "SELECT category, api_key, extra_json, is_active, is_default "
                "FROM provider_profiles WHERE id = ?",
                (profile_id,),
            )
            existing = await cur.fetchone()
            await cur.close()

            if existing is not None and str(existing["category"]) != category:
                raise ConflictError(
                    f"Provider profile '{profile_id}' already belongs to category "
                    f"'{existing['category']}', not '{category}'."
                )

            incoming_key = data.get("api_key")
            if existing is not None and is_masked_or_empty(incoming_key):
                resolved_key = str(existing["api_key"])
            else:
                resolved_key = "" if incoming_key is None else str(incoming_key)

            is_active = 1 if data.get("is_active") else 0
            if is_active:
                await conn.execute(
                    "UPDATE provider_profiles SET is_active = 0, updated_at = ? WHERE category = ?",
                    (now, category),
                )

            merged_extra = _merge_extra_preserving_secrets(
                data.get("extra"),
                str(existing["extra_json"]) if existing is not None else None,
            )
            extra_json = json.dumps(merged_extra, ensure_ascii=False)
            if existing is None:
                await conn.execute(
                    """
                    INSERT INTO provider_profiles (
                        id, category, name, provider_type, base_url, endpoint_url, api_key,
                        model, temperature, max_tokens, timeout_s, dimensions, languages,
                        extra_json, is_active, is_default, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        profile_id,
                        category,
                        str(data["name"]),
                        str(data["provider_type"]),
                        str(data.get("base_url", "")),
                        str(data.get("endpoint_url", "")),
                        resolved_key,
                        str(data.get("model", "")),
                        float(data.get("temperature", 0.2)),
                        int(data.get("max_tokens", 2048)),
                        float(data.get("timeout_s", 60.0)),
                        int(data.get("dimensions", 384)),
                        str(data.get("languages", "ch,en")),
                        extra_json,
                        is_active,
                        1 if data.get("is_default") else 0,
                        now,
                        now,
                    ),
                )
            else:
                await conn.execute(
                    """
                    UPDATE provider_profiles SET
                        category = ?, name = ?, provider_type = ?, base_url = ?, endpoint_url = ?,
                        api_key = ?, model = ?, temperature = ?, max_tokens = ?, timeout_s = ?,
                        dimensions = ?, languages = ?, extra_json = ?, is_active = ?,
                        is_default = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        category,
                        str(data["name"]),
                        str(data["provider_type"]),
                        str(data.get("base_url", "")),
                        str(data.get("endpoint_url", "")),
                        resolved_key,
                        str(data.get("model", "")),
                        float(data.get("temperature", 0.2)),
                        int(data.get("max_tokens", 2048)),
                        float(data.get("timeout_s", 60.0)),
                        int(data.get("dimensions", 384)),
                        str(data.get("languages", "ch,en")),
                        extra_json,
                        is_active,
                        1 if data.get("is_default", existing["is_default"]) else 0,
                        now,
                        profile_id,
                    ),
                )

        stored = await self.get_profile(profile_id)
        assert stored is not None
        return stored

    async def upsert_batch(
        self,
        profiles_by_category: dict[str, list[dict[str, Any]]],
        active_ids: dict[str, str | None],
    ) -> None:
        """Atomically upsert provider profiles and update active selection per category."""
        now = _now_iso()
        async with self.db.transaction() as conn:
            for category, items in profiles_by_category.items():
                for item in items:
                    profile_id = str(item["id"])
                    cur = await conn.execute(
                        "SELECT category, api_key, extra_json, is_active, is_default "
                        "FROM provider_profiles WHERE id = ?",
                        (profile_id,),
                    )
                    existing = await cur.fetchone()
                    await cur.close()

                    if existing is not None and str(existing["category"]) != category:
                        raise ConflictError(
                            f"Provider profile '{profile_id}' already belongs to category "
                            f"'{existing['category']}', not '{category}'."
                        )

                    incoming_key = item.get("api_key")
                    if existing is not None and is_masked_or_empty(incoming_key):
                        resolved_key = str(existing["api_key"])
                    elif is_masked_or_empty(incoming_key):
                        resolved_key = ""
                    else:
                        resolved_key = str(incoming_key)

                    merged_extra = _merge_extra_preserving_secrets(
                        item.get("extra"),
                        str(existing["extra_json"]) if existing is not None else None,
                    )
                    extra_json = json.dumps(merged_extra, ensure_ascii=False)
                    if existing is None:
                        await conn.execute(
                            """
                            INSERT INTO provider_profiles (
                                id, category, name, provider_type, base_url, endpoint_url, api_key,
                                model, temperature, max_tokens, timeout_s, dimensions, languages,
                                extra_json, is_active, is_default, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                            """,
                            (
                                profile_id,
                                category,
                                str(item["name"]),
                                str(item["provider_type"]),
                                str(item.get("base_url", "")),
                                str(item.get("endpoint_url", "")),
                                resolved_key,
                                str(item.get("model", "")),
                                float(item.get("temperature", 0.2)),
                                int(item.get("max_tokens", 2048)),
                                float(item.get("timeout_s", 60.0)),
                                int(item.get("dimensions", 384)),
                                str(item.get("languages", "ch,en")),
                                extra_json,
                                1 if item.get("is_default") else 0,
                                now,
                                now,
                            ),
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE provider_profiles SET
                                name = ?, provider_type = ?, base_url = ?, endpoint_url = ?,
                                api_key = ?, model = ?, temperature = ?, max_tokens = ?,
                                timeout_s = ?, dimensions = ?, languages = ?, extra_json = ?,
                                updated_at = ?
                            WHERE id = ? AND category = ?
                            """,
                            (
                                str(item["name"]),
                                str(item["provider_type"]),
                                str(item.get("base_url", "")),
                                str(item.get("endpoint_url", "")),
                                resolved_key,
                                str(item.get("model", "")),
                                float(item.get("temperature", 0.2)),
                                int(item.get("max_tokens", 2048)),
                                float(item.get("timeout_s", 60.0)),
                                int(item.get("dimensions", 384)),
                                str(item.get("languages", "ch,en")),
                                extra_json,
                                now,
                                profile_id,
                                category,
                            ),
                        )

            for category, target_id in active_ids.items():
                if not target_id:
                    continue
                cur = await conn.execute(
                    "SELECT id FROM provider_profiles WHERE id = ? AND category = ?",
                    (target_id, category),
                )
                target_row = await cur.fetchone()
                await cur.close()
                if target_row is None:
                    raise NotFoundError(
                        f"Active {category} profile '{target_id}' does not exist."
                    )
                await conn.execute(
                    "UPDATE provider_profiles SET is_active = 0, updated_at = ? WHERE category = ?",
                    (now, category),
                )
                await conn.execute(
                    "UPDATE provider_profiles SET is_active = 1, updated_at = ? WHERE id = ?",
                    (now, target_id),
                )

    async def delete_profile(self, profile_id: str) -> None:
        async with self.db.transaction() as conn:
            cur = await conn.execute(
                "SELECT id, category, is_active FROM provider_profiles WHERE id = ?",
                (profile_id,),
            )
            row = await cur.fetchone()
            await cur.close()
            if row is None:
                raise NotFoundError(f"Provider profile '{profile_id}' not found.")
            if int(row["is_active"]) == 1:
                raise ConflictError("Cannot delete an active provider profile.")

            cur_cnt = await conn.execute(
                "SELECT COUNT(*) AS cnt FROM provider_profiles WHERE category = ?",
                (row["category"],),
            )
            cnt_row = await cur_cnt.fetchone()
            await cur_cnt.close()
            if cnt_row and int(cnt_row["cnt"]) <= 1:
                raise ConflictError("Cannot delete the sole provider profile in a category.")

            await conn.execute("DELETE FROM provider_profiles WHERE id = ?", (profile_id,))

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "category": str(row["category"]),
            "name": str(row["name"]),
            "provider_type": str(row["provider_type"]),
            "base_url": str(row["base_url"]),
            "endpoint_url": str(row["endpoint_url"]),
            "api_key": str(row["api_key"]),
            "model": str(row["model"]),
            "temperature": float(row["temperature"]),
            "max_tokens": int(row["max_tokens"]),
            "timeout_s": float(row["timeout_s"]),
            "dimensions": int(row["dimensions"]),
            "languages": str(row["languages"]),
            "extra": json.loads(row["extra_json"] or "{}"),
            "is_active": bool(row["is_active"]),
            "is_default": bool(row["is_default"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }


class LangSmithConfigRepository:
    """Data access layer for singleton langsmith_config table."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def get_config(self) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT * FROM langsmith_config WHERE id = 1")
        return self._row_to_dict(row) if row else None

    async def ensure_default(self, defaults: dict[str, Any]) -> dict[str, Any]:
        existing = await self.get_config()
        if existing is not None:
            return existing
        now = _now_iso()
        status = "local_only"
        await self.db.execute(
            """
            INSERT INTO langsmith_config (
                id, enabled, api_key, endpoint, project, local_recording,
                last_status, last_error, last_checked_at, updated_at
            ) VALUES (1, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
            """,
            (
                1 if defaults.get("enabled") else 0,
                str(defaults.get("api_key", "")),
                str(defaults.get("endpoint", "https://api.smith.langchain.com")),
                str(defaults.get("project", "agent-hub")),
                1 if defaults.get("local_recording", True) else 0,
                status,
                now,
            ),
        )
        created = await self.get_config()
        assert created is not None
        return created

    async def update_config(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now_iso()
        existing = await self.get_config()
        incoming_key = data.get("api_key")
        if existing is not None and is_masked_or_empty(incoming_key):
            resolved_key = existing["api_key"]
        elif is_masked_or_empty(incoming_key):
            resolved_key = ""
        else:
            resolved_key = str(incoming_key)

        enabled = bool(data.get("enabled", existing["enabled"] if existing else False))
        endpoint = str(
            data.get(
                "endpoint",
                existing["endpoint"] if existing else "https://api.smith.langchain.com",
            )
        ).strip()
        project = str(
            data.get("project", existing["project"] if existing else "agent-hub")
        ).strip() or "agent-hub"
        local_recording = bool(
            data.get("local_recording", existing["local_recording"] if existing else True)
        )
        default_status = "local_only"

        if existing is None:
            await self.db.execute(
                """
                INSERT INTO langsmith_config (
                    id, enabled, api_key, endpoint, project, local_recording,
                    last_status, last_error, last_checked_at, updated_at
                ) VALUES (1, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
                """,
                (
                    1 if enabled else 0,
                    resolved_key,
                    endpoint,
                    project,
                    1 if local_recording else 0,
                    default_status,
                    now,
                ),
            )
        else:
            prev_enabled = bool(existing["enabled"])
            key_changed = resolved_key != str(existing["api_key"])
            endpoint_changed = endpoint != str(existing["endpoint"])
            enabled_turned_on = (not prev_enabled) and enabled

            if (
                not (enabled and resolved_key)
                or key_changed
                or endpoint_changed
                or enabled_turned_on
            ):
                next_status = "local_only"
                next_error = None
            else:
                next_status = str(existing.get("last_status") or default_status)
                next_error = existing.get("last_error")

            await self.db.execute(
                """
                UPDATE langsmith_config SET
                    enabled = ?, api_key = ?, endpoint = ?, project = ?,
                    local_recording = ?, last_status = ?, last_error = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    1 if enabled else 0,
                    resolved_key,
                    endpoint,
                    project,
                    1 if local_recording else 0,
                    next_status,
                    next_error,
                    now,
                ),
            )
        updated = await self.get_config()
        assert updated is not None
        return updated

    async def update_status(self, status: str, error_message: str | None = None) -> None:
        now = _now_iso()
        safe_error = redact_text(error_message) if error_message else None
        await self.db.execute(
            """
            UPDATE langsmith_config
            SET last_status = ?, last_error = ?, last_checked_at = ?, updated_at = ?
            WHERE id = 1
            """,
            (status, safe_error, now, now),
        )

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "enabled": bool(row["enabled"]),
            "api_key": str(row["api_key"]),
            "endpoint": str(row["endpoint"]),
            "project": str(row["project"]),
            "local_recording": bool(row["local_recording"]),
            "last_status": str(row["last_status"]),
            "last_error": row["last_error"],
            "last_checked_at": row["last_checked_at"],
            "updated_at": str(row["updated_at"]),
        }


class ObservabilityRepository:
    """Data access layer for trace_runs and llm_usage_events tables."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def insert_trace_run(self, run: dict[str, Any]) -> None:
        inputs_json = _safe_json_dumps(run.get("inputs", {}))
        metadata_json = _safe_json_dumps(run.get("metadata", {}))
        await self.db.execute(
            """
            INSERT INTO trace_runs (
                id, trace_id, parent_run_id, name, run_type, status, provider, model,
                session_id, workflow_run_id, inputs_json, outputs_json, error_message,
                prompt_tokens, completion_tokens, total_tokens, latency_ms,
                langsmith_sync_status, langsmith_run_id, langsmith_url, langsmith_error,
                metadata_json, started_at, ended_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}',
                NULL, 0, 0, 0, 0.0, ?, ?, ?, NULL, ?, ?, NULL
            )
            """,
            (
                run["id"],
                run["trace_id"],
                run.get("parent_run_id"),
                run["name"],
                run["run_type"],
                run.get("status", "running"),
                run.get("provider"),
                run.get("model"),
                run.get("session_id"),
                run.get("workflow_run_id"),
                inputs_json,
                run.get("langsmith_sync_status", "disabled"),
                run.get("langsmith_run_id"),
                run.get("langsmith_url"),
                metadata_json,
                run["started_at"],
            ),
        )

    async def finish_trace_run(
        self,
        run_id: str,
        *,
        status: str,
        outputs: dict[str, Any],
        error_message: str | None,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        latency_ms: float,
        langsmith_sync_status: str,
        langsmith_run_id: str | None,
        langsmith_url: str | None,
        langsmith_error: str | None,
        ended_at: str,
    ) -> None:
        outputs_json = _safe_json_dumps(outputs)
        safe_error = redact_text(error_message) if error_message else None
        safe_ls_err = redact_text(langsmith_error) if langsmith_error else None
        await self.db.execute(
            """
            UPDATE trace_runs SET
                status = ?, outputs_json = ?, error_message = ?,
                prompt_tokens = ?, completion_tokens = ?, total_tokens = ?,
                latency_ms = ?, langsmith_sync_status = ?, langsmith_run_id = ?,
                langsmith_url = ?, langsmith_error = ?, ended_at = ?
            WHERE id = ?
            """,
            (
                status,
                outputs_json,
                safe_error,
                int(prompt_tokens),
                int(completion_tokens),
                int(total_tokens),
                float(latency_ms),
                langsmith_sync_status,
                langsmith_run_id,
                langsmith_url,
                safe_ls_err,
                ended_at,
                run_id,
            ),
        )

    async def update_trace_sync_status(
        self,
        trace_id: str,
        status: str,
        error_message: str | None = None,
    ) -> None:
        safe_err = redact_text(error_message) if error_message else None
        await self.db.execute(
            """
            UPDATE trace_runs
            SET langsmith_sync_status = ?, langsmith_error = ?
            WHERE trace_id = ? AND langsmith_sync_status = 'pending'
            """,
            (status, safe_err, trace_id),
        )

    async def update_trace_run_url(self, run_id: str, langsmith_url: str) -> None:
        await self.db.execute(
            "UPDATE trace_runs SET langsmith_url = ? WHERE id = ?",
            (langsmith_url, run_id),
        )

    async def reconcile_pending_traces(
        self,
        status: str,
        error_message: str | None = None,
    ) -> int:
        safe_err = redact_text(error_message) if error_message else None
        cur = await self.db.execute(
            """
            UPDATE trace_runs
            SET langsmith_sync_status = ?, langsmith_error = ?
            WHERE langsmith_sync_status = 'pending'
            """,
            (status, safe_err),
        )
        return max(0, int(cur.rowcount or 0))

    async def get_trace_degraded_error(self, trace_id: str) -> tuple[bool, str | None]:
        row = await self.db.fetchone(
            """
            SELECT langsmith_error FROM trace_runs
            WHERE trace_id = ? AND langsmith_sync_status = 'degraded'
            LIMIT 1
            """,
            (trace_id,),
        )
        if row is None:
            return False, None
        return True, row["langsmith_error"]

    async def insert_usage_event(self, event: dict[str, Any]) -> None:
        safe_error = redact_text(event["error_message"]) if event.get("error_message") else None
        await self.db.execute(
            """
            INSERT INTO llm_usage_events (
                id, trace_id, run_id, run_type, provider, model,
                prompt_tokens, completion_tokens, total_tokens,
                latency_ms, status, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["id"],
                event["trace_id"],
                event.get("run_id"),
                event.get("run_type", "llm"),
                event["provider"],
                event["model"],
                int(event.get("prompt_tokens", 0)),
                int(event.get("completion_tokens", 0)),
                int(event.get("total_tokens", 0)),
                float(event.get("latency_ms", 0.0)),
                event.get("status", "ok"),
                safe_error,
                event["created_at"],
            ),
        )

    async def list_usage_events(
        self,
        *,
        since_iso: str | None = None,
        run_type: str | None = None,
        status: str | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if since_iso:
            clauses.append("created_at >= ?")
            params.append(since_iso)
        if run_type:
            clauses.append("run_type = ?")
            params.append(run_type)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if model:
            clauses.append("model = ?")
            params.append(model)
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = await self.db.fetchall(
            f"SELECT * FROM llm_usage_events {where} ORDER BY created_at DESC",
            tuple(params),
        )
        return [dict(r) for r in rows]

    async def list_trace_spans_for_summary(
        self,
        *,
        since_iso: str | None = None,
        run_type: str | None = None,
        status: str | None = None,
        model: str | None = None,
        provider: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if since_iso:
            clauses.append("started_at >= ?")
            params.append(since_iso)
        if run_type:
            clauses.append("run_type = ?")
            params.append(run_type)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if model:
            clauses.append("model = ?")
            params.append(model)
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = await self.db.fetchall(
            f"SELECT * FROM trace_runs {where} ORDER BY started_at DESC",
            tuple(params),
        )
        return [self._trace_row_to_dict(r) for r in rows]

    async def list_trace_runs(
        self,
        *,
        since_iso: str | None = None,
        run_type: str | None = None,
        status: str | None = None,
        model: str | None = None,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = ["parent_run_id IS NULL"]
        params: list[Any] = []
        if since_iso:
            clauses.append("started_at >= ?")
            params.append(since_iso)
        if run_type:
            clauses.append(
                "EXISTS (SELECT 1 FROM trace_runs t2 "
                "WHERE t2.trace_id = trace_runs.trace_id AND t2.run_type = ?)"
            )
            params.append(run_type)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if model:
            clauses.append(
                "EXISTS (SELECT 1 FROM trace_runs t2 "
                "WHERE t2.trace_id = trace_runs.trace_id AND t2.model = ?)"
            )
            params.append(model)
        if provider:
            clauses.append(
                "EXISTS (SELECT 1 FROM trace_runs t2 "
                "WHERE t2.trace_id = trace_runs.trace_id AND t2.provider = ?)"
            )
            params.append(provider)
        where = f"WHERE {' AND '.join(clauses)}"
        params.extend([int(limit), int(offset)])
        rows = await self.db.fetchall(
            f"""
            SELECT * FROM trace_runs
            {where}
            ORDER BY started_at DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params),
        )
        return [self._trace_row_to_dict(r) for r in rows]

    async def get_trace_spans(self, trace_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM trace_runs WHERE trace_id = ? ORDER BY started_at ASC",
            (trace_id,),
        )
        return [self._trace_row_to_dict(r) for r in rows]

    @staticmethod
    def _trace_row_to_dict(row: Any) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "trace_id": str(row["trace_id"]),
            "parent_run_id": row["parent_run_id"],
            "name": str(row["name"]),
            "run_type": str(row["run_type"]),
            "status": str(row["status"]),
            "provider": row["provider"],
            "model": row["model"],
            "session_id": row["session_id"],
            "workflow_run_id": row["workflow_run_id"],
            "inputs": json.loads(row["inputs_json"] or "{}"),
            "outputs": json.loads(row["outputs_json"] or "{}"),
            "error_message": row["error_message"],
            "prompt_tokens": int(row["prompt_tokens"]),
            "completion_tokens": int(row["completion_tokens"]),
            "total_tokens": int(row["total_tokens"]),
            "latency_ms": float(row["latency_ms"]),
            "langsmith_sync_status": str(row["langsmith_sync_status"]),
            "langsmith_run_id": row["langsmith_run_id"],
            "langsmith_url": row["langsmith_url"],
            "langsmith_error": row["langsmith_error"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "started_at": str(row["started_at"]),
            "ended_at": row["ended_at"],
        }
