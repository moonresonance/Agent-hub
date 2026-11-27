<div align="center">

<h1>Agent Hub</h1>

<p>
  <strong>Engineering-Grade Personal Full-Stack Agent Orchestration Workbench</strong>
</p>

<p>
  <em>Zero-Heavy-Middleware Glass-Box Agent Platform — Workflow · Hybrid RAG · OCR · MCP · Observability</em>
</p>

<p>
  <a href="./README.md">简体中文</a> · <strong>English</strong>
</p>

<p>
  <a href="https://github.com/moonresonance/Agent-hub/stargazers"><img src="https://img.shields.io/github/stars/moonresonance/Agent-hub?style=flat-square&logo=github&color=5e6ad2" alt="GitHub Stars" /></a>
  <a href="https://github.com/moonresonance/Agent-hub/network/members"><img src="https://img.shields.io/github/forks/moonresonance/Agent-hub?style=flat-square&logo=github&color=0ea5e9" alt="GitHub Forks" /></a>
  <a href="https://github.com/moonresonance/Agent-hub/issues"><img src="https://img.shields.io/github/issues/moonresonance/Agent-hub?style=flat-square&logo=github&color=f59e0b" alt="GitHub Issues" /></a>
  <a href="https://github.com/moonresonance/Agent-hub/commits/main"><img src="https://img.shields.io/github/last-commit/moonresonance/Agent-hub?style=flat-square&color=10b981" alt="Last Commit" /></a>
  <img src="https://img.shields.io/badge/License-MIT-6366f1?style=flat-square" alt="License" />
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-0.165+-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vue-3.5-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white" alt="Vue 3.5" />
  <img src="https://img.shields.io/badge/TypeScript-5.9-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/Vue%20Flow-Canvas-8B5CF6?style=flat-square" alt="Vue Flow" />
  <img src="https://img.shields.io/badge/SQLite-FTS5%20%2B%20Vector-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite FTS5 + Vector" />
  <img src="https://img.shields.io/badge/MCP-Streamable%20HTTP%20%2F%20stdio-111827?style=flat-square" alt="MCP" />
</p>

<p>
  <a href="#-key-features">Features</a> •
  <a href="#-why-agent-hub">Why Agent Hub</a> •
  <a href="#-workbench-views">Workbench</a> •
  <a href="#-system-architecture">Architecture</a> •
  <a href="#-quick-start">Quick Start</a> •
  <a href="#-roadmap">Roadmap</a> •
  <a href="#-related-projects--acknowledgements">Acknowledgements</a> •
  <a href="#-contributing">Contributing</a>
</p>

</div>

---

## ✨ Overview

**Agent Hub** is an engineering-grade, **glass-box** personal Agent framework powered by a modular **Python (FastAPI)** backend and a **Vue 3 + TypeScript** frontend.

Unlike heavy multi-container platforms that require PostgreSQL, Redis, Qdrant, and message brokers just to boot, Agent Hub embraces a **single-file SQLite, zero-heavy-middleware** architecture with **full end-to-end observability**. In minutes, you get a complete visual drag-and-drop workflow studio, hybrid & advanced RAG knowledge base, multi-engine OCR workbench, native `@tool` & MCP ecosystem, hot-swappable multi-profile model management, and trace waterfall monitoring.

> See [`docs/ARCHITECTURE_AND_EVALUATION.md`](docs/ARCHITECTURE_AND_EVALUATION.md) for the framework & storage evaluations, and [`docs/UI_DESIGN_SPEC.md`](docs/UI_DESIGN_SPEC.md) for the UI design specification.

---

## 💡 Why Agent Hub

| Dimension | Heavyweight Agent Platforms | Agent Hub |
| --- | --- | --- |
| **Deployment Footprint** | Docker + Postgres + Redis + external Vector DB | **Zero external middleware**: single-file SQLite WAL + FTS5 + `sqlite-vec`/NumPy |
| **Out-of-the-Box UX** | Requires external LLM & Embedding API keys first | **Works offline immediately**: seeded Mock LLM, local vector search, RapidOCR CPU & Demo MCP |
| **Observability** | Black-box runs; hard to debug prompts & retrieval | **Glass-box by default**: always-on SQLite trace waterfall & token metrics + optional LangSmith |
| **Workflow Editor** | Form-heavy or code-only; opaque data flow | **Dify / Coze-style Studio**: full-bleed Vue Flow canvas, slide-over drawer & `output_key` / `{{vars.*}}` chaining |
| **Model Flexibility** | Often tied to a single global provider | **Granular hot-swap**: multi-profile LLM / Embedding / OCR / Rerank overrideable per chat turn or workflow node |

