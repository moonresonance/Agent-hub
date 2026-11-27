# `agent-hub` — UI Information Architecture, Interaction & Visual Design Specification

- **Status**: Authoritative Design Specification (v1.0)
- **Target Stack**: Vue `3.5.x` (`<script setup lang="ts">`) · Vite `8.x` · Pinia `4.x` · Vue Router `5.x` · TypeScript `7.x` · Pure CSS Custom Properties (zero heavy external UI library dependencies)
- **Backend Alignment**: FastAPI REST + SSE (`/api/v1/*` or `/api/*`) backed by SQLite (WAL) + FTS5 + `sqlite-vec`/NumPy + official `mcp` SDK + standalone `langsmith` SDK with local SQLite fallback
- **Primary Viewport**: Desktop Engineering Workbench (`>=1280px`), gracefully responsive down to `768px`/`390px` with zero horizontal overflow

---

## 1. Design Goals & Product Principles

1. **Engineering Transparency Over Black-Box Magic**: Every agent turn must expose *why* it acted—detected Intent, retrieved Wiki chunks with BM25/Vector/RRF scores, injected Context budget, invoked `@tool` or `MCP` calls, and LangSmith/local `trace_id`.
2. **Closed-Loop End-to-End Operability**: A developer must be able to walk the entire core pipeline without leaving the browser:
   `Upload/OCR -> Send to Wiki or Session Context -> Hybrid Search Verify -> Chat / Workflow Run with Intent + Tool/MCP -> Inspect Token Usage & Trace Waterfall -> Hot-Swap Cloud/Local Providers & LangSmith`.
3. **Zero-Friction Testability & Determinism**: Every interactive control, status badge, stream container, and form field has a stable `data-testid` contract for Vitest component tests and Playwright E2E automation.
4. **Lightweight & Conflict-Free Architecture**: Avoid heavy third-party Vue component suites (Element Plus, Ant Design Vue, Vuetify) that often lag behind Vue `3.5` / Vite `8` / TS `7`. Use pure CSS design tokens + 14 internal Vue 3 primitives (`Ah*`).

---

## 2. Information Architecture (IA) & Navigation

### 2.1 Application Shell Layout

The shell uses a fixed full-viewport CSS Grid (`100dvh`) with a **Persistent Slim Left Navigation Rail**, a **Top Context & Status Bar**, and a **Scroll-Isolated Main Workspace**:

```text
+------------------+---------------------------------------------------------------+
|  AGENT HUB       |  [Page Title]   [LLM Pill] [Emb Pill] [OCR Pill] [LS Pill] [●] |
+------------------+---------------------------------------------------------------+
| RUNTIME          |                                                               |
| > Chat Studio    |                                                               |
|   Workflows      |                                                               |
|   Context Mgr    |                   MAIN WORKSPACE (<router-view />)            |
|                  |              (min-width: 0; overflow-y: auto; flex: 1)        |
| KNOWLEDGE        |                                                               |
|   Wiki KB        |                                                               |
|   OCR Workbench  |                                                               |
|                  |                                                               |
| CAPABILITIES     |                                                               |
|   MCP & Tools    |                                                               |
|                  |                                                               |
| SYSTEM           |                                                               |
|   Monitoring     |                                                               |
|   Settings       |                                                               |
|                  |                                                               |
| [<< Collapse]    |                                                               |
+------------------+---------------------------------------------------------------+
```

#### A. Persistent Left Navigation Rail (`AppRail.vue`)
- **Width**: `220px` expanded (default on `>=1280px`), `64px` icon-only collapsed (`1024px–1279px` default or user-toggled via collapse button, persisted in `localStorage`).
- **Brand Header** (`52px` height aligned with Topbar): Geometric `AgentHub` mark + `v0.1` badge (icon only when collapsed).
- **Grouped Navigation Sections**:
  1. **RUNTIME**: `/chat` (**Chat Studio**, `Alt+1`), `/workflows` (**Workflows**, `Alt+2`), `/context` (**Context**, `Alt+3`)
  2. **KNOWLEDGE**: `/wiki` (**Wiki KB**, `Alt+4`), `/ocr` (**OCR Workbench**, `Alt+5`)
  3. **CAPABILITIES**: `/tools-mcp` (**MCP & Tools**, `Alt+6`)
  4. **OBSERVABILITY & CONFIG**: `/monitoring` (**Monitoring**, `Alt+7`), `/settings` (**Settings**, `Alt+8`)
