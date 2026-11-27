<div align="center">

<h1>Agent Hub</h1>

<p>
  <strong>开箱即用、零外部中间件的工程级个人全栈 Agent 编排工作台</strong>
</p>

<p>
  <em>Glass-Box Personal Agent Orchestration Workbench — Workflow · Hybrid RAG · OCR · MCP · Observability</em>
</p>

<p>
  <strong>简体中文</strong> · <a href="./README.en.md">English</a>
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
  <a href="#-核心特性">核心特性</a> •
  <a href="#-为什么选择-agent-hub">项目优势</a> •
  <a href="#-工作台页面一览">工作台一览</a> •
  <a href="#-系统架构">系统架构</a> •
  <a href="#-快速开始">快速开始</a> •
  <a href="#-开发路线图">开发路线</a> •
  <a href="#-参考项目与致谢">参考项目</a> •
  <a href="#-参与贡献">参与贡献</a>
</p>

</div>

---

## ✨ 项目简介

**Agent Hub** 是一套面向个人开发者与小型团队的**工程级白盒（Glass-Box）全栈 Agent 框架**，采用 **Python (FastAPI)** 后端与 **Vue 3 + TypeScript** 前端构建。

与动辄需要部署 PostgreSQL + Redis + Qdrant + Celery 的重型平台不同，Agent Hub 坚持**单文件 SQLite 零外部重型依赖**与**全链路可观测**理念：只需几分钟即可在本地跑起完整的可视化拖拽工作流编排、混合/高级 RAG 知识库、多引擎 OCR、MCP 与原生 `@tool` 体系、多模型热切换与 Trace 瀑布流监控。

> 深入的架构选型与数据库评估见 [`docs/ARCHITECTURE_AND_EVALUATION.md`](docs/ARCHITECTURE_AND_EVALUATION.md)，前端设计体系规范见 [`docs/UI_DESIGN_SPEC.md`](docs/UI_DESIGN_SPEC.md)。

---

## 💡 为什么选择 Agent Hub

| 维度 | 传统重型 Agent 平台 | Agent Hub |
| --- | --- | --- |
| **部署成本** | 依赖 Docker + Postgres + Redis + 独立向量库 | **零外部中间件**：单文件 SQLite WAL + FTS5 + `sqlite-vec`/NumPy |
| **离线体验** | 通常强依赖外部 LLM / Embedding API Key | **开箱即用**：内置 Mock LLM、本地向量、RapidOCR CPU 与 Demo MCP |
| **可观测性** | 黑盒执行，排查 Prompt 与检索召回困难 | **白盒全链路**：本地 SQLite 永久记录 Trace 瀑布流与 Token 用量，支持一键对接 LangSmith |
| **工作流编排** | 表单式或纯代码，上下游变量难追踪 | **Dify / Coze 风格大画布**：Vue Flow 自由拖拽 + 悬浮抽屉 + `output_key` / `{{vars.*}}` 变量承接 |
| **模型灵活性** | 往往全局绑死单一 Provider | **细粒度热切换**：LLM / Embedding / OCR / Rerank 多档案管理，支持按会话或按工作流节点独立指定模型 |

---

## 🚀 核心特性

### 1. 可视化拖拽工作流编排（Dify / Coze 风格）
- **全屏大画布 + 悬浮节点抽屉**：基于 `@vue-flow/core` 构建的自由拖拽 DAG 编排器，支持节点拖拽、自动排版、适应画布、小地图缩放、双向/宽松连线、环路检测，以及点击节点时平滑滑出的毛玻璃右侧属性抽屉。
- **8 种核心节点**：`intent`（意图识别）、`llm`（模型推理）、`wiki`（知识库检索）、`ocr`（文档/图片识别）、`tool`（原生工具）、`mcp`（外部 MCP 工具）、`condition`（`TRUE`/`FALSE` 条件分支）、`output`（结果输出）。
- **结构化输出参数与上下游承接**：任意节点可配置 `output_key`，下游通过 `{{vars.<output_key>}}`、`{{vars.<output_key>.<field>}}`、`{{steps.<node_id>.output}}` 及数组下标路径直接引用上游数据，支持与 JSON 定义双向实时同步及 SSE 流式单步调试。

<details>
<summary>📌 查看工作流变量承接示例（<code>output_key</code> + <code>{{vars.*}}</code>）</summary>

