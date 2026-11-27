# Agent Hub

<p align="center">
  <strong>工程级个人全栈 Agent 编排工作台（Glass-Box Personal Agent Workbench）</strong>
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="./README.en.md">English</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-0.165+-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white" alt="Vue 3.5" />
  <img src="https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white" alt="TypeScript" />
  <img src="https://img.shields.io/badge/SQLite-FTS5%20%2B%20Vector-003B57?logo=sqlite&logoColor=white" alt="SQLite FTS5 + Vector" />
  <img src="https://img.shields.io/badge/MCP-Streamable%20HTTP%20%2F%20stdio-111827" alt="MCP" />
</p>

**Agent Hub** 是一套开箱即用、零外部重型中间件依赖的个人工程级 Agent 框架，采用 **Python (FastAPI)** 后端与 **Vue 3 + TypeScript** 前端，覆盖 **可视化拖拽工作流编排、上下文与 Token 预算管理、混合/高级 RAG 知识库、多引擎 OCR、原生工具与 MCP 集成、意图识别路由、多模型配置热切换、以及本地 SQLite + LangSmith 全链路可观测性**。

> 框架选型与数据库可行性深度评估详见 [`docs/ARCHITECTURE_AND_EVALUATION.md`](docs/ARCHITECTURE_AND_EVALUATION.md)，前端设计规范详见 [`docs/UI_DESIGN_SPEC.md`](docs/UI_DESIGN_SPEC.md)。

---

## 核心特性

### 1. 可视化拖拽工作流编排（Dify / Coze 风格）
- **全屏大画布 + 悬浮节点抽屉**：基于 `@vue-flow/core` 构建的自由拖拽 DAG 编排画布，支持节点拖拽、自动排版、画布适应、小地图缩放、双向连线、环路检测以及按需滑出的右侧节点检查器抽屉。
- **8 种核心节点类型**：`intent`（意图识别）、`llm`（模型推理）、`wiki`（知识库检索）、`ocr`（文档/图片提取）、`tool`（原生工具）、`mcp`（外部 MCP 工具）、`condition`（条件分支 `TRUE` / `FALSE`）、`output`（结果输出）。
- **节点输出变量与上下游承接**：每个节点支持自定义输出变量名 `output_key`，下游节点可通过 `{{vars.<output_key>}}`、`{{vars.<output_key>.<field>}}`、`{{steps.<node_id>.output}}` 及数组下标路径（如 `{{vars.wiki_hits.hits.0.content}}`）直接引用上游结构化输出，并支持与 JSON 定义双向实时同步及 SSE 流式执行追踪。

### 2. 对话工作台与上下文管理
- **多模式对话**：支持常规对话、Wiki RAG 增强对话、以及直接挂载自定义工作流（`workflow:<id>`）流式运行，内置智能跟随滚动与一键回到底部。
- **精细上下文控制**：支持多会话持久化、System Prompt 编辑、Token 预算条实时监控、消息固定（Pin）、OCR / Wiki 片段挂载以及一键上下文压缩（Compaction）。

### 3. Wiki 混合检索与高级 RAG
- **单文件 SQLite 零外部依赖**：基于 SQLite WAL + FTS5（`unicode61` + 中英混合分词）与 `sqlite-vec`（自动回退 NumPy）实现 BM25 + 向量混合检索与 RRF 融合排序。
- **高级 RAG 流水线**：支持检索模式切换（`hybrid` / `fts` / `vector`）、可调 FTS/Vector 权重、Tag 与来源类型（`source_type`）元数据过滤、LLM Query Rewrite（查询改写）以及 Reranker（本地词法或远程重排模型）二阶段精排。

### 4. 多引擎 OCR 工作台
- 内置多引擎抽象，支持 **RapidOCR（本地 CPU 开箱即用）**、**PyPDF / pypdfium2**、**Tesseract**、**Vision LLM**、**自定义 HTTP 接口** 及离线 Mock。
- 提取结果支持置信度分块查看，并可一键桥接写入 Wiki 知识库或挂载到当前会话上下文。