- **Active State**: `3px` left accent indicator (`--accent-primary`), elevated `--bg-elevated` pill background, crisp primary text. Collapsed mode reveals full label + shortcut via native `title`/tooltip.

#### B. Top Context & Status Bar (`AppTopbar.vue`, `52px` height)
- **Left Zone**: Mobile/compact drawer toggle (`<1024px` only) + Active Route Title + optional contextual chip (e.g., `Session: #s-01 · 3.2k / 16k tok`).
- **Right Zone (Profile Pills + Health + Theme)**:
  - **4 Active Profile Pills** (each clickable -> navigates to `/settings#<section>`):
    1. **LLM Pill** (`topbar-pill-llm`): e.g., `LLM: openai_compat · gpt-4o-mini`, `ollama · qwen2.5`, or `mock`
    2. **Embedding Pill** (`topbar-pill-embedding`): e.g., `Emb: local_deterministic` or `ollama · nomic-embed`
    3. **OCR Pill** (`topbar-pill-ocr`): e.g., `OCR: rapidocr` / `vision_llm` / `http_custom` / `mock`
    4. **LangSmith Pill** (`topbar-pill-langsmith`): Green dot + `LangSmith: Synced (<project>)` when enabled & reachable; Slate/Blue dot + `LangSmith: Local Fallback` when disabled/no key; Amber/Rose dot + `LangSmith: Sync Error` when remote check fails (local SQLite recording remains active).
  - **Quick Health Indicator** (`topbar-health-indicator`): Dot + label (`Healthy` / `Degraded` / `Offline`). Clicking opens popover with SQLite WAL, FTS5, Vector Engine (`sqlite-vec` vs `NumPy fallback`), MCP connected count, and `Refresh` button.
  - **Theme Toggle** (`topbar-theme-toggle`): Cycles Dark (default Obsidian Graphite) <-> Light (Daylight Slate), persisted in `localStorage`.

### 2.2 Route Map & Page Hierarchy

| Route | View Component | Page Title | Primary Purpose |
|---|---|---|---|
| `/` | Redirect | — | Redirects to `/chat` |
| `/chat` | `ChatStudioView.vue` | Chat & Agent Studio | Multi-turn conversation, quick OCR upload, SSE streaming, inline Intent/Wiki/Tool/MCP trace cards, right Context & Live Trace drawer |
| `/workflows` | `WorkflowStudioView.vue` | Workflow Studio | Workflow list, visual pipeline canvas + JSON/form editor (`intent`/`llm`/`wiki`/`ocr`/`tool`/`mcp`/`condition`), run launcher, live step inspector |
| `/context` | `ContextManagerView.vue` | Context Manager | Session switcher, stacked token budget bar, system/summary/pinned Wiki-OCR/history CRUD, manual compaction |
| `/wiki` | `WikiKnowledgeView.vue` | Wiki Knowledge Base | Document library, text/Markdown/file ingest, chunk inspector, hybrid search tester (FTS5 BM25 + Vector + RRF breakdown) |
| `/ocr` | `OcrWorkbenchView.vue` | OCR Workbench | Image/PDF upload & preview, OCR engine selector, extracted text & block confidence viewer, 1-click Send to Wiki / Attach to Context |
| `/tools-mcp` | `ToolsMcpHubView.vue` | MCP & Tool Hub | Two-tab workspace: Local `@tool` catalog + JSON-schema test runner; MCP Server registry (`stdio`/`SSE`/`Streamable HTTP`), connect/disconnect, tool/resource call tester |
| `/monitoring` | `MonitoringView.vue` | Usage & Trace Monitor | KPI cards, model/provider breakdown, filterable Trace Explorer & span waterfall, LangSmith status badge & external trace link |
| `/settings` | `SettingsView.vue` | Models & Providers Settings | LLM, Embedding, OCR profile CRUD + connection tester, Intent router rules/thresholds + dry-run classifier, LangSmith config |

---