```json
{
  "entry_node_id": "n_wiki",
  "nodes": [
    {
      "id": "n_wiki",
      "name": "知识库检索",
      "type": "wiki",
      "output_key": "wiki_hits",
      "config": { "query": "{{input}}", "mode": "hybrid", "top_k": 5, "use_rerank": true },
      "next": ["n_llm"]
    },
    {
      "id": "n_llm",
      "name": "总结回答",
      "type": "llm",
      "output_key": "summary",
      "config": {
        "prompt": "问题：{{input}}\n最佳参考片段：{{vars.wiki_hits.hits.0.content}}\n请给出简洁准确的回答。"
      },
      "next": ["n_output"]
    },
    {
      "id": "n_output",
      "name": "最终输出",
      "type": "output",
      "config": { "template": "{{vars.summary.content}}" }
    }
  ]
}
```

</details>

### 2. 对话工作台与精细上下文管理
- **多模式流式对话**：支持普通对话、Wiki RAG 增强对话及直接运行自定义工作流（`workflow:<id>`），支持智能流式跟随滚动与一键回到底部。
- **可控上下文窗口**：多会话管理、System Prompt 实时编辑、Token 预算条、消息固定（Pin）、OCR / Wiki 片段挂载及一键上下文压缩（Compaction）。

### 3. Wiki 混合检索与高级 RAG 流水线
- **中英混合 BM25 + 向量融合**：SQLite FTS5（`unicode61` + CJK/EN 混合分词）结合 `sqlite-vec`（自动降级 NumPy）实现 RRF 混合检索。
- **可调高级 RAG 管线**：支持 `hybrid` / `fts` / `vector` 模式切换、可调 FTS/Vector 权重、Tag 与 `source_type` 元数据过滤、LLM Query Rewrite（查询改写）及 Reranker 二阶段精排。

### 4. 多引擎 OCR 工作台
- 统一抽象 **RapidOCR（本地 CPU 开箱即用）**、**PyPDF / pypdfium2**、**Tesseract**、**Vision LLM**、**自定义 HTTP OCR** 与离线 Mock。
- 支持置信度分块高亮预览，并可一键入库 Wiki 知识库或挂载至当前会话上下文。

### 5. 原生 `@tool` 与完整 MCP 生态
- **原生工具体系**：基于 Pydantic Schema 自动生成调试表单与参数校验。
- **MCP 客户端 + 内置 Demo 服务端**：同时支持 `stdio` 子进程与 `Streamable HTTP` 协议，统一管理连接、动态发现与调用 Tools / Resources；后端启动时自动在 `/mcp` 挂载内置 Demo MCP 服务。

### 6. 多模型热切换、可观测性与现代极简 UI
- **热切换配置**：LLM / Embedding / OCR / Reranker 均支持 OpenAI-Compatible、Ollama 与离线 Mock，修改配置即时生效。
- **全链路追踪**：本地 SQLite 完整留存每次请求与工作流节点的 Trace 瀑布流、延迟和 Token 统计，并支持一键开启 **LangSmith** 远端同步。
- **极简双主题 & 双语**：支持深色（Obsidian / Zinc）与浅色（Editorial Daylight）主题切换，以及全界面实时 **简体中文 / English** 切换。

---

## 🧭 工作台页面一览

| 路径 | 快捷键 | 页面模块 | 核心能力 |
| --- | --- | --- | --- |
| `/chat` | `Alt+1` | 对话工作台 | 流式对话、挂载工作流执行、单次模型切换、RAG 开关 |
| `/workflows` | `Alt+2` | 工作流编排 | Vue Flow 全屏画布、拖拽节点/连线、悬浮属性抽屉、`output_key` 变量承接、SSE 运行 |
| `/context` | `Alt+3` | 上下文管理 | 会话切换、System Prompt、Token 预算条、固定片段与一键压缩 |
| `/wiki` | `Alt+4` | Wiki 知识库 | 文档管理、混合检索、权重/标签过滤/改写/重排调试、一键重建索引 |
| `/ocr` | `Alt+5` | OCR 工作台 | 图片/PDF 上传识别、置信度分块查看、一键桥接至 Wiki 或会话上下文 |
| `/tools-mcp` | `Alt+6` | MCP 与工具中心 | 原生 `@tool` 调试、MCP Server 管理（stdio / HTTP）、Tools & Resources 调用 |
| `/monitoring` | `Alt+7` | 监控与追踪 | Token/耗时 KPI、模型维度统计、Trace 瀑布流详情与 LangSmith 联动 |
| `/settings` | `Alt+8` | 模型与系统设置 | LLM / Embedding / OCR / Rerank 多配置管理、意图路由规则、LangSmith 开关 |