### 5. 原生 `@tool` 与 MCP 生态
- **原生工具注册表**：基于 Pydantic Schema 自动生成表单与 JSON 校验，内置计算、时间、Wiki 搜索等工具并易于扩展。
- **完整 MCP 客户端 + 内置 Demo MCP 服务端**：支持 `stdio` 子进程与 `Streamable HTTP` 两种传输协议，管理连接、动态发现与调用 Tools / Resources；后端启动时同时在 `/mcp` 挂载内置 Demo MCP 服务。

### 6. 多模型热切换、意图路由与全链路观测
- **多 Profile 自由组合**：LLM、Embedding、OCR、Reranker 均支持多配置档案热切换，支持 OpenAI-Compatible、Ollama 及离线 Mock；支持在 Chat 与每个工作流节点中单独覆盖模型配置。
- **混合意图路由**：规则引擎 + 结构化 LLM 分类 + 确定性降级策略。
- **Glass-Box 可观测性**：本地 SQLite 永久记录每次请求/工作流步骤的 Trace 瀑布流、耗时与 Token 用量，同时支持一键开启可选的 **LangSmith** 远端同步。
- **现代极简体验**：深色（Obsidian / Zinc）与浅色（Editorial Daylight）双主题切换，全界面实时中英文（`中文` / `EN`）切换。

---

## 系统架构

```mermaid
flowchart TB
  FE["Frontend (Vue 3.5 + TypeScript + Pinia + Vue Flow)<br/>8 大工作台视图 · 中英双语 · 深浅主题"]
  API["FastAPI Backend (REST + SSE + /mcp Streamable HTTP)"]

  FE -->|"/api/* & /mcp"| API

  subgraph Core["Agent Core Modules (backend/app)"]
    WF["workflow/<br/>DAG 引擎 · 变量承接 {{vars.*}} · 检查点 · 取消 · SSE"]
    INT["intent/<br/>规则 + LLM 混合意图路由"]
    CTX["context/<br/>会话管理 · Token 预算 · Pin · 压缩"]
    WIKI["wiki/<br/>CJK/EN FTS5 + Vector RRF · Rewrite · Rerank"]
    OCR["ocr/<br/>RapidOCR · PyPDF · Tesseract · Vision LLM · HTTP"]
    TOOLS["tools/<br/>@tool 注册表 · MCPClientManager · Demo MCP"]
  end

  API --> WF & INT & CTX & WIKI & OCR & TOOLS

  subgraph Infra["Platform & Storage"]
    PROV["providers/<br/>多 Profile 热切换 (LLM / Embedding / OCR / Rerank)"]
    OBS["observability/<br/>SQLite Trace 瀑布流 + 用量统计 + 可选 LangSmith"]
    DB["storage/<br/>aiosqlite WAL + FTS5 + sqlite-vec / NumPy"]
  end

  Core --> PROV & OBS --> DB
```

---

## 工作台页面一览

| 路径 | 快捷键 | 模块名称 | 核心功能 |
| --- | --- | --- | --- |
| `/chat` | `Alt+1` | 对话工作台 | 流式对话、挂载工作流执行、单次模型切换、RAG 开关 |
| `/workflows` | `Alt+2` | 工作流编排 | Vue Flow 全屏画布、拖拽节点/连线、悬浮属性抽屉、`output_key` 变量承接、SSE 运行 |
| `/context` | `Alt+3` | 上下文管理 | 会话切换、System Prompt、Token 预算、固定片段与上下文压缩 |
| `/wiki` | `Alt+4` | Wiki 知识库 | 文档管理、混合检索、权重/过滤/改写/重排调试、一键重建索引 |
| `/ocr` | `Alt+5` | OCR 工作台 | 图片/PDF 上传识别、置信度分块查看、一键入库 Wiki 或会话上下文 |
| `/tools-mcp` | `Alt+6` | MCP 与工具中心 | 原生 `@tool` 调试、MCP Server 管理（stdio / HTTP）、Tools & Resources 调用 |
| `/monitoring` | `Alt+7` | 监控与追踪 | Token/耗时 KPI、模型维度统计、Trace 瀑布流详情与 LangSmith 联动 |
| `/settings` | `Alt+8` | 模型与系统设置 | LLM / Embedding / OCR / Rerank 多配置管理、意图路由规则、LangSmith 开关 |

