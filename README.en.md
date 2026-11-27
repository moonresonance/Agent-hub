# Agent Hub

<p align="center">
  <strong>Engineering-Grade Personal Full-Stack Agent Orchestration Workbench (Glass-Box)</strong>
</p>

<p align="center">
  <a href="./README.md">简体中文</a> · <strong>English</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-0.165+-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white" alt="Vue 3.5" />
  <img src="https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/SQLite-FTS5%20%2B%20Vector-003B57?logo=sqlite&logoColor=white" alt="SQLite FTS5 + Vector" />
  <img src="https://img.shields.io/badge/MCP-Streamable%20HTTP%20%2F%20stdio-111827" alt="MCP" />
</p>

**Agent Hub** is a ready-to-run, zero-heavy-middleware personal Agent framework built with a modular **Python (FastAPI)** backend and a **Vue 3 + TypeScript** frontend. It brings together **Visual Drag-and-Drop Workflow Orchestration**, **Context & Token Budget Management**, **Hybrid & Advanced Wiki RAG**, **Multi-Engine OCR**, **Native `@tool` & MCP Integration**, **Intent Routing**, **Multi-Profile Hot-Swappable Models**, and **Glass-Box Observability (Local SQLite + Optional LangSmith)**.

> See [`docs/ARCHITECTURE_AND_EVALUATION.md`](docs/ARCHITECTURE_AND_EVALUATION.md) for the framework & database feasibility evaluations, and [`docs/UI_DESIGN_SPEC.md`](docs/UI_DESIGN_SPEC.md) for the frontend design specification.

---

## Key Features

### 1. Visual Drag-and-Drop Workflow Orchestration (Dify / Coze Style)
- **Full-Bleed Canvas + Slide-Over Inspector Drawer**: Interactive DAG editor powered by `@vue-flow/core` featuring free node dragging, auto-layout, fit-to-view, minimap zoom/pan, loose/bidirectional edge connections, cycle detection, and an on-demand floating Node Inspector drawer.
- **8 Node Types**: `intent` (Intent Classification), `llm` (LLM Inference), `wiki` (Knowledge Retrieval), `ocr` (Document/Image Extraction), `tool` (Native Tool), `mcp` (External MCP Tool), `condition` (`TRUE` / `FALSE` Branching), and `output` (Final Output).
- **Output Parameters & Variable Chaining**: Every node supports a custom `output_key` so downstream nodes can reference structured upstream results via `{{vars.<output_key>}}`, `{{vars.<output_key>.<field>}}`, `{{steps.<node_id>.output}}`, and array index paths (e.g., `{{vars.wiki_hits.hits.0.content}}`), with bidirectional Visual ↔ JSON sync and real-time SSE step execution streaming.

### 2. Chat Studio & Context Management
- **Multi-Mode Chat**: Supports standard chat, Wiki RAG-augmented chat, and direct workflow execution (`workflow:<id>`) with token streaming, smart auto-scroll, and a floating jump-to-bottom button.
- **Fine-Grained Context Control**: Multi-session persistence, editable System Prompts, live Token Budget gauge, pinned messages, OCR/Wiki context attachments, and one-click context compaction.

### 3. Wiki Hybrid Search & Advanced RAG
- **Zero-External-Infra SQLite Stack**: Single-file SQLite WAL + FTS5 (`unicode61` with CJK/EN hybrid tokenization) + `sqlite-vec` (automatic NumPy fallback) for BM25 + Vector hybrid search with Reciprocal Rank Fusion (RRF).
- **Advanced RAG Pipeline**: Switchable retrieval modes (`hybrid` / `fts` / `vector`), tunable FTS/Vector weights, Tag & `source_type` metadata filtering, LLM Query Rewrite, and two-stage Reranking (local lexical or remote rerank provider).