---

## 📐 系统架构

```mermaid
flowchart TB
  FE["Frontend (Vue 3.5 + TypeScript + Pinia + Vue Flow)<br/>8 大工作台视图 · 悬浮抽屉画布 · 中英双语 · 深浅主题"]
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

<details>
<summary>📂 展开查看完整项目目录结构</summary>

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
├── README.md                    # 简体中文文档
└── README.en.md                 # English Documentation
```

</details>

---

## ⚡ 快速开始

### 环境要求

- **Python**：`3.12+`（要求 `>=3.12, <3.14`）
- **uv**：Python 虚拟环境与依赖管理器（[安装指南](https://docs.astral.sh/uv/)）
- **Node.js**：`22+`
- **pnpm**：`9+` / `10+`
- *（可选）* 仅当使用 `tesseract` OCR 引擎时需安装 Tesseract CLI；默认内置的 `rapidocr`（CPU）与 `pypdf` 无需任何外部依赖。

### 1. 克隆项目

```bash
git clone https://github.com/moonresonance/Agent-hub.git
cd Agent-hub
```

### 2. 启动方式

#### 方式 A：Windows 一键启动（推荐）

```powershell
# 首次运行可附带 -Setup 自动创建虚拟环境并安装前后端依赖
.\scripts\start-dev.ps1 -Setup

# 日常一键启动
.\scripts\start-dev.ps1
```

> 支持参数：`-BackendPort 8000`、`-FrontendPort 5173`、`-Setup`。

#### 方式 B：手动分别启动（Windows / macOS / Linux）

**启动后端：**

```powershell
# Windows PowerShell
cd backend
uv venv --python 3.12
uv sync
Copy-Item .env.example .env -ErrorAction SilentlyContinue

# 直接运行（同样支持 PyCharm / VSCode 直接右键运行 app/main.py）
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

**启动前端：**

```bash
cd frontend
pnpm install
pnpm dev --host 127.0.0.1 --port 5173
```

### 3. 访问地址

- **前端工作台**：`http://127.0.0.1:5173`
- **后端 OpenAPI 文档**：`http://127.0.0.1:8000/docs`
- **健康检查接口**：`http://127.0.0.1:8000/api/health`
- **内置 Demo MCP（Streamable HTTP）**：`http://127.0.0.1:8000/mcp`

> 首次启动已预置离线 Mock LLM、本地向量模型、词法重排器与示例工作流，无需配置任何外部 Key 即可完整体验；随时可在 `/settings` 页面添加并热切换 OpenAI-Compatible 或 Ollama 真实模型。

---

## 🔧 配置与内置 MCP

<details>
<summary>🔧 展开查看环境变量说明（<code>backend/.env</code>）</summary>

所有后端配置均使用 `AGENT_HUB_` 前缀，完整模板见 [`backend/.env.example`](backend/.env.example)：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `AGENT_HUB_DATA_DIR` | `data` | SQLite 数据库与上传文件存储目录 |
| `AGENT_HUB_DB_PATH` | *（空）* | 显式指定数据库文件路径（可设为 `:memory:`） |
| `AGENT_HUB_MAX_UPLOAD_BYTES` | `20971520` | 单文件上传大小上限（默认 20 MiB） |
| `AGENT_HUB_HOST` / `AGENT_HUB_PORT` | `127.0.0.1` / `8000` | 后端监听地址与端口 |
| `AGENT_HUB_LOG_LEVEL` | `INFO` | 日志级别（内置敏感字段自动脱敏） |
| `AGENT_HUB_VECTOR_BACKEND` | `auto` | 向量检索后端：`auto`、`sqlite_vec`、`numpy` |
| `AGENT_HUB_DEFAULT_LLM_PROVIDER` | `mock` | 初始 LLM 类型：`mock`、`openai_compat`、`ollama` |
| `AGENT_HUB_DEFAULT_EMBEDDING_PROVIDER` | `local_deterministic` | 初始 Embedding 类型：`local_deterministic`、`openai_compat`、`ollama` |
| `AGENT_HUB_DEFAULT_OCR_PROVIDER` | `mock` | 初始 OCR 引擎：`mock`、`rapidocr`、`pypdf`、`tesseract`、`vision_llm`、`http_custom` |
| `AGENT_HUB_LANGSMITH_ENABLED` | `false` | 是否开启 LangSmith 远端追踪（本地 SQLite 始终开启） |
| `AGENT_HUB_LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` | LangSmith API 地址 |
| `AGENT_HUB_LANGSMITH_PROJECT` | `agent-hub` | LangSmith 项目名称 |

> 请勿将包含真实 API Key 的 `backend/.env` 或本地数据库 `backend/data/*.db` 提交至 Git（已在 `.gitignore` 中默认忽略）。

</details>

<details>
<summary>🔌 展开查看内置 Demo MCP 服务端与前端生产构建</summary>

**内置 Demo MCP 服务端**（[`backend/app/tools/demo_mcp_server.py`](backend/app/tools/demo_mcp_server.py)）：
- 暴露 **Tools**：`echo_note(note)`、`project_status(component)`、`math_eval(expression)`
- 暴露 **Resources**：`demo://project/info`、`demo://guide/quickstart`
- 同时支持挂载式 **Streamable HTTP**（`http://127.0.0.1:8000/mcp`）与子进程 **`stdio`**（默认已预置 `mcp-demo-stdio`，也可运行 `python -m app.tools.demo_mcp_server` 独立启动）。

**前端生产构建：**

```bash
cd frontend
pnpm typecheck
pnpm build
```

</details>

---

## 📌 开发路线图

- [x] **核心框架 & 全栈工作台**：FastAPI + Vue 3 八大工作台视图、深浅双主题与中英双语切换
- [x] **可视化工作流画布**：Vue Flow 自由拖拽、悬浮节点属性抽屉、`output_key` / `{{vars.*}}` 变量承接、条件分支与 SSE 流式执行
- [x] **高级 Wiki RAG**：SQLite FTS5 + 向量 RRF 混合检索、元数据过滤、Query Rewrite 与 Reranker 精排
- [x] **多引擎 OCR & MCP 生态**：RapidOCR / PyPDF / Vision LLM 与 `stdio` / Streamable HTTP 双模 MCP
- [x] **白盒可观测性**：本地 SQLite Trace 瀑布流、Token 统计与可选 LangSmith 同步
- [ ] **工作流循环与并行子图**：支持 Loop / Iteration 批处理节点与并发分支汇聚
- [ ] **工作流导入/导出与模板市场**：支持 DSL 一键分享与社区模板复用
- [ ] **Docker Compose 一键容器化部署**：提供开箱即用的前后端镜像与数据卷持久化方案
- [ ] **定时触发与 Webhook 集成**：支持 Cron 周期任务与外部 HTTP Webhook 触发工作流

---

## 🌟 参考项目与致谢

Agent Hub 在交互理念、架构设计与核心组件上受到以下优秀开源项目的启发或基于其构建：

| 项目 | 角色 / 灵感来源 |
| --- | --- |
| **[Dify](https://github.com/langgenius/dify)** | 可视化工作流编排体验、节点变量传递与 LLMOps 工作台灵感 |
| **[Coze Studio](https://github.com/coze-dev/coze-studio)** | 全屏拖拽画布与按需浮层节点编辑交互参考 |
| **[LobeChat](https://github.com/lobehub/lobe-chat)** | 极简高质感对话界面、多模型切换与现代化暗色设计参考 |
| **[RAGFlow](https://github.com/infiniflow/ragflow)** | 混合检索、分块策略与二阶段重排（Rerank）工程实践参考 |
| **[Vue Flow](https://github.com/bcakmakoglu/vue-flow)** | 前端高性能可视化流程图与节点连线核心引擎 |
| **[FastAPI](https://github.com/fastapi/fastapi)** | 高性能异步 Python Web 与 OpenAPI 后端框架 |
| **[Model Context Protocol](https://github.com/modelcontextprotocol)** | 开放标准的 Agent 工具与外部上下文协议 |
| **[sqlite-vec](https://github.com/asg017/sqlite-vec)** / **[RapidOCR](https://github.com/RapidAI/RapidOCR)** | 零外部依赖的本地嵌入式向量检索与 CPU OCR 能力支撑 |

---

## 🤝 参与贡献

欢迎提交 Issue 与 Pull Request 一起完善 Agent Hub：

1. Fork 本仓库（[moonresonance/Agent-hub](https://github.com/moonresonance/Agent-hub)）
2. 创建特性分支：`git checkout -b feat/your-feature`
3. 提交变更：`git commit -m "feat: add your feature"`
4. 推送分支并提交 Pull Request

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

## 📄 开源协议

本项目采用 **MIT License** 开源，欢迎自由使用、修改与二次开发。