---

## 目录结构

```text
agent-hub/
├── backend/                     # FastAPI 后端服务
│   ├── app/
│   │   ├── api/v1/              # REST / SSE 路由（chat, workflows, wiki, ocr, context, tools, mcp, intent, monitoring, config, health）
│   │   ├── context/             # 会话上下文、Token 预算窗口与压缩
│   │   ├── core/                # 配置管理 (pydantic-settings)、统一错误封装、脱敏日志
│   │   ├── intent/              # 规则 + LLM 混合意图路由器
│   │   ├── observability/       # SQLite Trace 追踪与可选 LangSmith RunTree
│   │   ├── ocr/                 # 多引擎 OCR 适配层与任务管理
│   │   ├── providers/           # LLM / Embedding / OCR / Reranker 客户端与热切换注册表
│   │   ├── storage/             # aiosqlite 数据库连接、迁移、仓储层与向量存储
│   │   ├── tools/               # @tool 原生工具体系、MCP 客户端与内置 Demo MCP 服务
│   │   ├── wiki/                # 文档分块、中英分词、FTS5 + Vector 混合检索与精排
│   │   ├── workflow/            # 声明式 DAG 引擎、变量解析 ({{vars.*}}) 与模板
│   │   └── main.py              # 应用入口（支持 uvicorn 与直接 python 运行）
│   ├── .env.example             # 环境变量模板
│   ├── pyproject.toml           # Python 依赖与工程配置
│   └── uv.lock
├── frontend/                    # Vue 3 + TypeScript + Vite 前端工作台
│   ├── src/
│   │   ├── api/                 # 类型安全的 REST & SSE 客户端封装
│   │   ├── components/          # UI 基础组件、布局壳层、领域组件与 Vue Flow 工作流画布
│   │   ├── i18n/                # 完整 zh-CN / en-US 双语国际化
│   │   ├── router/              # 8 大工作台路由与快捷键元信息
│   │   ├── stores/              # Pinia 状态管理（chat, system, notifications）
│   │   ├── styles/              # 设计 Token、极简深浅双主题与全局布局样式
│   │   └── views/               # 8 大核心业务视图
│   ├── package.json
│   └── vite.config.ts
├── docs/                        # 架构评估与 UI 设计规范
│   ├── ARCHITECTURE_AND_EVALUATION.md
│   └── UI_DESIGN_SPEC.md
├── scripts/
│   └── start-dev.ps1            # Windows 一键启动前后端开发服务脚本
├── README.md                    # 中文文档
└── README.en.md                 # 英文文档
```

---

## 环境要求