### 4. Multi-Engine OCR Workbench
- Unified abstraction supporting **RapidOCR (CPU out-of-the-box)**, **PyPDF / pypdfium2**, **Tesseract**, **Vision LLM**, **Custom HTTP endpoint**, and offline Mock.
- Confidence-annotated block inspection with one-click bridging into the Wiki Knowledge Base or active Chat Session context.

### 5. Native `@tool` Registry & Full MCP Support
- **Native `@tool` System**: Pydantic-backed parameter schemas with auto-generated UI forms and JSON validation.
- **MCP Client + Built-in Demo MCP Server**: Supports both `stdio` subprocess and `Streamable HTTP` transports, dynamic Tools/Resources discovery & invocation, and ships with a mounted Demo MCP server at `/mcp`.

### 6. Hot-Swappable Model Profiles, Intent Routing & Observability
- **Multi-Profile Model Management**: Hot-swap LLM, Embedding, OCR, and Reranker profiles across OpenAI-Compatible APIs, Ollama, and offline Mock — override models globally, per chat turn, or per workflow node.
- **Hybrid Intent Router**: Deterministic rules + structured LLM classification + reliable fallback.
- **Glass-Box Observability**: Always-on local SQLite traces, waterfall spans, latency & token usage dashboards, plus optional one-click **LangSmith** RunTree sync.
- **Minimalist Modern UX**: Obsidian/Zinc Dark & Editorial Daylight Light themes with instant **English / 中文 (`en-US` / `zh-CN`)** language switching.

---

## System Architecture

```mermaid
flowchart TB
  FE["Frontend (Vue 3.5 + TypeScript + Pinia + Vue Flow)<br/>8 Workbench Views · Bilingual i18n · Dark/Light Themes"]
  API["FastAPI Backend (REST + SSE + /mcp Streamable HTTP)"]

  FE -->|"/api/* & /mcp"| API

  subgraph Core["Agent Core Modules (backend/app)"]
    WF["workflow/<br/>DAG Engine · Variable Chaining {{vars.*}} · Checkpoints · Cancel · SSE"]
    INT["intent/<br/>Hybrid Rule + LLM Intent Router"]
    CTX["context/<br/>Sessions · Token Budget · Pins · Compaction"]
    WIKI["wiki/<br/>CJK/EN FTS5 + Vector RRF · Rewrite · Rerank"]
    OCR["ocr/<br/>RapidOCR · PyPDF · Tesseract · Vision LLM · HTTP"]
    TOOLS["tools/<br/>@tool Registry · MCPClientManager · Demo MCP"]
  end

  API --> WF & INT & CTX & WIKI & OCR & TOOLS

  subgraph Infra["Platform & Storage"]
    PROV["providers/<br/>Hot-Swappable Multi-Profile Registry (LLM / Embedding / OCR / Rerank)"]
    OBS["observability/<br/>SQLite Trace Waterfall + Usage Metrics + Optional LangSmith"]
    DB["storage/<br/>aiosqlite WAL + FTS5 + sqlite-vec / NumPy"]
  end

  Core --> PROV & OBS --> DB
```

---

## Workbench Views

| Route | Shortcut | Module | Capabilities |
| --- | --- | --- | --- |
| `/chat` | `Alt+1` | Chat Studio | Streaming chat, workflow execution mode, per-turn model override, RAG toggle |
| `/workflows` | `Alt+2` | Workflow Studio | Full-bleed Vue Flow canvas, drag-and-drop nodes/edges, slide-over inspector drawer, `output_key` chaining, SSE runs |
| `/context` | `Alt+3` | Context Manager | Session switcher, System Prompt editor, token budget bar, pinned artifacts, compaction |
| `/wiki` | `Alt+4` | Wiki Knowledge Base | Document CRUD, hybrid search debugger (weights, tags, rewrite, rerank), one-click reindex |
| `/ocr` | `Alt+5` | OCR Workbench | Image/PDF upload & extraction, confidence blocks, bridge to Wiki or Session Context |
| `/tools-mcp` | `Alt+6` | MCP & Tool Hub | Native `@tool` runner, MCP Server management (`stdio` / HTTP), Tools & Resources explorer |
| `/monitoring` | `Alt+7` | Monitoring | Token/latency KPIs, per-model breakdown, trace waterfall inspector, LangSmith sync link |
| `/settings` | `Alt+8` | Settings | LLM / Embedding / OCR / Rerank profile CRUD, Intent Router rules, LangSmith configuration |