---

## 🚀 Key Features

### 1. Visual Drag-and-Drop Workflow Orchestration (Dify / Coze Style)
- **Full-Bleed Canvas + Slide-Over Inspector Drawer**: Interactive DAG studio powered by `@vue-flow/core` with free dragging, auto-layout, fit-to-view, minimap zoom/pan, loose/bidirectional edge connections, cycle detection, and an on-demand floating Node Inspector drawer.
- **8 Core Node Types**: `intent` (Intent Classification), `llm` (LLM Inference), `wiki` (Knowledge Retrieval), `ocr` (Document/Image Extraction), `tool` (Native Tool), `mcp` (External MCP Tool), `condition` (`TRUE`/`FALSE` Branching), and `output` (Final Output).
- **Output Parameters & Variable Chaining**: Configure a custom `output_key` on any node and reference structured upstream results via `{{vars.<output_key>}}`, `{{vars.<output_key>.<field>}}`, `{{steps.<node_id>.output}}`, and array index paths, with bidirectional Visual ↔ JSON sync and live SSE step streaming.

<details>
<summary>📌 Example: Workflow Output Variable Chaining (<code>output_key</code> + <code>{{vars.*}}</code>)</summary>

```json
{
  "entry_node_id": "n_wiki",
  "nodes": [
    {
      "id": "n_wiki",
      "name": "Wiki Hybrid Search",
      "type": "wiki",
      "output_key": "wiki_hits",
      "config": { "query": "{{input}}", "mode": "hybrid", "top_k": 5, "use_rerank": true },
      "next": ["n_llm"]
    },
    {
      "id": "n_llm",
      "name": "Synthesize Answer",
      "type": "llm",
      "output_key": "summary",
      "config": {
        "prompt": "Question: {{input}}\nTop Reference: {{vars.wiki_hits.hits.0.content}}\nProvide a concise grounded answer."
      },
      "next": ["n_output"]
    },
    {
      "id": "n_output",
      "name": "Final Output",
      "type": "output",
      "config": { "template": "{{vars.summary.content}}" }
    }
  ]
}
```

</details>

### 2. Chat Studio & Context Management
- **Multi-Mode Streaming Chat**: Supports standard chat, Wiki RAG-augmented chat, and direct workflow runs (`workflow:<id>`) with smart streaming auto-scroll and a floating jump-to-bottom control.
- **Controlled Context Window**: Multi-session persistence, live System Prompt editor, Token Budget gauge, pinned messages, OCR/Wiki attachments, and one-click context compaction.

### 3. Wiki Hybrid Search & Advanced RAG Pipeline
- **Bilingual BM25 + Vector Fusion**: SQLite FTS5 (`unicode61` with CJK/EN hybrid tokenization) combined with `sqlite-vec` (automatic NumPy fallback) using Reciprocal Rank Fusion (RRF).
- **Tunable Advanced RAG**: Switchable `hybrid` / `fts` / `vector` modes, adjustable FTS/Vector weights, Tag & `source_type` metadata filtering, LLM Query Rewrite, and two-stage Reranking.

### 4. Multi-Engine OCR Workbench
- Unified abstraction across **RapidOCR (CPU out-of-the-box)**, **PyPDF / pypdfium2**, **Tesseract**, **Vision LLM**, **Custom HTTP OCR**, and offline Mock.
- Confidence-annotated block inspection with one-click bridging into the Wiki Knowledge Base or active Chat Session context.

### 5. Native `@tool` Registry & Full MCP Ecosystem
- **Native `@tool` System**: Pydantic-backed schemas with auto-generated UI forms and JSON validation.
- **MCP Client + Built-in Demo Server**: Supports both `stdio` subprocesses and `Streamable HTTP` endpoints, dynamic Tools/Resources discovery & execution, and mounts a built-in Demo MCP server at `/mcp`.

### 6. Multi-Profile Hot-Swap, Observability & Minimalist UX
- **Runtime Hot-Swap**: Manage multiple OpenAI-Compatible, Ollama, and offline Mock profiles for LLM, Embedding, OCR, and Reranker with instant activation.
- **Glass-Box Tracing**: Always-on local SQLite trace waterfalls, latency & token usage dashboards, plus optional **LangSmith** RunTree sync.
- **Minimalist Dual-Theme & Bilingual UI**: Obsidian/Zinc Dark & Editorial Daylight Light themes with instant **English / 简体中文** switching.