- **Python**：`3.12+`（要求 `>=3.12, <3.14`）
- **uv**：Python 虚拟环境与依赖管理器（[安装指南](https://docs.astral.sh/uv/)）
- **Node.js**：`22+`
- **pnpm**：`9+` / `10+`
- *（可选）* 如需使用 `tesseract` OCR 引擎，需在系统 `PATH` 中安装 Tesseract CLI；默认的 `rapidocr`（CPU）与 `pypdf` 无需额外外部服务即可离线运行。

---

## 快速开始

### 方式一：Windows 一键启动（推荐）

在项目根目录执行：

```powershell
# 首次运行可附带 -Setup 自动创建虚拟环境并安装前后端依赖
.\scripts\start-dev.ps1 -Setup

# 后续日常启动
.\scripts\start-dev.ps1
```

可选参数：
- `-BackendPort 8000`（默认 `8000`）
- `-FrontendPort 5173`（默认 `5173`）
- `-Setup`（缺失 `.venv` 或 `node_modules` 时自动安装依赖）

### 方式二：手动分别启动

#### 1. 启动后端

```powershell
# Windows PowerShell
cd backend
uv venv --python 3.12
uv sync
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# 启动服务（支持 uvicorn 或直接运行 main.py，也支持 PyCharm/VSCode 直接右键运行 main.py）
.\.venv\Scripts\python.exe app\main.py
# 或：.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
# macOS / Linux
cd backend
uv venv --python 3.12
uv sync
cp -n .env.example .env || true

.venv/bin/python app/main.py
# 或：.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 2. 启动前端

```bash
cd frontend
pnpm install
pnpm dev --host 127.0.0.1 --port 5173
```

### 访问地址

启动完成后，在浏览器访问：

- **前端工作台**：`http://127.0.0.1:5173`
- **后端 OpenAPI 文档**：`http://127.0.0.1:8000/docs`
- **健康检查接口**：`http://127.0.0.1:8000/api/health`
- **内置 Demo MCP（Streamable HTTP）**：`http://127.0.0.1:8000/mcp`

> 首次启动默认内置离线可用的 Mock LLM / Local Deterministic Embedding / Local Lexical Reranker 与示例工作流，无需任何外部 API Key 即可完整体验全部功能；随时可在 `/settings` 页面添加并切换真实 OpenAI-Compatible 或 Ollama 模型。

---

## 环境变量配置（`backend/.env`）

所有后端配置均使用 `AGENT_HUB_` 前缀，完整模板见 [`backend/.env.example`](backend/.env.example)：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `AGENT_HUB_DATA_DIR` | `data` | SQLite 数据库与上传文件存储目录 |
| `AGENT_HUB_DB_PATH` | *（空）* | 显式指定数据库文件路径（可设为 `:memory:` 用于临时运行） |
| `AGENT_HUB_MAX_UPLOAD_BYTES` | `20971520` | 单文件上传大小上限（默认 20 MiB） |
| `AGENT_HUB_HOST` / `AGENT_HUB_PORT` | `127.0.0.1` / `8000` | 后端监听地址与端口 |
| `AGENT_HUB_LOG_LEVEL` | `INFO` | 日志级别（自动对敏感 Key 脱敏） |
| `AGENT_HUB_VECTOR_BACKEND` | `auto` | 向量检索后端：`auto`、`sqlite_vec` 或 `numpy` |
| `AGENT_HUB_DEFAULT_LLM_PROVIDER` | `mock` | 初始默认 LLM 类型：`mock`、`openai_compat`、`ollama` |
| `AGENT_HUB_DEFAULT_LLM_MODEL` | `mock-chat-v1` | 初始默认 LLM 模型名 |
| `AGENT_HUB_DEFAULT_EMBEDDING_PROVIDER` | `local_deterministic` | 初始 Embedding 类型：`local_deterministic`、`openai_compat`、`ollama` |
| `AGENT_HUB_DEFAULT_OCR_PROVIDER` | `mock` | 初始 OCR 引擎：`mock`、`rapidocr`、`pypdf`、`tesseract`、`vision_llm`、`http_custom` |
| `AGENT_HUB_LANGSMITH_ENABLED` | `false` | 是否启用可选 LangSmith 远端追踪（本地 SQLite 追踪始终开启） |
| `AGENT_HUB_LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API 地址 |
| `AGENT_HUB_LANGSMITH_PROJECT` | `agent-hub` | LangSmith 项目名称 |

> 提示：请勿将包含真实 API Key 的 `backend/.env` 或本地数据库 `backend/data/*.db` 提交到版本库，已在 `.gitignore` 中默认排除。

---

## 内置 Demo MCP 服务端

项目自带示例 MCP 服务端 [`backend/app/tools/demo_mcp_server.py`](backend/app/tools/demo_mcp_server.py)，暴露以下能力：
- **Tools**：`echo_note(note)`、`project_status(component)`、`math_eval(expression)`
- **Resources**：`demo://project/info`、`demo://guide/quickstart`

支持两种接入方式：
1. **挂载式 Streamable HTTP**：后端启动后自动暴露在 `http://127.0.0.1:8000/mcp`。
2. **子进程 `stdio`**：系统默认预置 `mcp-demo-stdio` 配置，也可单独执行：
   ```bash
   cd backend
   python -m app.tools.demo_mcp_server
   ```

---

## 生产构建（前端）

```bash
cd frontend
pnpm typecheck
pnpm build
```

构建产物输出至 `frontend/dist/`。
