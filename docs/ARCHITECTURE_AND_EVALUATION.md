# `agent-hub` — Architecture & Technical Feasibility Evaluation

**Status:** Authoritative Engineering Reference (v1.0)  
**Target Workspace:** `f:\agent-hub`  
**Runtime Baseline:** Python `3.12.3` (`uv` `.venv`), Vue `3.5+` / Vite `6.x` / TypeScript (`pnpm`)

---

## 1. Executive Summary & Design Goals

`agent-hub` is a **personal, engineering-grade, glass-box Agent Orchestration Workbench** designed for long-term individual development and secondary extension across six core agent capabilities (**Workflow Orchestration, Context Management, MCP & Tool Calling, Wiki Hybrid RAG, OCR Ingestion, and Intent Routing**) with a Vue 3 management & studio UI.

Core architectural pillars:

1. **Zero-Daemon Local Portability:** Runs entirely from a single local Python `3.12` virtual environment (`backend\.venv`) and a single-file SQLite WAL database (`backend/data/agent_hub.db`), eliminating external PostgreSQL/Qdrant/Redis daemon friction on Windows and POSIX workstations.
2. **Offline-First Determinism:** Every subsystem—LLM (`mock`), Embedding (`local_deterministic`), OCR (`mock` / local CPU engines), MCP (`stdio` + mounted `/mcp`), and Observability (SQLite `trace_runs` & `llm_usage_events`)—operates deterministically without external network access or real API keys.
3. **Runtime Provider Hot-Swapping (R3 & Follow-up #4):** Cloud OpenAI-compatible APIs, local Ollama endpoints, custom HTTP/Vision OCR services, and LangSmith remote tracing can be toggled and switched via REST/UI without modifying business code or restarting the server.
4. **Glass-Box Introspection:** Normalized SQLite tables power real-time inspection of Intent routing confidence, Context window token budgets, Wiki BM25 + Cosine + RRF score breakdowns, Workflow step payloads, and hierarchical Token/Latency waterfalls.

---

## 2. R1 Python Backend Framework Feasibility Evaluation

### 2.1 Evaluation Criteria (Derived from R1–R5 & Follow-ups #1/#4)

To satisfy `ORIGINAL_REQUEST.md`, the Python backend framework must support:
1. **Declarative JSON-Editable Workflows from Vue (`/workflows`):** Workflows must be stored as inspectable JSON DAGs/state machines, edited visually or in JSON in the browser, paused/cancelled, and checkpointed per step in queryable SQLite tables.
2. **Explicit Context Window & Pinning Control (`/context`):** Developers must be able to view exact token allocations (`system`, `summary`, `pinned`, `history`), pin/unpin OCR/Wiki artifacts, and trigger compaction directly.
3. **First-Class Official MCP v2 (`mcp>=2.1,<3`):** Must natively host and connect to `stdio`, `SSE`, and `Streamable HTTP` MCP servers without SDK version lock-in.
4. **First-Class Wiki Hybrid RAG, OCR, and Intent Modules:** Must expose clean REST + SSE endpoints and cross-module bridges (`OCR -> Wiki`, `OCR -> Context`) with minimal impedance mismatch.
5. **Hot-Swappable Providers (R3) & Dual Observability (Follow-up #4):** Must switch LLM/Embedding/OCR endpoints at runtime and support always-on local SQLite telemetry plus optional LangSmith tracing without mandatory LangChain runtime coupling.
6. **Low Dependency Footprint & High Testability:** Fast `uv` installation on Windows `Python 3.12` and deterministic `:memory:` pytest execution.

### 2.2 Candidate Comparison Matrix

| Criterion | `deepagents` (`0.7.42`) | `langgraph` (`1.2.24`) | **Lightweight Modular Python Architecture (Selected)** |
|---|---|---|---|
| **Execution Paradigm** | Opinionated autonomous ReAct + subagent + filesystem/todo harness | Code-first Python `StateGraph` compiled via `StateGraph.compile()` | Native JSON-serializable async DAG / state-machine runner (`WorkflowDefinition`) over `FastAPI` + `Pydantic v2` |
| **Vue-Editable JSON Workflows** | Poor — agent loop is implicit and prompt-driven rather than visual step DAG | Friction — requires building a custom dynamic JSON-to-`StateGraph` compiler on top of LangGraph | **Native** — JSON schema is the canonical representation shared directly with Vue `/workflows` |
| **Context & Pinning Transparency** | Managed internally as opaque message lists/scratchpads | Stored inside opaque serialized checkpoint blobs (`langgraph-checkpoint`) | **Full SQLite CRUD** (`sessions`, `messages`, `context_attachments`) with exact token budget accounting |
| **MCP SDK Compatibility** | Pulls `langchain-mcp-adapters 0.3.2`, which pins **`mcp<2.0.0`** (blocks `mcp 2.3.0` `MCPServer` & Streamable HTTP updates) | Ecosystem adapter (`langchain-mcp-adapters`) lags behind `mcp 2.x` | **Direct `mcp>=2.1,<3` (`2.3.0`)** (`MCPServer`, `ClientSession`, `stdio_client`, `streamable_http_client`, `sse_client`) |
| **Wiki / OCR / Intent Coverage** | Not provided; requires custom wrappers anyway | Not provided; graph nodes still must wrap custom services | **First-class acyclic modules** (`ocr/`, `wiki/`, `context/`, `tools/`, `intent/`, `workflow/`) |
| **R3 Hot-Swap (LLM + Emb + OCR)** | Couples strongly to LangChain `BaseChatModel` vendor packages (`langchain-anthropic`, `langchain-google-genai`, etc.) | Requires LangChain model wrapper re-instantiation; no Embedding/OCR registry | **Unified `ProviderRegistry`** + lightweight `httpx`/`openai` clients for `openai_compat`, `ollama`, `http_custom`, `mock` |
| **LangSmith + Offline SQLite (FU-4)** | Couples tracing to LangChain callbacks; heavier setup to mirror normalized local KPIs | Relies on LangChain callback environment globals (`LANGCHAIN_TRACING_V2`) | **Explicit `ObservabilityService`**: always writes SQLite `trace_runs` & `llm_usage_events`; mirrors `RunTree` via standalone `langsmith 0.16.2` only when enabled |
| **Dependency Weight & Churn** | Heavy 4-layer stack (`deepagents -> langchain -> langgraph -> langchain-core`), pre-1.0 API churn | Medium-heavy LangChain core dependency graph | **Minimal, pinned, zero-framework-lock-in** (`fastapi 0.165+`, `pydantic 2.12+`, `aiosqlite`, `httpx`, `openai`, `mcp 2.3.0`, `langsmith 0.16.2`) |

### 2.3 Selection Conclusion & Trade-off Analysis

- **Selected:** **Lightweight Modular Python Architecture** (`FastAPI` + `Pydantic v2` + native async JSON `WorkflowEngine` + official `mcp 2.3.0` + standalone `langsmith 0.16.2`).
- **Rejected as Core Backbone:** `deepagents 0.7.42` and `langgraph 1.2.24`.
- **Explicit Trade-off Acknowledged:** Choosing a native async DAG/state-machine `WorkflowEngine` means writing ~300–500 lines of custom node-dispatch, edge-condition evaluation, retry, cancellation, and SQLite checkpoint persistence logic rather than reusing LangGraph's built-in `StateGraph` runtime. This trade-off is strongly net-positive because (1) every node type (`intent`, `llm`, `wiki`, `ocr`, `tool`, `mcp`, `condition`, `output`) directly consumes/produces inspectable JSON aligned with Vue `WorkflowStudioView`, (2) checkpoints live in normalized `workflow_runs` and `workflow_step_logs` tables rather than opaque blobs, and (3) `mcp 2.3.0` works without `mcp<2.0.0` version conflicts.

---

## 3. Follow-up #1 Database & Vector Storage Selection Evaluation

### 3.1 Persistence Workloads

`agent-hub` persists six distinct data classes:
1. **Configuration & Secrets:** `provider_profiles`, `langsmith_config` (hot-swappable R3 settings).
2. **Conversational Context:** `sessions`, `messages`, `context_attachments` (frequent transactional OLTP reads/writes).
3. **Orchestration & Capabilities:** `workflows`, `workflow_runs`, `workflow_step_logs`, `mcp_servers`, `intent_rules`.
4. **Wiki Knowledge & Hybrid Retrieval:** `wiki_documents`, `wiki_chunks`, `wiki_chunks_fts` (lexical BM25 + dense vector cosine + RRF).
5. **OCR Jobs & Binary Uploads:** `ocr_jobs` metadata + raw image/PDF artifacts stored on local disk (`backend/data/uploads/`).
6. **Observability & Token Telemetry:** `trace_runs`, `llm_usage_events` (append-heavy spans + aggregate queries for `/monitoring`).

### 3.2 Database & Vector Store Comparison Matrix

| Option | Operational Simplicity (Personal Local) | `:memory:` Test Isolation | Hybrid Search (CJK + Vector) | Dual-Store Consistency | Decision |
|---|---|---|---|---|---|
| **SQLite WAL + FTS5 + `sqlite-vec` (+ NumPy fallback)** | **Zero daemon**; single `.db` file (`data/agent_hub.db`) | **Native `:memory:`** with identical DDL & pragma path | FTS5 `unicode61` (CJK pre-tokenized) + `sqlite-vec` `vec0` cosine / NumPy float32 fallback + RRF | **Single ACID transaction** across documents, chunks, FTS5, and vectors | **SELECTED** |
| **SQLite + Qdrant / Chroma** | Local Qdrant locking quirks; Chroma pulls heavy Windows native deps (`hnswlib`, `onnxruntime` conflicts) | Requires separate mock or temp directory per vector store | Good vector search, separate lexical sync | **High risk of dual-store drift** on chunk delete / `/api/wiki/reindex` | Rejected for v1.0 |
| **PostgreSQL + `pgvector`** | Requires installing/running Postgres service + compiling/matching `pgvector` on Windows | Slow; requires live daemon or ephemeral container | `pgvector` HNSW + external/extension CJK tokenizer (`zhparser`) | Single ACID store | Rejected for v1.0 (future repository adapter option) |
| **DuckDB** | Embedded single file | Supported, OLAP-oriented | Weak concurrent OLTP & lacking mature FTS/vector ergonomics for chat/telemetry | Single store | Rejected (poor fit for frequent OLTP writes) |

### 3.3 Empirical CJK FTS5 Finding & Mitigation

During pre-implementation verification on Windows `sqlite3` (`3.45.1` / `3.48.0`), **SQLite FTS5 `tokenize='trigram'` returned empty results (`[]`) on 2-character Chinese queries such as `'检索'`** because trigram indexing requires a minimum of 3 characters to form an index token.

**Implemented Solution (`app/storage/vector_store.py`):**
- `wiki_chunks_fts` uses **`tokenize='unicode61'`** (`chunk_id UNINDEXED, document_id UNINDEXED, title, tokenized_content`).
- Python pre-tokenizer `tokenize_for_fts(text)` decomposes:
  - **CJK runs** (`\u4e00-\u9fff`, `\u3400-\u4dbf`) into **unigrams + adjacent bigrams** (so 1-char `"库"`, 2-char `"检索"`, and multi-word `"Agent 上下文管理"` all match accurately).
  - **ASCII/alphanumeric identifiers** (`[a-zA-Z0-9_]+`) into **lowercased tokens** (so `"AH-42"` becomes `"ah" AND "42"` without FTS5 hyphen-operator syntax errors).
- **Dual Vector Execution (`VectorStore`):**
  - Canonical `float32` embedding bytes (`embedding_blob`), `embedding_dim`, and `embedding_model` live in `wiki_chunks`.
  - When `sqlite-vec` (`0.1.9`, `vec0.dll`) loads via `await db.enable_load_extension(True); await db.load_extension(sqlite_vec.loadable_path())`, `VectorStore` maintains `wiki_chunks_vec USING vec0(chunk_id TEXT PRIMARY KEY, embedding float[dim] distance_metric=cosine)` (automatically recreating `vec0` if `dim` changes on provider hot-switch/reindex) and runs KNN queries via `embedding MATCH ? AND k = ?`.
  - If `sqlite-vec` cannot load or `force_numpy=True`, `VectorStore` seamlessly falls back to pure-NumPy vectorized `float32` cosine similarity filtered by `WHERE embedding_dim = ?`.
  - Hybrid Wiki search fuses FTS5 BM25 rank and Vector cosine rank via **Reciprocal Rank Fusion (`1 / (60 + rank)`)**.

### 3.4 Logical Schema Overview (16 Domain Tables + Migration Ledger)

`app/storage/migrations.py` (`001_initial`) establishes `schema_migrations` plus all **16 domain tables** upfront so M1–M4 share one coherent schema without future rewrites:

1. `provider_profiles` — R3 LLM / Embedding / OCR profiles with partial unique index enforcing 1 active profile per category.
2. `langsmith_config` — Singleton (`id = 1`) LangSmith toggle, masked key storage, endpoint, project, and sync status.
3. `sessions` — Chat & context sessions (`system_prompt`, `summary`, `max_tokens`, `default_mode`).
4. `messages` — Turn history + trace/intent/wiki/tool/usage JSON metadata.
5. `context_attachments` — Pinned Wiki, OCR, file, or custom context snippets.
6. `workflows` — Declarative JSON workflow definitions & templates.
7. `workflow_runs` — Execution instances, status, inputs/outputs, cancellation flag.
8. `workflow_step_logs` — Per-node execution logs, attempts, inputs/outputs, latency.
9. `wiki_documents` — Knowledge base documents, source metadata, SHA-256 content hash.
10. `wiki_chunks` — Chunked text, `tokenized_content`, canonical `embedding_blob`, `embedding_dim`, `embedding_model`.
11. `wiki_chunks_fts` — FTS5 virtual table (`tokenize='unicode61'`).
12. `ocr_jobs` — Uploaded artifact metadata (`file_sha256`, `file_path`), engine, confidence, extracted text & blocks.
13. `mcp_servers` — Registered external/demo MCP servers (`stdio`, `sse`, `streamable_http`).
14. `intent_rules` — Priority-ordered keyword/regex routing rules (plus reserved `id='__router_config__'` row for global strategy/threshold).
15. `trace_runs` — Hierarchical observability spans (`trace_id`, `parent_run_id`, `run_type`, redacted I/O, tokens, latency, `langsmith_sync_status`).
16. `llm_usage_events` — Normalized token & latency telemetry rows powering `/api/monitoring/summary`.

All SQLite connections configure `PRAGMA journal_mode=WAL`, `PRAGMA busy_timeout=5000`, `PRAGMA foreign_keys=ON`, and `PRAGMA synchronous=NORMAL`, guarded by a persistent `aiosqlite.Connection` + `asyncio.Lock` for deterministic `:memory:` and Windows file-locking behavior.

---

## 4. Acyclic 10-Module Backend Architecture & Error Contracts

```text
api/v1 (FastAPI REST + SSE + mounted /mcp; dual /api/v1 & /api prefixes)
  └──► workflow (declarative JSON DAG runner + checkpoints + SSE)
         ├──► intent (rule fast-path + LLM structured JSON + fallback)
         ├──► context (sessions, turns, token budget, pins, compaction)
         ├──► wiki (chunker, CJK/EN FTS5 + vector RRF hybrid search, reindex)
         ├──► ocr (RapidOCR/PyPDF/Tesseract/Vision-LLM/HTTP/Mock -> Wiki/Context)
         └──► tools (native @tool registry + MCPClientManager + demo_mcp_server)
                └──► providers (R3 hot-swappable LLM, Embedding, OCR profiles)
                       └──► observability (SQLite trace_runs & llm_usage_events + optional LangSmith RunTree)
                              └──► storage (aiosqlite WAL, migrations, repositories, VectorStore)
                                     └──► core (pydantic-settings, AppError envelope, secret-redacting logging)
```

### Layering & Cross-Cutting Contracts

1. **Zero Domain Imports in `core/`:** `app/core/{config,errors,logging}.py` depend only on standard library, `pydantic`/`pydantic-settings`, and `fastapi`/`starlette` exception primitives.
2. **Uniform Error Envelope (`app/core/errors.py`):** Every `AppError` (`BadRequestError` 400, `ValidationError` 422, `NotFoundError` 404, `ConflictError` 409, `PayloadTooLargeError` 413, `ProviderError` 502, `ExternalServiceError` 502, `StorageError` 500), FastAPI `RequestValidationError`, `StarletteHTTPException`, and unhandled `Exception` returns:
   ```json
   { "error": { "code": "string", "message": "string", "details": {} } }
   ```
   Validation details and exception logs are scrubbed through `redact_obj` / `redact_text` so submitted API keys never echo back or enter logs.
3. **Secret Masking & Log Redaction (`app/core/logging.py`):**
   - `mask_secret(value)` masks keys on `GET` (`"sk-cloud-demo"` -> `"sk-c***demo"`, short strings -> `"***"`).
   - `SecretRedactingFilter` scrubs `sk-...`, `ls__...`, `lsv2_...`, `Bearer ...`, and `api_key`/`authorization`/`secret`/`token` keys from Python and Uvicorn log records.
   - `ProviderRegistry` and `MonitoringService` preserve existing stored secrets when `PUT` requests omit `api_key`, pass `""`, or pass back the masked string.

---

## 5. Configurable Providers (R3) & LangSmith Observability (Follow-up #4)

### 5.1 Provider Abstraction (`app/providers/`)

- **`ProviderRegistry`:** Seeds offline defaults on empty DB (`llm-mock`, `emb-local`, `ocr-mock`, `langsmith_config` id=1). Transactional `PUT /api/config/providers` updates/inserts profiles and swaps active pointers at runtime with zero restarts.
- **`LLMClient`:** Supports `openai_compat` (`/chat/completions` + `stream=True`), `ollama` (`/chat/completions` when `/v1`-suffixed or native `/api/chat`), and offline `mock`. Normalizes `prompt_tokens`, `completion_tokens`, `total_tokens`, and `latency_ms`.
- **`EmbeddingClient`:** Supports `openai_compat` (`/embeddings`), `ollama` (`/embeddings` or `/api/embed`), and `local_deterministic` (L2-normalized CJK+ASCII n-gram hash float32 vectors).
- **`OCRClient`:** Defines `BaseOCRProvider` plus M1 `MockOCRProvider`, `HttpCustomOCRProvider`, and `VisionLLMOCRProvider` (ready for M2 `RapidOCR`, `PyPDF`, and `Tesseract` extensions).
- **Loopback Proxy Hygiene:** All `httpx.AsyncClient` and LangSmith `requests.Session` instances targeting `127.0.0.1` or `localhost` explicitly set `trust_env=False` so local system proxy variables (e.g., `127.0.0.1:7890`) never hijack loopback traffic.

### 5.2 Observability & LangSmith (`app/observability/`)

- **`ObservabilityService`:** Provides `start_span(...)` returning an async `SpanHandle` (`set_outputs`, `set_usage`, `set_error`, `child(...)`).
  - **Local Recording (Always-On):** Persists redacted `trace_runs` and `llm_usage_events` directly to SQLite.
  - **Standalone `langsmith 0.16.2` Forwarding (Optional):** When `langsmith_config.enabled=1` and `api_key` is non-empty, creates hierarchical `RunTree` spans using `langsmith.Client(auto_batch_tracing=True, retry_config=Retry(total=0, connect=0, read=0, status=0), timeout_ms=(1500, 3000), tracing_error_callback=...)`.
  - **SDK Contract Verified:** Token counts are attached via `run.set(metadata=..., usage_metadata={"input_tokens": ..., "output_tokens": ..., "total_tokens": ...})` prior to `run.end(outputs=...)` and `run.patch()`.
  - **Graceful Degradation:** Any network, auth, or SDK error marks `trace_runs.langsmith_sync_status = "degraded"` and `langsmith_config.last_status = "degraded"` with a redacted error message while returning `200 OK` to callers.

---

## 6. Windows Runtime & MCP v2 (`mcp>=2.1,<3`) Compatibility Decisions

1. **Isolated Python 3.12 `.venv` via `uv`:** Created from clean CPython `3.12.3` (`C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe`), avoiding global Anaconda environments with conflicting `pydantic` versions.
2. **`WindowsProactorEventLoopPolicy`:** Enforced at the top of `app/main.py` and `tests/conftest.py` (`if sys.platform == "win32": asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())`) so async `stdio` subprocess transports never raise `NotImplementedError` on Windows.
3. **MCP v2 (`2.3.0`) API Alignment:**
   - Uses `mcp.server.mcpserver.MCPServer` (v1 `FastMCP` is absent in `2.3.0`) and `Tool.input_schema`.
   - Mounted `/mcp` endpoint (M3) uses `mcp_srv.streamable_http_app(streamable_http_path="/")` paired with `async with mcp_srv.session_manager.run():` in FastAPI lifespan.
   - `stdio_client` enforces `encoding="utf-8"` and bounded `errlog` to prevent Windows `cp1252` decode failures on CJK payloads.
4. **Cross-Platform Line Endings & Vite Aliases:** Root `.gitattributes` enforces `eol=lf` across Python/TS/Vue/SQL/Markdown and `eol=crlf` for `.ps1/.bat/.cmd`. Frontend `vite.config.ts` uses `fileURLToPath(new URL('./src', import.meta.url))` for Windows path safety.

---

## 7. Frontend Integration Contract (R4 Summary)

The backend exposes dual-mounted REST & SSE endpoints under both `/api/v1/*` and `/api/*` (matching Vite's `/api -> http://127.0.0.1:8000` dev proxy) for all 8 Vue 3.5 views defined in `UI_DESIGN_SPEC.md`:

| Route | View | Primary Backend Endpoints |
|---|---|---|
| `/chat` | `ChatStudioView` | `/api/sessions*`, `/api/chat/send`, `/api/chat/stream`, `/api/ocr/extract` |
| `/workflows` | `WorkflowStudioView` | `/api/workflows*`, `/api/workflow-runs*`, `/api/intent/*` |
| `/context` | `ContextManagerView` | `/api/sessions/{id}/context`, `/attachments`, `/compact` |
| `/wiki` | `WikiKnowledgeView` | `/api/wiki/documents*`, `/ingest/*`, `/search`, `/reindex` |
| `/ocr` | `OcrWorkbenchView` | `/api/ocr/extract`, `/jobs*`, `/to-wiki`, `/to-context` |
| `/tools-mcp` | `ToolsMcpHubView` | `/api/tools*`, `/api/mcp/servers*`, `/mcp` |
| `/monitoring` | `MonitoringView` | `/api/monitoring/summary`, `/traces*`, `/langsmith/status` |
| `/settings` | `SettingsView` | `/api/config/providers*`, `/api/config/langsmith*`, `/api/intent/*` |

*(Milestone M1 delivers `/api/health`, `/api/system/capabilities`, `/api/config/providers*`, `/api/config/langsmith*`, and `/api/monitoring/*`; M2 and M3 deliver the remaining domain endpoints against the already-migrated 16-table schema.)*