---

## 🧭 Workbench Views

| Route | Shortcut | Module | Capabilities |
| --- | --- | --- | --- |
| `/chat` | `Alt+1` | Chat Studio | Streaming chat, workflow execution mode, per-turn model override, RAG toggle |
| `/workflows` | `Alt+2` | Workflow Studio | Full-bleed Vue Flow canvas, drag-and-drop nodes/edges, slide-over drawer, `output_key` chaining, SSE runs |
| `/context` | `Alt+3` | Context Manager | Session switcher, System Prompt editor, token budget bar, pinned artifacts, compaction |
| `/wiki` | `Alt+4` | Wiki Knowledge Base | Document CRUD, hybrid search debugger (weights, tags, rewrite, rerank), one-click reindex |
| `/ocr` | `Alt+5` | OCR Workbench | Image/PDF upload & extraction, confidence blocks, bridge to Wiki or Session Context |
| `/tools-mcp` | `Alt+6` | MCP & Tool Hub | Native `@tool` runner, MCP Server management (`stdio` / HTTP), Tools & Resources explorer |
| `/monitoring` | `Alt+7` | Monitoring | Token/latency KPIs, per-model breakdown, trace waterfall inspector, LangSmith sync link |
| `/settings` | `Alt+8` | Settings | LLM / Embedding / OCR / Rerank profile CRUD, Intent Router rules, LangSmith configuration |

---

## 📐 System Architecture

```mermaid
flowchart TB
  FE["Frontend (Vue 3.5 + TypeScript + Pinia + Vue Flow)<br/>8 Workbench Views · Slide-Over Canvas · Bilingual i18n · Dark/Light Themes"]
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

<details>
<summary>📂 Expand Project Directory Structure</summary>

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

</details>

---

## ⚡ Quick Start

### Prerequisites

- **Python**: `3.12+` (`>=3.12, <3.14`)
- **uv**: Python virtualenv & package manager ([Install Guide](https://docs.astral.sh/uv/))
- **Node.js**: `22+`
- **pnpm**: `9+` or `10+`
- *(Optional)* **Tesseract OCR** CLI on `PATH` only if you plan to use the `tesseract` OCR backend (`rapidocr` CPU and `pypdf` work offline out of the box).

### 1. Clone the Repository

```bash
git clone https://github.com/moonresonance/Agent-hub.git
cd Agent-hub
```

### 2. Launch Locally

#### Option A: One-Command Windows Launcher (Recommended)

```powershell
# First-time setup (creates .venv and installs backend & frontend dependencies)
.\scripts\start-dev.ps1 -Setup

# Subsequent runs
.\scripts\start-dev.ps1
```

> Options: `-BackendPort 8000`, `-FrontendPort 5173`, `-Setup`.

#### Option B: Manual Setup (Windows / macOS / Linux)

**Backend:**

```powershell
# Windows PowerShell
cd backend
uv venv --python 3.12
uv sync
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# Run directly (also supports running backend/app/main.py directly from PyCharm/VSCode)
.\.venv\Scripts\python.exe app\main.py
```

```bash
# macOS / Linux
cd backend
uv venv --python 3.12
uv sync
cp -n .env.example .env || true

.venv/bin/python app/main.py
```

**Frontend:**

```bash
cd frontend
pnpm install
pnpm dev --host 127.0.0.1 --port 5173
```

### 3. Local Endpoints

- **Frontend Workbench**: `http://127.0.0.1:5173`
- **Backend OpenAPI Docs**: `http://127.0.0.1:8000/docs`
- **Health Check**: `http://127.0.0.1:8000/api/health`
- **Built-in Demo MCP (Streamable HTTP)**: `http://127.0.0.1:8000/mcp`

> Out of the box, Agent Hub seeds offline Mock LLM, Local Deterministic Embedding, Local Lexical Reranker, and sample workflows so you can explore every view without external API keys. Add and hot-swap real OpenAI-Compatible or Ollama profiles anytime in `/settings`.

---

## 🔧 Configuration & Built-in MCP