## 3. Detailed Page & Interaction Specifications (All 8 Views)

### 3.1 `/chat` — Chat & Agent Studio (`ChatStudioView.vue`)
- **Left Session Strip (`240px`, collapsible)**: `+ New Session` button, session list (title, turn count, updated time, delete button).
- **Center Conversation Stage (`flex: 1; min-width: 0`)**:
  - Header: Active session title, execution mode selector (`Auto (Intent Router)` | `Direct Chat` | `Wiki QA` | specific Workflow), toggle button for Right Drawer (`Context & Live Trace`).
  - **Message Stream**:
    - User Turn: Right-aligned subtle elevated bubble + timestamp + attached OCR/file chips.
    - Assistant Turn: Full-width clean card containing:
      1. **Inline Execution Trace Strip** (collapsible chips): **Intent Badge** (`wiki_qa · 0.94 · rule`), **Wiki Citations** (`3 chunks` -> expands doc title, chunk ID, RRF score, snippet), **Tool / MCP Calls** (`Tool: calculator · 12ms` / `MCP: demo/echo · 24ms` -> expands input/output JSON).
      2. **Response Body**: Safe HTML-escaped Markdown rendering (headings, lists, tables, fenced code blocks with copy button, `[doc#chunk]` citation badges).
      3. **Metadata Footer**: `prompt + completion = total tokens` · `latency ms` · clickable `trace:<short_id>` deep-linking to `/monitoring?trace=<trace_id>`.
  - **Composer & Quick OCR Dropzone**:
    - Drag-and-drop overlay + `+ Attach / Quick OCR` file picker accepting `.png/.jpg/.jpeg/.webp/.pdf`. Immediately triggers `POST /api/ocr/extract`, displays attachment chip (`filename · conf% · chars`) with `Keep Attached`, `Pin to Context`, or `Remove`.
    - Multiline textarea (`Enter` sends, `Shift+Enter` newline) + `Send` / `Stop` (`AbortController`) CTA.
- **Right Collapsible Drawer (`360px`, `Context & Live Trace`)**:
  - Tab 1 **Context**: Mini stacked token budget bar, pinned Wiki/OCR items with 1-click unpin, active system prompt preview, link `Open Context Manager ->`.
  - Tab 2 **Live Trace**: Real-time SSE span timeline (`Intent` -> `Wiki` -> `LLM` -> `Tool/MCP`) with status dots and expandable JSON payloads.
- **SSE Handling**: Uses `fetch()` + `ReadableStream` parser on `POST /api/chat/stream` handling `session`, `intent`, `context`, `wiki_hits`, `tool_start`, `tool_end`, `token`, `usage`, `done`, `error`.

### 3.2 `/workflows` — Workflow Studio (`WorkflowStudioView.vue`)
- **Left Workflow List (`260px`)**: `+ New Workflow`, saved/template workflow cards (name, node count, last status badge, delete).
- **Center Pipeline Editor (`flex: 1; min-width: 0`)**:
  - Toolbar: Name input, `Save`, mode toggle (`Visual Pipeline` | `JSON Editor`), validation badge, `+ Add Node` selector (`intent`, `llm`, `wiki`, `ocr`, `tool`, `mcp`, `condition`).
  - **Visual Pipeline**: Connected node cards with color-coded type accent, branch lanes for `condition` (`true` / `false`), live execution status ring, reorder/delete actions.
  - **JSON Editor**: Monospace editor with live schema validation, `Format JSON`, and bidirectional sync with Visual mode.
- **Right Node Inspector (`320px`)**: Schema-driven form for selected node (`id`, `name`, `type`, edges, prompt templates with `{{input}}`/`{{steps.x.output}}` chips, LLM/Wiki/OCR/Tool/MCP/Condition fields).
- **Bottom Run Launcher & Step Inspector**: Input payload + optional `session_id` + `Run Workflow` (SSE); live step status pills (`pending` -> `running` -> `completed`/`failed`/`skipped`), latency, expandable input/output JSON & `trace_id` link.