---

## Project Structure

```text
agent-hub/
├── backend/                     # FastAPI backend service
│   ├── app/
│   │   ├── api/v1/              # REST & SSE routers (chat, workflows, wiki, ocr, context, tools, mcp, intent, monitoring, config, health)
│   │   ├── context/             # Session management, token budget windowing & compaction
│   │   ├── core/                # pydantic-settings config, AppError envelope, redacting logs
│   │   ├── intent/              # Hybrid rule + LLM intent router
│   │   ├── observability/       # SQLite trace recording & optional LangSmith RunTree
│   │   ├── ocr/                 # Multi-engine OCR adapters & job service
│   │   ├── providers/           # LLM / Embedding / OCR / Reranker clients & hot-swap registry
│   │   ├── storage/             # aiosqlite WAL connection, migrations, repositories & vector store
│   │   ├── tools/               # @tool registry, MCP client manager & built-in Demo MCP server
│   │   ├── wiki/                # Chunking, CJK/EN tokenization, FTS5 + Vector hybrid RAG & reranking
│   │   ├── workflow/            # Declarative DAG engine, {{vars.*}} resolution & starter templates
│   │   └── main.py              # FastAPI entrypoint (supports uvicorn & direct python execution)
│   ├── .env.example             # Environment variable template
│   ├── pyproject.toml           # Python dependencies & project metadata
│   └── uv.lock
├── frontend/                    # Vue 3 + TypeScript + Vite workbench
│   ├── src/
│   │   ├── api/                 # Typed REST & SSE API client
│   │   ├── components/          # UI primitives, app shell, domain widgets & Vue Flow canvas
│   │   ├── i18n/                # Full en-US & zh-CN localization
│   │   ├── router/              # 8 workbench routes & keyboard shortcut metadata
│   │   ├── stores/              # Pinia stores (chat, system, notifications)
│   │   ├── styles/              # Design tokens, dark/light themes & layout primitives
│   │   └── views/               # 8 workbench page views
│   ├── package.json
│   └── vite.config.ts
├── docs/                        # Architecture evaluation & UI design specification
│   ├── ARCHITECTURE_AND_EVALUATION.md
│   └── UI_DESIGN_SPEC.md
├── scripts/
│   └── start-dev.ps1            # One-command Windows dev launcher
├── README.md                    # Chinese README
└── README.en.md                 # English README
```

---

## Prerequisites