<details>
<summary>🔧 Expand Environment Variables (<code>backend/.env</code>)</summary>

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
| `AGENT_HUB_DEFAULT_EMBEDDING_PROVIDER` | `local_deterministic` | Seeded Embedding profile: `local_deterministic`, `openai_compat`, or `ollama` |
| `AGENT_HUB_DEFAULT_OCR_PROVIDER` | `mock` | Seeded OCR engine: `mock`, `rapidocr`, `pypdf`, `tesseract`, `vision_llm`, `http_custom` |
| `AGENT_HUB_LANGSMITH_ENABLED` | `false` | Optional LangSmith RunTree sync (local SQLite tracing always stays on) |
| `AGENT_HUB_LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API endpoint |
| `AGENT_HUB_LANGSMITH_PROJECT` | `agent-hub` | LangSmith project name |

> Never commit `backend/.env` or local SQLite databases (`backend/data/*.db`) containing real API keys; both are ignored by default in `.gitignore`.

</details>

<details>
<summary>🔌 Expand Built-in Demo MCP Server & Production Build</summary>

**Built-in Demo MCP Server** ([`backend/app/tools/demo_mcp_server.py`](backend/app/tools/demo_mcp_server.py)):
- **Tools**: `echo_note(note)`, `project_status(component)`, `math_eval(expression)`
- **Resources**: `demo://project/info`, `demo://guide/quickstart`
- Supports both mounted **Streamable HTTP** (`http://127.0.0.1:8000/mcp`) and subprocess **`stdio`** (pre-seeded as `mcp-demo-stdio`, or runnable standalone via `python -m app.tools.demo_mcp_server`).

**Frontend Production Build:**

```bash
cd frontend
pnpm typecheck
pnpm build
```

</details>

---

## 📌 Roadmap

- [x] **Core Framework & Workbench**: FastAPI + Vue 3 eight-view studio, dark/light themes & bilingual i18n
- [x] **Visual Workflow Studio**: Full-bleed Vue Flow canvas, slide-over node inspector drawer, `output_key` / `{{vars.*}}` variable chaining, branching & SSE runs
- [x] **Advanced Wiki RAG**: SQLite FTS5 + Vector RRF hybrid search, metadata filters, Query Rewrite & Reranker
- [x] **Multi-Engine OCR & MCP**: RapidOCR / PyPDF / Vision LLM and dual-transport (`stdio` / Streamable HTTP) MCP
- [x] **Glass-Box Observability**: Local SQLite trace waterfall, token usage analytics & optional LangSmith sync
- [ ] **Loops & Parallel Fan-Out Nodes**: Batch iteration nodes and parallel branch aggregation
- [ ] **Workflow Import/Export & Template Gallery**: One-click DSL sharing and reusable workflow templates
- [ ] **Docker Compose Deployment**: Ready-to-deploy multi-stage images with persistent volume support
- [ ] **Scheduled Triggers & Webhooks**: Cron-driven and external HTTP webhook workflow execution

---

## 🌟 Related Projects & Acknowledgements

Agent Hub draws inspiration from or builds on top of these great open-source projects:

| Project | Role / Inspiration |
| --- | --- |
| **[Dify](https://github.com/langgenius/dify)** | Visual workflow orchestration UX, node variable chaining & LLMOps design |
| **[Coze Studio](https://github.com/coze-dev/coze-studio)** | Full-bleed draggable canvas & on-demand floating node inspector pattern |
| **[LobeChat](https://github.com/lobehub/lobe-chat)** | Minimalist chat UX, multi-model switching & refined dark aesthetic |
| **[RAGFlow](https://github.com/infiniflow/ragflow)** | Hybrid retrieval, chunking strategy & two-stage reranking architecture |
| **[Vue Flow](https://github.com/bcakmakoglu/vue-flow)** | Interactive graph canvas and node/edge orchestration engine |
| **[FastAPI](https://github.com/fastapi/fastapi)** | High-performance async Python REST/SSE backend framework |
| **[Model Context Protocol](https://github.com/modelcontextprotocol)** | Open standard protocol for Agent tools and external context |
| **[sqlite-vec](https://github.com/asg017/sqlite-vec)** / **[RapidOCR](https://github.com/RapidAI/RapidOCR)** | Zero-external-infra embedded vector search and offline CPU OCR |

---

## 🤝 Contributing

Contributions, issues, and feature requests are welcome!

1. Fork the repository ([moonresonance/Agent-hub](https://github.com/moonresonance/Agent-hub))
2. Create your feature branch: `git checkout -b feat/your-feature`
3. Commit your changes: `git commit -m "feat: add your feature"`
4. Push to the branch and open a Pull Request

---

## ⭐ Star History

<div align="center">
  <a href="https://star-history.com/#moonresonance/Agent-hub&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=moonresonance/Agent-hub&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=moonresonance/Agent-hub&type=Date" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=moonresonance/Agent-hub&type=Date" />
    </picture>
  </a>
</div>

---

## 📄 License

Distributed under the **MIT License**.
