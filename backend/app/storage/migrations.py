"""Idempotent versioned SQLite migrations creating all 16 domain tables."""

from __future__ import annotations

from datetime import UTC, datetime

from app.core.errors import StorageError
from app.storage.db import DatabaseManager

MIGRATION_001_INITIAL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    applied_at  TEXT NOT NULL
);

-- 1. Provider Profiles (M1, R3, M4 /settings)
CREATE TABLE IF NOT EXISTS provider_profiles (
    id              TEXT PRIMARY KEY,
    category        TEXT NOT NULL CHECK (category IN ('llm', 'embedding', 'ocr')),
    name            TEXT NOT NULL,
    provider_type   TEXT NOT NULL,
    base_url        TEXT NOT NULL DEFAULT '',
    endpoint_url    TEXT NOT NULL DEFAULT '',
    api_key         TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    temperature     REAL NOT NULL DEFAULT 0.2,
    max_tokens      INTEGER NOT NULL DEFAULT 2048,
    timeout_s       REAL NOT NULL DEFAULT 60.0,
    dimensions      INTEGER NOT NULL DEFAULT 384,
    languages       TEXT NOT NULL DEFAULT 'ch,en',
    extra_json      TEXT NOT NULL DEFAULT '{}',
    is_active       INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
    is_default      INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_active_per_cat
    ON provider_profiles(category) WHERE is_active = 1;
CREATE INDEX IF NOT EXISTS idx_provider_category
    ON provider_profiles(category);

-- 2. LangSmith Singleton Config (M1, FU-4, M4 /settings & /monitoring)
CREATE TABLE IF NOT EXISTS langsmith_config (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    enabled         INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    api_key         TEXT NOT NULL DEFAULT '',
    endpoint        TEXT NOT NULL DEFAULT 'https://api.smith.langchain.com',
    project         TEXT NOT NULL DEFAULT 'agent-hub',
    local_recording INTEGER NOT NULL DEFAULT 1 CHECK (local_recording IN (0, 1)),
    last_status     TEXT NOT NULL DEFAULT 'local_only'
                    CHECK (last_status IN ('local_only', 'synced', 'degraded')),
    last_error      TEXT,
    last_checked_at TEXT,
    updated_at      TEXT NOT NULL
);

-- 3. Chat & Context Sessions (M2, M3, M4 /chat & /context)
CREATE TABLE IF NOT EXISTS sessions (
    id                  TEXT PRIMARY KEY,
    title               TEXT NOT NULL DEFAULT 'New Session',
    system_prompt       TEXT NOT NULL DEFAULT '',
    summary             TEXT NOT NULL DEFAULT '',
    max_tokens          INTEGER NOT NULL DEFAULT 16000,
    compaction_count    INTEGER NOT NULL DEFAULT 0,
    last_compacted_at   TEXT,
    default_mode        TEXT NOT NULL DEFAULT 'auto'
                        CHECK (default_mode IN ('auto', 'chat', 'wiki_qa', 'workflow')),
    default_workflow_id TEXT,
    metadata_json       TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);

-- 4. Session Messages (M2, M3, M4 /chat & /context)
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content         TEXT NOT NULL,
    token_estimate  INTEGER NOT NULL DEFAULT 0,
    is_compacted    INTEGER NOT NULL DEFAULT 0 CHECK (is_compacted IN (0, 1)),
    in_window       INTEGER NOT NULL DEFAULT 1 CHECK (in_window IN (0, 1)),
    intent_json     TEXT,
    wiki_hits_json  TEXT,
    tool_calls_json TEXT,
    workflow_run_id TEXT,
    trace_id        TEXT,
    usage_json      TEXT,
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session_created ON messages(session_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_messages_trace ON messages(trace_id);

-- 5. Context Pinned Attachments (M2, M4 /chat & /context)
CREATE TABLE IF NOT EXISTS context_attachments (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    source_type     TEXT NOT NULL CHECK (source_type IN ('wiki', 'ocr', 'custom', 'file')),
    source_id       TEXT,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL,
    token_estimate  INTEGER NOT NULL DEFAULT 0,
    is_pinned       INTEGER NOT NULL DEFAULT 1 CHECK (is_pinned IN (0, 1)),
    metadata_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_session
    ON context_attachments(session_id, created_at ASC);

-- 6. Workflows (M3, M4 /workflows)
CREATE TABLE IF NOT EXISTS workflows (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    definition_json TEXT NOT NULL,
    is_template     INTEGER NOT NULL DEFAULT 0 CHECK (is_template IN (0, 1)),
    version         INTEGER NOT NULL DEFAULT 1,
    last_run_status TEXT CHECK (
        last_run_status IS NULL
        OR last_run_status IN ('pending', 'running', 'completed', 'failed', 'cancelled')
    ),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workflows_updated ON workflows(updated_at DESC);

-- 7. Workflow Runs (M3, M4 /workflows)
CREATE TABLE IF NOT EXISTS workflow_runs (
    id               TEXT PRIMARY KEY,
    workflow_id      TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    session_id       TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    trace_id         TEXT,
    status           TEXT NOT NULL CHECK (
        status IN ('pending', 'running', 'completed', 'failed', 'cancelled')
    ),
    input_json       TEXT NOT NULL DEFAULT '{}',
    output_json      TEXT,
    error_message    TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    started_at       TEXT NOT NULL,
    finished_at      TEXT,
    latency_ms       REAL
);
CREATE INDEX IF NOT EXISTS idx_wf_runs_workflow ON workflow_runs(workflow_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_wf_runs_trace ON workflow_runs(trace_id);

-- 8. Workflow Step Logs (M3, M4 /workflows)
CREATE TABLE IF NOT EXISTS workflow_step_logs (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    step_index    INTEGER NOT NULL,
    node_id       TEXT NOT NULL,
    node_name     TEXT NOT NULL DEFAULT '',
    node_type     TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (
        status IN ('pending', 'running', 'completed', 'failed', 'skipped')
    ),
    input_json    TEXT,
    output_json   TEXT,
    error_message TEXT,
    attempt       INTEGER NOT NULL DEFAULT 1,
    started_at    TEXT,
    finished_at   TEXT,
    latency_ms    REAL
);
CREATE INDEX IF NOT EXISTS idx_wf_step_logs_run ON workflow_step_logs(run_id, step_index ASC);

-- 9. Wiki Documents (M2, M4 /wiki)
CREATE TABLE IF NOT EXISTS wiki_documents (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    source_type     TEXT NOT NULL CHECK (
        source_type IN ('manual', 'markdown', 'text', 'ocr', 'file')
    ),
    source_ref      TEXT,
    tags_json       TEXT NOT NULL DEFAULT '[]',
    raw_content     TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    chunk_count     INTEGER NOT NULL DEFAULT 0,
    embedding_model TEXT NOT NULL DEFAULT '',
    embedding_dim   INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wiki_docs_updated ON wiki_documents(updated_at DESC);

-- 10. Wiki Chunks + Canonical Float32 Embedding BLOB (M2, M4 /wiki)
CREATE TABLE IF NOT EXISTS wiki_chunks (
    id                TEXT PRIMARY KEY,
    document_id       TEXT NOT NULL REFERENCES wiki_documents(id) ON DELETE CASCADE,
    chunk_index       INTEGER NOT NULL,
    content           TEXT NOT NULL,
    tokenized_content TEXT NOT NULL,
    char_count        INTEGER NOT NULL DEFAULT 0,
    token_estimate    INTEGER NOT NULL DEFAULT 0,
    embedding_blob    BLOB,
    embedding_dim     INTEGER NOT NULL DEFAULT 0,
    embedding_model   TEXT NOT NULL DEFAULT '',
    metadata_json     TEXT NOT NULL DEFAULT '{}',
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wiki_chunks_doc ON wiki_chunks(document_id, chunk_index ASC);

-- 11. Wiki FTS5 Virtual Table (unicode61 + Python CJK/EN Pre-Tokenization)
CREATE VIRTUAL TABLE IF NOT EXISTS wiki_chunks_fts USING fts5(
    chunk_id UNINDEXED,
    document_id UNINDEXED,
    title,
    tokenized_content,
    tokenize='unicode61'
);

-- 12. OCR Jobs (M2, M4 /ocr & /chat quick dropzone)
CREATE TABLE IF NOT EXISTS ocr_jobs (
    id              TEXT PRIMARY KEY,
    filename        TEXT NOT NULL,
    mime_type       TEXT NOT NULL,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_sha256     TEXT NOT NULL,
    file_path       TEXT NOT NULL,
    engine          TEXT NOT NULL,
    languages       TEXT NOT NULL DEFAULT 'ch,en',
    status          TEXT NOT NULL CHECK (status IN ('completed', 'failed')),
    extracted_text  TEXT NOT NULL DEFAULT '',
    blocks_json     TEXT NOT NULL DEFAULT '[]',
    mean_confidence REAL NOT NULL DEFAULT 0.0,
    char_count      INTEGER NOT NULL DEFAULT 0,
    latency_ms      REAL NOT NULL DEFAULT 0.0,
    error_message   TEXT,
    session_id      TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    trace_id        TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ocr_jobs_created ON ocr_jobs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ocr_jobs_sha ON ocr_jobs(file_sha256);

-- 13. MCP Server Registry (M3, M4 /tools-mcp)
CREATE TABLE IF NOT EXISTS mcp_servers (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    transport       TEXT NOT NULL CHECK (transport IN ('stdio', 'sse', 'streamable_http')),
    command         TEXT,
    args_json       TEXT NOT NULL DEFAULT '[]',
    env_json        TEXT NOT NULL DEFAULT '{}',
    url             TEXT,
    headers_json    TEXT NOT NULL DEFAULT '{}',
    is_builtin_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin_demo IN (0, 1)),
    enabled         INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    last_status     TEXT NOT NULL DEFAULT 'disconnected'
                    CHECK (last_status IN ('connected', 'disconnected', 'error')),
    last_error      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

-- 14. Intent Rules & Router Config (M3, M4 /workflows & /settings)
CREATE TABLE IF NOT EXISTS intent_rules (
    id                 TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    intent             TEXT NOT NULL,
    pattern            TEXT NOT NULL,
    match_type         TEXT NOT NULL DEFAULT 'keyword'
                       CHECK (match_type IN ('keyword', 'regex', 'config')),
    priority           INTEGER NOT NULL DEFAULT 100,
    confidence         REAL NOT NULL DEFAULT 0.92,
    target_workflow_id TEXT REFERENCES workflows(id) ON DELETE SET NULL,
    target_tools_json  TEXT NOT NULL DEFAULT '[]',
    enabled            INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    description        TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_intent_rules_priority ON intent_rules(enabled DESC, priority ASC);

-- 15. Observability Trace Runs & Spans (M1, FU-4, M4 /monitoring)
CREATE TABLE IF NOT EXISTS trace_runs (
    id                    TEXT PRIMARY KEY,
    trace_id              TEXT NOT NULL,
    parent_run_id         TEXT,
    name                  TEXT NOT NULL,
    run_type              TEXT NOT NULL CHECK (
        run_type IN (
            'chain', 'workflow', 'intent', 'wiki', 'context',
            'llm', 'embedding', 'ocr', 'tool', 'mcp'
        )
    ),
    status                TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    provider              TEXT,
    model                 TEXT,
    session_id            TEXT,
    workflow_run_id       TEXT,
    inputs_json           TEXT NOT NULL DEFAULT '{}',
    outputs_json          TEXT NOT NULL DEFAULT '{}',
    error_message         TEXT,
    prompt_tokens         INTEGER NOT NULL DEFAULT 0,
    completion_tokens     INTEGER NOT NULL DEFAULT 0,
    total_tokens          INTEGER NOT NULL DEFAULT 0,
    latency_ms            REAL NOT NULL DEFAULT 0.0,
    langsmith_sync_status TEXT NOT NULL DEFAULT 'disabled' CHECK (
        langsmith_sync_status IN ('disabled', 'synced', 'degraded', 'pending')
    ),
    langsmith_run_id      TEXT,
    langsmith_url         TEXT,
    langsmith_error       TEXT,
    metadata_json         TEXT NOT NULL DEFAULT '{}',
    started_at            TEXT NOT NULL,
    ended_at              TEXT
);
CREATE INDEX IF NOT EXISTS idx_trace_runs_trace_id ON trace_runs(trace_id, started_at ASC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_started ON trace_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_type_status
    ON trace_runs(run_type, status, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_model ON trace_runs(model, started_at DESC);

-- 16. LLM / Embedding / OCR Usage Events (M1, FU-4, M4 /monitoring)
CREATE TABLE IF NOT EXISTS llm_usage_events (
    id                TEXT PRIMARY KEY,
    trace_id          TEXT NOT NULL,
    run_id            TEXT REFERENCES trace_runs(id) ON DELETE CASCADE,
    run_type          TEXT NOT NULL DEFAULT 'llm' CHECK (run_type IN ('llm', 'embedding', 'ocr')),
    provider          TEXT NOT NULL,
    model             TEXT NOT NULL,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    latency_ms        REAL NOT NULL DEFAULT 0.0,
    status            TEXT NOT NULL CHECK (status IN ('ok', 'error')),
    error_message     TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_created ON llm_usage_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_provider_model
    ON llm_usage_events(provider, model, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_trace ON llm_usage_events(trace_id);
"""

MIGRATION_002_RERANK_AND_QUERY_REWRITE = """
PRAGMA foreign_keys = OFF;
BEGIN;

CREATE TABLE provider_profiles_new (
    id              TEXT PRIMARY KEY,
    category        TEXT NOT NULL CHECK (category IN ('llm', 'embedding', 'ocr', 'rerank')),
    name            TEXT NOT NULL,
    provider_type   TEXT NOT NULL,
    base_url        TEXT NOT NULL DEFAULT '',
    endpoint_url    TEXT NOT NULL DEFAULT '',
    api_key         TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    temperature     REAL NOT NULL DEFAULT 0.2,
    max_tokens      INTEGER NOT NULL DEFAULT 2048,
    timeout_s       REAL NOT NULL DEFAULT 60.0,
    dimensions      INTEGER NOT NULL DEFAULT 384,
    languages       TEXT NOT NULL DEFAULT 'ch,en',
    extra_json      TEXT NOT NULL DEFAULT '{}',
    is_active       INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
    is_default      INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
INSERT INTO provider_profiles_new (
    id, category, name, provider_type, base_url, endpoint_url, api_key,
    model, temperature, max_tokens, timeout_s, dimensions, languages,
    extra_json, is_active, is_default, created_at, updated_at
)
SELECT
    id, category, name, provider_type, base_url, endpoint_url, api_key,
    model, temperature, max_tokens, timeout_s, dimensions, languages,
    extra_json, is_active, is_default, created_at, updated_at
FROM provider_profiles;
DROP TABLE provider_profiles;
ALTER TABLE provider_profiles_new RENAME TO provider_profiles;
CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_active_per_cat
    ON provider_profiles(category) WHERE is_active = 1;
CREATE INDEX IF NOT EXISTS idx_provider_category
    ON provider_profiles(category);

CREATE TABLE trace_runs_new (
    id                    TEXT PRIMARY KEY,
    trace_id              TEXT NOT NULL,
    parent_run_id         TEXT,
    name                  TEXT NOT NULL,
    run_type              TEXT NOT NULL CHECK (
        run_type IN (
            'chain', 'workflow', 'intent', 'wiki', 'context',
            'llm', 'embedding', 'ocr', 'rerank', 'query_rewrite', 'tool', 'mcp'
        )
    ),
    status                TEXT NOT NULL CHECK (status IN ('running', 'ok', 'error')),
    provider              TEXT,
    model                 TEXT,
    session_id            TEXT,
    workflow_run_id       TEXT,
    inputs_json           TEXT NOT NULL DEFAULT '{}',
    outputs_json          TEXT NOT NULL DEFAULT '{}',
    error_message         TEXT,
    prompt_tokens         INTEGER NOT NULL DEFAULT 0,
    completion_tokens     INTEGER NOT NULL DEFAULT 0,
    total_tokens          INTEGER NOT NULL DEFAULT 0,
    latency_ms            REAL NOT NULL DEFAULT 0.0,
    langsmith_sync_status TEXT NOT NULL DEFAULT 'disabled' CHECK (
        langsmith_sync_status IN ('disabled', 'synced', 'degraded', 'pending')
    ),
    langsmith_run_id      TEXT,
    langsmith_url         TEXT,
    langsmith_error       TEXT,
    metadata_json         TEXT NOT NULL DEFAULT '{}',
    started_at            TEXT NOT NULL,
    ended_at              TEXT
);
INSERT INTO trace_runs_new (
    id, trace_id, parent_run_id, name, run_type, status, provider, model,
    session_id, workflow_run_id, inputs_json, outputs_json, error_message,
    prompt_tokens, completion_tokens, total_tokens, latency_ms,
    langsmith_sync_status, langsmith_run_id, langsmith_url, langsmith_error,
    metadata_json, started_at, ended_at
)
SELECT
    id, trace_id, parent_run_id, name, run_type, status, provider, model,
    session_id, workflow_run_id, inputs_json, outputs_json, error_message,
    prompt_tokens, completion_tokens, total_tokens, latency_ms,
    langsmith_sync_status, langsmith_run_id, langsmith_url, langsmith_error,
    metadata_json, started_at, ended_at
FROM trace_runs;
DROP TABLE trace_runs;
ALTER TABLE trace_runs_new RENAME TO trace_runs;
CREATE INDEX IF NOT EXISTS idx_trace_runs_trace_id ON trace_runs(trace_id, started_at ASC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_started ON trace_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_type_status
    ON trace_runs(run_type, status, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_trace_runs_model ON trace_runs(model, started_at DESC);

CREATE TABLE llm_usage_events_new (
    id                TEXT PRIMARY KEY,
    trace_id          TEXT NOT NULL,
    run_id            TEXT REFERENCES trace_runs(id) ON DELETE CASCADE,
    run_type          TEXT NOT NULL DEFAULT 'llm'
                      CHECK (run_type IN ('llm', 'embedding', 'ocr', 'rerank')),
    provider          TEXT NOT NULL,
    model             TEXT NOT NULL,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    latency_ms        REAL NOT NULL DEFAULT 0.0,
    status            TEXT NOT NULL CHECK (status IN ('ok', 'error')),
    error_message     TEXT,
    created_at        TEXT NOT NULL
);
INSERT INTO llm_usage_events_new (
    id, trace_id, run_id, run_type, provider, model,
    prompt_tokens, completion_tokens, total_tokens,
    latency_ms, status, error_message, created_at
)
SELECT
    id, trace_id, run_id, run_type, provider, model,
    prompt_tokens, completion_tokens, total_tokens,
    latency_ms, status, error_message, created_at
FROM llm_usage_events;
DROP TABLE llm_usage_events;
ALTER TABLE llm_usage_events_new RENAME TO llm_usage_events;
CREATE INDEX IF NOT EXISTS idx_usage_created ON llm_usage_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_provider_model
    ON llm_usage_events(provider, model, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_trace ON llm_usage_events(trace_id);

COMMIT;
PRAGMA foreign_keys = ON;
"""

MIGRATIONS: list[tuple[str, str, str]] = [
    ("001", "initial_16_domain_tables", MIGRATION_001_INITIAL),
    ("002", "rerank_and_query_rewrite", MIGRATION_002_RERANK_AND_QUERY_REWRITE),
]


async def run_migrations(db: DatabaseManager) -> list[str]:
    """Run all pending SQLite schema migrations idempotently."""
    applied_now: list[str] = []
    async with db.lock:
        conn = db.connection
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version     TEXT PRIMARY KEY,
                name        TEXT NOT NULL,
                applied_at  TEXT NOT NULL
            )
            """
        )
        await conn.commit()

        cur = await conn.execute("SELECT version FROM schema_migrations")
        rows = await cur.fetchall()
        await cur.close()
        existing = {str(r["version"]) for r in rows}

        for version, name, sql in MIGRATIONS:
            if version in existing:
                continue
            await conn.executescript(sql)
            fk_cur = await conn.execute("PRAGMA foreign_key_check")
            fk_rows = await fk_cur.fetchall()
            await fk_cur.close()
            if fk_rows:
                raise StorageError(
                    "Foreign key check failed after migration.",
                    details={"version": version, "violations": len(fk_rows)},
                )
            now = datetime.now(UTC).isoformat()
            await conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, now),
            )
            await conn.commit()
            applied_now.append(version)

    return applied_now