- **Python**: `3.12+` (`>=3.12, <3.14`)
- **uv**: Python virtualenv & package manager ([Install Guide](https://docs.astral.sh/uv/))
- **Node.js**: `22+`
- **pnpm**: `9+` or `10+`
- *(Optional)* **Tesseract OCR** CLI on `PATH` only if you plan to use the `tesseract` OCR backend (`rapidocr` CPU and `pypdf` work offline out of the box).

---

## Quick Start

### Option 1: One-Command Windows Launcher (Recommended)

From the repository root on Windows:

```powershell
# First-time setup (creates .venv and installs backend & frontend dependencies automatically)
.\scripts\start-dev.ps1 -Setup

# Subsequent runs
.\scripts\start-dev.ps1
```

Options:
- `-BackendPort 8000` (default `8000`)
- `-FrontendPort 5173` (default `5173`)
- `-Setup` (installs dependencies automatically if `.venv` or `node_modules` is missing)

### Option 2: Manual Setup

#### 1. Backend

```powershell
# Windows PowerShell
cd backend
uv venv --python 3.12
uv sync
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# Start backend (supports direct python execution in IDE/CLI or uvicorn)
.\.venv\Scripts\python.exe app\main.py
# Or: .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
# macOS / Linux
cd backend
uv venv --python 3.12
uv sync
cp -n .env.example .env || true

.venv/bin/python app/main.py
# Or: .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 2. Frontend

```bash
cd frontend
pnpm install
pnpm dev --host 127.0.0.1 --port 5173
```

### Local Endpoints

Once running:
- **Frontend Workbench**: `http://127.0.0.1:5173`
- **Backend OpenAPI Docs**: `http://127.0.0.1:8000/docs`
- **Health Check**: `http://127.0.0.1:8000/api/health`
- **Built-in Demo MCP (Streamable HTTP)**: `http://127.0.0.1:8000/mcp`

> Out of the box, Agent Hub seeds offline Mock LLM, Local Deterministic Embedding, Local Lexical Reranker, and sample workflows so you can explore every screen without external API keys. Add and hot-swap real OpenAI-Compatible or Ollama profiles anytime in `/settings`.

---

## Configuration (`backend/.env`)

All backend settings use the `AGENT_HUB_` prefix (see [`backend/.env.example`](backend/.env.example)):

| Variable | Default | Description |
| --- | --- | --- |
| `AGENT_HUB_DATA_DIR` | `data` | Directory for SQLite database and uploaded artifacts |
| `AGENT_HUB_DB_PATH` | *(empty)* | Explicit DB path override (or `:memory:` for ephemeral runs) |
| `AGENT_HUB_MAX_UPLOAD_BYTES` | `20971520` | Max upload payload size (20 MiB) |
| `AGENT_HUB_HOST` / `AGENT_HUB_PORT` | `127.0.0.1` / `8000` | Backend bind host and port |
| `AGENT_HUB_LOG_LEVEL` | `INFO` | Log verbosity (with automatic secret redaction) |
| `AGENT_HUB_VECTOR_BACKEND` | `auto` | Vector backend: `auto`, `sqlite_vec`, or `numpy` |
| `AGENT_HUB_DEFAULT_LLM_PROVIDER` | `mock` | Seeded LLM profile: `mock`, `openai_compat`, or `ollama` |
| `AGENT_HUB_DEFAULT_LLM_MODEL` | `mock-chat-v1` | Seeded LLM model name |
| `AGENT_HUB_DEFAULT_EMBEDDING_PROVIDER` | `local_deterministic` | Seeded Embedding profile: `local_deterministic`, `openai_compat`, or `ollama` |
| `AGENT_HUB_DEFAULT_OCR_PROVIDER` | `mock` | Seeded OCR engine: `mock`, `rapidocr`, `pypdf`, `tesseract`, `vision_llm`, `http_custom` |
| `AGENT_HUB_LANGSMITH_ENABLED` | `false` | Optional LangSmith RunTree sync (local SQLite tracing always stays on) |
| `AGENT_HUB_LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API endpoint |
| `AGENT_HUB_LANGSMITH_PROJECT` | `agent-hub` | LangSmith project name |

> Never commit `backend/.env` or local SQLite databases (`backend/data/*.db`) containing real API keys; both are excluded by default in `.gitignore`.

---

## Built-in Demo MCP Server

Agent Hub includes an internal demo MCP server ([`backend/app/tools/demo_mcp_server.py`](backend/app/tools/demo_mcp_server.py)) exposing:
- **Tools**: `echo_note(note)`, `project_status(component)`, `math_eval(expression)`
- **Resources**: `demo://project/info`, `demo://guide/quickstart`

Available in two modes:
1. **Mounted Streamable HTTP**: served automatically at `http://127.0.0.1:8000/mcp` when the backend starts.
2. **Subprocess `stdio`**: pre-seeded as `mcp-demo-stdio`, or runnable standalone:
   ```bash
   cd backend
   python -m app.tools.demo_mcp_server
   ```

---

## Frontend Production Build

```bash
cd frontend
pnpm typecheck
pnpm build
```

Production assets are generated under `frontend/dist/`.