### 3.3 `/context` — Context Manager (`ContextManagerView.vue`)
- **Left Session List (`250px`)**: Switch/create/delete sessions.
- **Top Token Budget Card**: Session title, `used / max_tokens (%)`, `Compact History` button, and **Stacked Horizontal Progress Bar** segmented by `System Prompt`, `Compacted Summary`, `Pinned Wiki / OCR`, `Active Turn History`, and `Free Headroom`.
- **Workspace Tabs**:
  1. **System & Summary**: Editable System Prompt + `Save`; Compacted Summary viewer/editor + last compaction info.
  2. **Pinned Artifacts (Wiki & OCR)**: List of pinned items (`wiki` | `ocr` | `custom`), token badge, inline edit/preview, `Unpin/Delete`, `+ Add Custom Context`.
  3. **Turn History**: Chronological turns (`user`/`assistant`/`tool`), token estimate, `in_window` badge, `Delete Turn`.

### 3.4 `/wiki` — Wiki Knowledge Base (`WikiKnowledgeView.vue`)
- **Left Pane (`42%`) — Document Library & Ingest**:
  - Controls: `+ Ingest Text / Markdown`, `Upload File (.md/.txt/.pdf)`, `Reindex Embeddings`.
  - Document table/cards: Title, Source badge (`manual`/`markdown`/`ocr`/`file`), Chunk count, Embedding model, created time, `Delete`.
- **Right Pane (`58%`) — Chunk Inspector & Hybrid Search Playground**:
  - **Tab 1 Hybrid Search Tester**: Query input, Mode (`Hybrid RRF` | `FTS5 BM25` | `Vector Cosine`), `Top K`, `Search` CTA. Each hit displays Document Title, Chunk `#`, `Pin to Session` CTA, and **Score Breakdown Strip** (`RRF`, `FTS5 BM25`, `Vector Cosine` with mini proportional bars) + snippet.
  - **Tab 2 Chunk Inspector**: Ordered chunks for selected document (`chunk_index`, `char_count`, `token_estimate`, `has_embedding`, pre-tokenized CJK/EN preview toggle).

### 3.5 `/ocr` — OCR Workbench (`OcrWorkbenchView.vue`)
- **Left Pane (`44%`) — Upload & Preview**:
  - Dropzone accepting `.png`, `.jpg`, `.jpeg`, `.webp`, `.pdf`.
  - Live Image Preview (`object-fit: contain` + zoom toggle) or PDF metadata card.
  - Controls: Engine Selector (`Active Default` | `rapidocr` | `vision_llm` | `http_custom` | `tesseract` | `mock`), Language hint (`ch,en`), `Extract Text` CTA.
- **Right Pane (`56%`) — Extracted Text & Downstream Actions**:
  - Summary Bar: Job ID, Engine badge, Mean Confidence `%`, Latency `ms`, Char count.
  - **1-Click Pipeline Actions**: `Send to Wiki` (`POST /api/ocr/jobs/{id}/to-wiki` with inline title/tags prompt), `Attach to Session Context` (`POST /api/ocr/jobs/{id}/to-context` with session selector), `Copy Text`.
  - View Toggle: `Extracted Text` (copyable/editable text view) | `Blocks & Confidence` (table of text blocks with page # and confidence pill: `>=90%` green, `70-89%` amber, `<70%` rose).
- **Bottom Strip — Recent OCR Jobs**: History strip to reload prior extractions.

### 3.6 `/tools-mcp` — MCP & Tool Hub (`ToolsMcpHubView.vue`)
- **Top Mode Tabs** (`Local @tool Catalog` | `MCP Servers`) synced with `?tab=tools|mcp`.
- **Tab A — Local `@tool` Catalog**:
  - Left List (`320px`): Searchable `@tool` catalog (`name`, `description`, parameter count).
  - Right Panel: `Form Runner` (auto-generated inputs from `input_schema` JSON Schema) | `Raw JSON` + `Schema Definition` viewer; `Invoke Tool` CTA + output JSON + latency badge.
- **Tab B — MCP Server Registry & Caller**:
  - Left List (`340px`): `+ Add MCP Server` modal (`name`, `transport`: `stdio` | `sse` | `streamable_http`; `command`/`args`/`env` or `url`/`headers`); server cards with status dot, `Connect`/`Disconnect`, `Edit`/`Delete`, and `Built-in Demo` badge.
  - Right Workspace: Sub-tabs `Tools (N)` | `Resources (M)`. Selecting an MCP tool opens the **Interactive MCP Call Tester** (schema form + raw JSON + `Call Tool` CTA + response JSON). Selecting a resource allows `Read Resource`.

### 3.7 `/monitoring` — Usage & Trace Monitor (`MonitoringView.vue`)
- **Top Control & LangSmith Status Banner**:
  - Filters: Time Range (`1h` | `24h` | `7d` | `All`), Run Type (`All` | `workflow` | `intent` | `llm` | `embedding` | `ocr` | `tool` | `mcp`), Provider/Model, Status (`All` | `ok` | `error`), `Refresh`.
  - **LangSmith Sync Status Card**: Displays `Remote Sync Active (<project>)` + external `Open LangSmith ↗` link, OR `Local SQLite Fallback (Remote disabled)` + link to `/settings`, OR `Sync Degraded (Local recording intact)` + error tooltip.
- **KPI Summary Row (5 Cards)**: `Total Tokens` (with Prompt/Completion split), `Total Calls`, `Avg Latency (ms)`, `P95 Latency (ms)`, `Error Rate (%)`.
- **Provider / Model Breakdown Table**: Provider, Model, Calls, Prompt/Completion/Total Tokens (with CSS share bar), Avg Latency, Errors.
- **Trace Explorer & Span Waterfall**:
  - Trace List (`trace_id`, root operation, status, total tokens, duration, timestamp, LangSmith sync icon; supports `?trace=<id>` deep-link).
  - Span Waterfall Inspector: Indented parent-child span tree (`Workflow` -> `Intent` -> `Wiki` -> `LLM` -> `Tool/MCP`) with relative CSS timing bars and clickable span detail (masked input/output JSON, tokens, `langsmith_url`).

### 3.8 `/settings` — Models & Providers Settings (`SettingsView.vue`)
- **Left Anchor Sub-Nav (`220px`)**: `1. LLM Profiles`, `2. Embedding Profiles`, `3. OCR Profiles`, `4. Intent Router`, `5. LangSmith Observability`.
- **Profile Sections (LLM, Embedding, OCR)**:
  - Saved profile cards (`Active` badge, provider type pill, model/endpoint summary, `Set Active`, `Test Connection`, `Edit`, `Delete`), `+ Add Profile`.
  - Form Fields:
    - **LLM**: `name`, `provider_type` (`openai_compat` | `ollama` | `mock`), `base_url`, `api_key` (masked; preserves stored key if left blank), `model`, `temperature`, `max_tokens`, `timeout_s`.
    - **Embedding**: `name`, `provider_type` (`openai_compat` | `ollama` | `local_deterministic`), `base_url`, `api_key`, `model`, `dimensions`.
    - **OCR**: `name`, `provider_type` (`rapidocr` | `vision_llm` | `http_custom` | `tesseract` | `mock`), `endpoint_url`, `api_key`, `model`, `languages`.
  - `Test Connection` button resolves inline to latency (`200 OK · 118ms`) or error detail.
- **Intent Router Config**: Strategy (`hybrid_rules_llm` | `rules_only` | `llm_only`), confidence threshold (`0.00–1.00`), fallback route, editable rules table + **Dry-Run Classifier** (`POST /api/intent/classify`).
- **LangSmith Observability**: `Enable Remote Tracing` toggle, read-only badge (`Local SQLite Recording: Always Enabled`), `API Key` (masked), `Endpoint` (`https://api.smith.langchain.com`), `Project Name` (`agent-hub`), `Test Connection`, `Save`.

---

## 4. Visual Design System & CSS Tokens

### 4.1 Design Tokens (`frontend/src/styles/tokens.css`)

```css
:root,
[data-theme="dark"] {
  --bg-canvas: #0b0f17;
  --bg-rail: #0e1420;
  --bg-surface: #121a28;
  --bg-elevated: #192336;
  --bg-inset: #090d14;
  --bg-hover: #1f2b42;

  --border-subtle: #1e293b;
  --border-default: #293548;
  --border-strong: #3b4b66;
  --border-focus: #6366f1;

  --text-primary: #f1f5f9;
  --text-secondary: #94a3b8;
  --text-muted: #64748b;
  --text-inverse: #0b0f17;

  --accent-primary: #6366f1;
  --accent-primary-hover: #818cf8;
  --accent-primary-soft: rgba(99, 102, 241, 0.16);

  --status-running: #38bdf8;
  --status-running-soft: rgba(56, 189, 248, 0.15);
  --status-success: #10b981;
  --status-success-soft: rgba(16, 185, 129, 0.15);
  --status-warning: #f59e0b;
  --status-warning-soft: rgba(245, 158, 11, 0.15);
  --status-error: #f43f5e;
  --status-error-soft: rgba(244, 63, 94, 0.15);

  --domain-intent: #a855f7;
  --domain-intent-soft: rgba(168, 85, 247, 0.16);
  --domain-wiki: #14b8a6;
  --domain-wiki-soft: rgba(20, 184, 166, 0.16);
  --domain-ocr: #f59e0b;
  --domain-ocr-soft: rgba(245, 158, 11, 0.16);
  --domain-tool: #3b82f6;
  --domain-tool-soft: rgba(59, 130, 246, 0.16);
  --domain-mcp: #06b6d4;
  --domain-mcp-soft: rgba(6, 182, 212, 0.16);
  --domain-langsmith: #10b981;
  --domain-langsmith-soft: rgba(16, 185, 129, 0.16);

  --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  --font-mono: "JetBrains Mono", "Cascadia Code", "Fira Code", Consolas, monospace;

  --text-xs: 0.75rem;
  --text-sm: 0.8125rem;
  --text-base: 0.875rem;
  --text-md: 1rem;
  --text-lg: 1.125rem;
  --text-xl: 1.375rem;

  --space-1: 4px;
  --space-2: 8px;
  --space-3: 12px;
  --space-4: 16px;
  --space-5: 20px;
  --space-6: 24px;
  --space-8: 32px;

  --radius-sm: 4px;
  --radius-md: 8px;
  --radius-lg: 12px;
  --radius-pill: 9999px;

  --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.28);
  --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.42);
  --focus-ring: 0 0 0 2px rgba(99, 102, 241, 0.45);
  --rail-width: 220px;
  --rail-collapsed-width: 64px;
  --topbar-height: 52px;
}

[data-theme="light"] {
  --bg-canvas: #f8fafc;
  --bg-rail: #ffffff;
  --bg-surface: #ffffff;
  --bg-elevated: #f1f5f9;
  --bg-inset: #e2e8f0;
  --bg-hover: #e2e8f0;
  --border-subtle: #e2e8f0;
  --border-default: #cbd5e1;
  --border-strong: #94a3b8;
  --border-focus: #4f46e5;
  --text-primary: #0f172a;
  --text-secondary: #475569;
  --text-muted: #64748b;
  --text-inverse: #ffffff;
  --accent-primary: #4f46e5;
  --accent-primary-hover: #4338ca;
  --accent-primary-soft: rgba(79, 70, 229, 0.12);
  --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.06);
  --shadow-md: 0 8px 24px rgba(15, 23, 42, 0.12);
  --focus-ring: 0 0 0 2px rgba(79, 70, 229, 0.35);
}
```

### 4.2 Typography & Numerical Discipline
- All metrics (tokens, `ms`, confidence `%`, RRF/BM25/Cosine scores) MUST use `font-variant-numeric: tabular-nums; font-family: var(--font-mono);`.
- IDs (`session_id`, `trace_id`, `run_id`, `chunk_id`), JSON payloads, and expressions MUST render in `--font-mono`.

---

## 5. Lightweight Vue 3.5 Component Architecture

```text
frontend/src/
├── main.ts / App.vue
├── router/index.ts              # 8 routes + '/' -> '/chat'
├── styles/{tokens,base,layout}.css
├── api/{client,sse,endpoints}.ts
├── stores/{system,chat,notifications}.ts
├── components/
│   ├── layout/{AppShell,AppRail,AppTopbar}.vue
│   ├── ui/                      # AhButton, AhBadge, AhCard, AhTabs, AhDrawer, AhModal,
│   │                            # AhInput, AhSelect, AhTextarea, AhSwitch, AhStatusDot,
│   │                            # AhEmptyState, AhJsonViewer, AhToastContainer, AhIcon
│   └── domain/                  # MarkdownView, SchemaForm, TokenBudgetBar
└── views/                       # 8 views matching Section 2.2
```

---

## 6. Interaction States Matrix (Loading, Empty, Error, Streaming)

| View | Loading | Empty | Error | Streaming / Async |
|---|---|---|---|---|
| `/chat` | Skeleton message bubbles | "Start a conversation or drop an image/PDF" + starter chips | Inline dismissible error banner + `Retry`; preserves composer text | Pulsing cursor, live Intent/Wiki/Tool trace chips, `Stop Generating` |
| `/workflows` | Skeleton list & canvas | "No workflows yet" + `Create` / `Load Sample` CTAs | Node validation banner + red node ring with error output | Live step state pills (`pending` -> `running` -> `completed`/`failed`) |
| `/context` | Skeleton token bar & turns | "Select or create a session" | Inline save/compaction alert preserving unsaved prompt edits | `Compacting...` spinner + animated token bar update |
| `/wiki` | Skeleton doc rows | "No documents in Wiki" + `Ingest Text` / `Go to OCR` | Inline ingest/search error banner with retry | Upload / chunking / embedding / `Reindex All` progress badge |
| `/ocr` | Image preview + overlay spinner | "Drop PNG, JPG, WEBP, or PDF" | Engine error banner + `Switch Engine` shortcut | `Extracting...` overlay; `Sending to Wiki...` / `Pinning...` spinners |
| `/tools-mcp` | Skeleton tool & server lists | "No tools" / "No MCP servers" + `Add Server` CTA | MCP failure banner with stderr/URL detail + `Reconnect` | `Connecting...` / `Executing...` button spinner + latency badge |
| `/monitoring` | Skeleton KPIs & trace rows | "No traces recorded yet" | API retry banner; LangSmith offline shows `Local Fallback` | Optional 10s auto-refresh + `?trace=<id>` deep-link highlight |
| `/settings` | Skeleton profile cards | "Using default fallback" + `Add Rule` | Inline card error preserving unsaved form inputs | `Testing...` spinner resolving to latency (`ms`) or diagnostic |

---

## 7. Deterministic `data-testid` Contract

- **Shell**: `app-shell`, `app-rail`, `rail-collapse-btn`, `app-topbar`, `nav-link-{chat|workflows|context|wiki|ocr|tools-mcp|monitoring|settings}`, `topbar-pill-{llm|embedding|ocr|langsmith}`, `topbar-health-indicator`, `topbar-health-popover`, `topbar-theme-toggle`
- **`/chat`**: `chat-new-session-btn`, `chat-session-list`, `chat-session-item-<id>`, `chat-session-delete-<id>`, `chat-route-mode-select`, `chat-drawer-toggle-btn`, `chat-right-drawer`, `chat-message-list`, `chat-message-user-<idx>`, `chat-message-assistant-<idx>`, `chat-trace-intent-<idx>`, `chat-trace-wiki-<idx>`, `chat-trace-tool-<idx>`, `chat-trace-link-<idx>`, `chat-ocr-dropzone`, `chat-ocr-file-input`, `chat-attachment-chip-<idx>`, `chat-input`, `chat-send-btn`, `chat-stop-btn`
- **`/workflows`**: `wf-new-btn`, `wf-list`, `wf-item-<id>`, `wf-delete-<id>`, `wf-name-input`, `wf-save-btn`, `wf-mode-visual-btn`, `wf-mode-json-btn`, `wf-add-node-select`, `wf-canvas`, `wf-node-card-<nodeId>`, `wf-json-editor`, `wf-inspector-panel`, `wf-run-input`, `wf-run-btn`, `wf-run-step-<nodeId>`, `wf-run-status`
- **`/context`**: `ctx-session-select`, `ctx-session-item-<id>`, `ctx-token-bar`, `ctx-token-used`, `ctx-compact-btn`, `ctx-system-prompt-input`, `ctx-save-system-btn`, `ctx-pin-add-btn`, `ctx-pinned-list`, `ctx-pinned-item-<id>`, `ctx-unpin-<id>`, `ctx-turn-list`, `ctx-turn-item-<idx>`, `ctx-turn-delete-<idx>`
- **`/wiki`**: `wiki-ingest-open-btn`, `wiki-ingest-title-input`, `wiki-ingest-content-input`, `wiki-ingest-file-input`, `wiki-ingest-submit-btn`, `wiki-reindex-btn`, `wiki-doc-list`, `wiki-doc-item-<id>`, `wiki-doc-delete-<id>`, `wiki-tab-search`, `wiki-tab-chunks`, `wiki-chunk-list`, `wiki-search-input`, `wiki-search-mode-select`, `wiki-search-btn`, `wiki-search-results`, `wiki-search-hit-<idx>`, `wiki-hit-pin-<idx>`
- **`/ocr`**: `ocr-dropzone`, `ocr-file-input`, `ocr-preview`, `ocr-engine-select`, `ocr-lang-input`, `ocr-extract-btn`, `ocr-result-text`, `ocr-view-text-btn`, `ocr-view-blocks-btn`, `ocr-blocks-table`, `ocr-send-wiki-btn`, `ocr-send-wiki-confirm-btn`, `ocr-attach-context-btn`, `ocr-attach-session-select`, `ocr-jobs-list`
- **`/tools-mcp`**: `hub-tab-tools`, `hub-tab-mcp`, `tool-list`, `tool-item-<name>`, `tool-runner-json-input`, `tool-invoke-btn`, `tool-output`, `mcp-add-server-btn`, `mcp-server-form`, `mcp-server-save-btn`, `mcp-server-list`, `mcp-server-item-<id>`, `mcp-connect-btn-<id>`, `mcp-delete-btn-<id>`, `mcp-discovered-tools`, `mcp-tool-item-<name>`, `mcp-call-btn`, `mcp-call-output`, `mcp-discovered-resources`
- **`/monitoring`**: `mon-filter-range`, `mon-filter-type`, `mon-filter-status`, `mon-refresh-btn`, `mon-langsmith-badge`, `mon-langsmith-external-link`, `mon-kpi-tokens`, `mon-kpi-calls`, `mon-kpi-avg-latency`, `mon-kpi-p95-latency`, `mon-kpi-error-rate`, `mon-model-breakdown-table`, `mon-trace-list`, `mon-trace-row-<id>`, `mon-waterfall`, `mon-span-detail`
- **`/settings`**: `settings-nav-{llm|embedding|ocr|intent|langsmith}`, `settings-add-{llm|embedding|ocr}-btn`, `settings-profile-card-<id>`, `settings-profile-activate-<id>`, `settings-profile-test-<id>`, `settings-profile-test-result-<id>`, `settings-profile-save-btn`, `settings-intent-threshold-input`, `settings-intent-save-btn`, `settings-intent-dryrun-input`, `settings-intent-dryrun-btn`, `settings-intent-dryrun-result`, `settings-langsmith-enabled-toggle`, `settings-langsmith-apikey-input`, `settings-langsmith-endpoint-input`, `settings-langsmith-project-input`, `settings-langsmith-test-btn`, `settings-langsmith-save-btn`

---

## 8. Responsive Behavior & Zero Horizontal Overflow Invariants

1. **Desktop Primary (`>=1280px`)**: Left Rail expanded (`220px`); Topbar shows all 4 profile pills inline; multi-pane splits active (`chat` 3-pane, `workflows` 3-pane + inspector, `wiki`/`ocr`/`tools-mcp` 2-pane).
2. **Compact Desktop (`1024px–1279px`)**: Left Rail auto-collapses to `64px`; Chat Right Drawer converts to overlay slide-over so message stream stays `>=480px`.
3. **Narrow / Tablet (`<1024px`, tested down to `768px` & `390px`)**: Left Rail moves to an off-canvas Topbar drawer; Topbar pills live inside a contained `overflow-x: auto` strip; all multi-column grids collapse to `grid-template-columns: 1fr`.
4. **Zero Overflow Discipline**: Every flex/grid child enforces `min-width: 0`; long IDs/URLs use `overflow-wrap: anywhere`; JSON blocks and data tables wrap inside `overflow-x: auto; max-width: 100%`; `html, body, #app` enforce `max-width: 100%; overflow-x: hidden;`.
