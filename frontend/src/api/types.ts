// ============================================================================
// 1. Uniform Error Envelope
// ============================================================================

export interface ApiErrorDetail {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

// ============================================================================
// 2. Health & System Capabilities
// ============================================================================

export type HealthStatus = 'ok' | 'degraded';
export type VectorBackend = 'sqlite_vec' | 'numpy';
export type LangSmithSyncState = 'local_only' | 'synced' | 'degraded';

export interface HealthResponse {
  status: HealthStatus;
  db_ok: boolean;
  fts5_ok: boolean;
  vector_backend: VectorBackend | string;
  version: string;
}

export interface ActiveProviderSummary {
  id: string;
  name: string;
  provider_type: string;
  model: string;
}

export interface LangSmithStatusResponse {
  enabled: boolean;
  configured: boolean;
  status: LangSmithSyncState;
  project: string;
  endpoint: string;
  local_recording: boolean;
  last_error: string | null;
  last_checked_at: string | null;
}

export interface SystemCapabilitiesResponse {
  python_version: string;
  sqlite_version: string;
  fts5_ok: boolean;
  vector_backend: VectorBackend | string;
  ocr_engines: string[];
  mcp_connected_count: number;
  active_providers: {
    llm: ActiveProviderSummary | null;
    embedding: ActiveProviderSummary | null;
    ocr: ActiveProviderSummary | null;
    rerank?: ActiveProviderSummary | null;
  };
  langsmith_status: LangSmithStatusResponse;
}

// ============================================================================
// 3. Providers & LangSmith Configuration
// ============================================================================

export type ProviderCategory = 'llm' | 'embedding' | 'ocr' | 'rerank';
export type LlmProviderType = 'openai_compat' | 'ollama' | 'mock';
export type EmbeddingProviderType = 'openai_compat' | 'ollama' | 'local_deterministic';
export type OcrProviderType =
  | 'rapidocr'
  | 'pypdf'
  | 'vision_llm'
  | 'http_custom'
  | 'tesseract'
  | 'mock';
export type RerankProviderType =
  | 'cohere_compat'
  | 'jina_compat'
  | 'bge_http'
  | 'http_custom'
  | 'local_lexical';

export interface ProviderProfile {
  id: string;
  category: ProviderCategory;
  name: string;
  provider_type: string;
  base_url: string;
  endpoint_url: string;
  api_key: string;
  model: string;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  dimensions: number;
  languages: string;
  extra: Record<string, unknown>;
  is_active: boolean;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderProfilePayload {
  id: string;
  name: string;
  provider_type: string;
  base_url?: string;
  endpoint_url?: string;
  api_key?: string | null;
  model?: string;
  temperature?: number;
  max_tokens?: number;
  timeout_s?: number;
  dimensions?: number;
  languages?: string;
  extra?: Record<string, unknown>;
  is_default?: boolean;
}

export interface ActiveProvidersSelection {
  llm_id: string | null;
  embedding_id: string | null;
  ocr_id: string | null;
  rerank_id?: string | null;
}

export interface ProvidersConfigResponse {
  llm_profiles: ProviderProfile[];
  embedding_profiles: ProviderProfile[];
  ocr_profiles: ProviderProfile[];
  rerank_profiles?: ProviderProfile[];
  active: ActiveProvidersSelection;
}

export interface ProvidersConfigUpdateRequest {
  llm_profiles?: ProviderProfilePayload[];
  embedding_profiles?: ProviderProfilePayload[];
  ocr_profiles?: ProviderProfilePayload[];
  rerank_profiles?: ProviderProfilePayload[];
  active?: Partial<ActiveProvidersSelection> | null;
}

export interface ProviderDeleteResponse {
  deleted: boolean;
  id: string;
}

export interface ProviderTestRequest {
  category: ProviderCategory;
  profile_id?: string | null;
  profile_payload?: Partial<ProviderProfilePayload> | null;
}

export interface ProviderTestResponse {
  healthy: boolean;
  latency_ms: number;
  message: string;
  model: string;
}

export interface LangSmithConfigResponse {
  enabled: boolean;
  api_key: string;
  endpoint: string;
  project: string;
  local_recording: boolean;
  last_status: LangSmithSyncState;
  last_error: string | null;
  last_checked_at: string | null;
  updated_at: string;
}

export interface LangSmithConfigUpdateRequest {
  enabled?: boolean;
  api_key?: string | null;
  endpoint?: string;
  project?: string;
  local_recording?: boolean;
}

export interface LangSmithTestRequest {
  api_key?: string | null;
  endpoint?: string;
  project?: string;
}

export interface LangSmithTestResponse {
  healthy: boolean;
  status: LangSmithSyncState;
  latency_ms: number;
  message: string;
}

// ============================================================================
// 4. OCR Pipeline & Bridges
// ============================================================================

export interface OcrBlock {
  text: string;
  confidence: number;
  page: number;
}

export interface OcrExtractResponse {
  id: string;
  filename: string;
  engine: string;
  text: string;
  blocks: OcrBlock[];
  mean_confidence: number;
  char_count: number;
  latency_ms: number;
  created_at: string;
}

export interface OcrJob extends OcrExtractResponse {
  extracted_text?: string;
  mime_type?: string;
  file_size_bytes?: number;
  file_sha256?: string;
  file_path?: string;
  languages?: string;
  status?: 'completed' | 'failed';
  error_message?: string | null;
  session_id?: string | null;
  trace_id?: string | null;
}

export interface OcrJobsListResponse {
  jobs: OcrJob[];
}

export interface OcrToWikiRequest {
  title?: string | null;
  tags?: string[];
}

export interface OcrToWikiResponse {
  document_id: string;
  chunk_count: number;
}

export interface OcrToContextRequest {
  session_id: string;
  label?: string;
}

export interface OcrToContextResponse {
  attachment_id: string;
  session_id: string;
  token_estimate: number;
}

// ============================================================================
// 5. Wiki Knowledge Base
// ============================================================================

export type WikiSourceType = 'manual' | 'markdown' | 'text' | 'ocr' | 'file';
export type WikiSearchMode = 'hybrid' | 'fts' | 'vector';

export interface WikiDocument {
  id: string;
  document_id?: string;
  title: string;
  source_type: WikiSourceType;
  source_ref?: string | null;
  tags: string[];
  content_hash?: string;
  chunk_count: number;
  embedding_model: string;
  embedding_dim: number;
  char_count?: number;
  created_at: string;
  updated_at?: string;
}

export interface WikiDocumentsListResponse {
  documents: WikiDocument[];
}

export interface WikiChunk {
  id: string;
  document_id: string;
  chunk_index: number;
  content: string;
  tokenized_content?: string;
  char_count: number;
  token_estimate: number;
  has_embedding?: boolean;
  embedding_model?: string;
  embedding_dim?: number;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface WikiDocumentChunksResponse {
  chunks: WikiChunk[];
}

export interface WikiIngestTextRequest {
  title: string;
  content: string;
  source_type?: WikiSourceType;
  tags?: string[];
  chunk_size?: number;
  chunk_overlap?: number;
}

export interface WikiDeleteResponse {
  deleted: boolean;
  id: string;
}

export interface WikiSearchRequest {
  query: string;
  mode: WikiSearchMode;
  top_k?: number;
  tags?: string[] | null;
  source_types?: WikiSourceType[] | null;
  document_ids?: string[] | null;
  fts_weight?: number | null;
  vector_weight?: number | null;
  alpha?: number | null;
  use_query_rewrite?: boolean;
  rewrite_profile_id?: string | null;
  session_id?: string | null;
  use_rerank?: boolean;
  rerank_top_n?: number | null;
  rerank_profile_id?: string | null;
}

export interface WikiSearchHitMetadata {
  source_type?: WikiSourceType | string;
  source_ref?: string | null;
  tags?: string[];
  chunk_index?: number;
  heading?: string | null;
  page?: number | null;
  [key: string]: unknown;
}

export interface WikiSearchHit {
  chunk_id: string;
  document_id: string;
  title: string;
  content: string;
  fts_score: number;
  vector_score: number;
  rrf_score: number;
  rerank_score?: number | null;
  metadata: WikiSearchHitMetadata;
}

export interface WikiSearchResponse {
  hits: WikiSearchHit[];
  rewritten_queries?: string[];
  rerank_profile_id?: string | null;
  rerank_provider?: string | null;
  rerank_model?: string | null;
  weights?: { fts_weight: number; vector_weight: number } | null;
  applied_filters?: {
    tags?: string[] | null;
    source_types?: string[] | null;
    document_ids?: string[] | null;
  } | null;
}

export interface WikiReindexResponse {
  reindexed_documents: number;
  reindexed_chunks: number;
  embedding_model: string;
}

// ============================================================================
// 6. Context & Sessions
// ============================================================================

export type ChatRouteMode = 'auto' | 'chat' | 'wiki_qa' | 'workflow';
export type MessageRole = 'system' | 'user' | 'assistant' | 'tool';
export type AttachmentSourceType = 'wiki' | 'ocr' | 'custom' | 'file';

export interface TokenBudget {
  max_tokens: number;
  system_tokens: number;
  summary_tokens: number;
  pinned_tokens: number;
  history_tokens: number;
  total_used: number;
}

export interface SessionSummary {
  id: string;
  title: string;
  default_mode: ChatRouteMode;
  default_workflow_id?: string | null;
  max_tokens: number;
  compaction_count: number;
  last_compacted_at?: string | null;
  message_count?: number;
  system_prompt?: string;
  summary?: string;
  metadata?: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface SessionsListResponse {
  sessions: SessionSummary[];
}

export interface CreateSessionRequest {
  title?: string;
  default_mode?: ChatRouteMode;
  default_workflow_id?: string | null;
  system_prompt?: string;
  max_tokens?: number;
}

export interface ContextAttachment {
  id: string;
  session_id: string;
  source_type: AttachmentSourceType;
  source_id?: string | null;
  title: string;
  content: string;
  token_estimate: number;
  is_pinned: boolean;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export interface UsageSummary {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms?: number;
}

export interface IntentClassification {
  intent: string;
  confidence: number;
  method: string;
  target_workflow_id: string | null;
  target_tools: string[];
  reasoning: string;
}

export interface ToolCallRecord {
  kind?: 'tool' | 'mcp';
  server_id?: string;
  name?: string;
  tool?: string;
  arguments: Record<string, unknown>;
  result?: unknown;
  latency_ms?: number;
  status?: string;
  is_error?: boolean;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: MessageRole;
  content: string;
  token_estimate: number;
  is_compacted?: boolean;
  in_window?: boolean;
  intent?: IntentClassification | null;
  wiki_hits?: WikiSearchHit[] | null;
  rewritten_queries?: string[] | null;
  llm_profile_id?: string | null;
  model?: string | null;
  tool_calls?: ToolCallRecord[] | null;
  workflow_run_id?: string | null;
  trace_id?: string | null;
  usage?: UsageSummary | null;
  created_at: string;
}

export interface SessionContextResponse {
  session: SessionSummary;
  budget: TokenBudget;
  system_prompt: string;
  summary: string;
  attachments: ContextAttachment[];
  messages: ChatMessage[];
}

export interface UpdateSessionContextRequest {
  title?: string;
  system_prompt?: string;
  max_tokens?: number;
  summary?: string;
}

export interface CreateAttachmentRequest {
  source_type: AttachmentSourceType;
  title: string;
  content: string;
  source_id?: string;
  is_pinned?: boolean;
  metadata?: Record<string, unknown>;
}

export interface AppendMessageRequest {
  role: MessageRole;
  content: string;
}

export interface CompactSessionResponse {
  compacted_turns: number;
  summary: string;
  budget: TokenBudget;
}

// ============================================================================
// 7. Tools & MCP
// ============================================================================

export interface NativeToolDefinition {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

export interface ToolsListResponse {
  tools: NativeToolDefinition[];
}

export interface ToolInvokeRequest {
  arguments: Record<string, unknown>;
}

export interface ToolInvokeResponse {
  tool: string;
  result: unknown;
  latency_ms: number;
  status: string;
}

export type McpTransport = 'stdio' | 'sse' | 'streamable_http';
export type McpServerStatus = 'connected' | 'disconnected' | 'error';

export interface McpServer {
  id: string;
  name: string;
  transport: McpTransport;
  command?: string | null;
  args?: string[];
  env?: Record<string, string>;
  url?: string | null;
  headers?: Record<string, string>;
  is_builtin_demo: boolean;
  enabled: boolean;
  status?: McpServerStatus;
  last_status: McpServerStatus;
  last_error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface McpServersListResponse {
  servers: McpServer[];
}

export interface McpServerUpsertRequest {
  id?: string | null;
  name: string;
  transport: McpTransport;
  command?: string | null;
  args?: string[];
  env?: Record<string, string>;
  url?: string | null;
  headers?: Record<string, string>;
  enabled?: boolean;
}

export interface McpToolDefinition {
  name: string;
  description?: string | null;
  input_schema: Record<string, unknown>;
}

export interface McpToolsListResponse {
  tools: McpToolDefinition[];
}

export interface McpResourceDefinition {
  uri: string;
  name?: string | null;
  description?: string | null;
  mime_type?: string | null;
}

export interface McpResourcesListResponse {
  resources: McpResourceDefinition[];
}

export interface McpCallRequest {
  tool_name: string;
  arguments: Record<string, unknown>;
}

export interface McpCallResponse {
  result: unknown;
  latency_ms: number;
  is_error: boolean;
}

export interface McpReadResourceRequest {
  uri: string;
}

export interface McpReadResourceResponse {
  uri: string;
  contents: unknown;
  mime_type?: string | null;
}

// ============================================================================
// 8. Intent Router
// ============================================================================

export type IntentMatchType = 'keyword' | 'regex' | 'config';
export type IntentStrategy = 'hybrid_rules_llm' | 'rules_only' | 'llm_only';

export interface IntentRule {
  id: string;
  name: string;
  intent: string;
  pattern: string;
  match_type: IntentMatchType;
  priority: number;
  confidence: number;
  target_workflow_id?: string | null;
  target_tools: string[];
  enabled: boolean;
  description?: string;
}

export interface IntentRulesConfig {
  strategy?: IntentStrategy;
  confidence_threshold?: number;
  fallback_route?: string;
  rules: IntentRule[];
}

export interface IntentRulesUpdateRequest {
  strategy?: IntentStrategy | null;
  confidence_threshold?: number | null;
  fallback_route?: string | null;
  rules?: IntentRule[] | null;
}

export interface IntentClassifyRequest {
  text: string;
  session_id?: string;
}

// ============================================================================
// 9. Workflows & Runs
// ============================================================================

export type WorkflowNodeType =
  | 'intent'
  | 'llm'
  | 'wiki'
  | 'ocr'
  | 'tool'
  | 'mcp'
  | 'condition'
  | 'output';

export interface WorkflowNode {
  id: string;
  name: string;
  type: WorkflowNodeType;
  config: Record<string, unknown>;
  output_key?: string | null;
  next?: string[];
  branches?: {
    true?: string[];
    false?: string[];
  };
  position?: {
    x: number;
    y: number;
  };
}

export interface WorkflowEdge {
  source?: string;
  target?: string;
  from?: string;
  to?: string;
  condition?: 'true' | 'false' | string | null;
}

export interface WorkflowDefinition {
  nodes: WorkflowNode[];
  edges?: WorkflowEdge[];
  entry_node_id?: string;
}

export type WorkflowRunStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type WorkflowStepStatus =
  | 'pending'
  | 'running'
  | 'completed'
  | 'failed'
  | 'skipped';

export interface Workflow {
  id: string;
  name: string;
  description: string;
  definition: WorkflowDefinition;
  is_template: boolean;
  version: number;
  last_run_status: WorkflowRunStatus | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowsListResponse {
  workflows: Workflow[];
}

export interface WorkflowUpsertRequest {
  name: string;
  description?: string;
  definition: WorkflowDefinition;
  is_template?: boolean;
}

export interface WorkflowRunRequest {
  input: unknown;
  session_id?: string;
  async_run?: boolean;
}

export interface WorkflowStepLog {
  id?: string;
  step_index: number;
  node_id: string;
  node_name: string;
  node_type: WorkflowNodeType;
  status: WorkflowStepStatus;
  input?: unknown;
  output?: unknown;
  error_message?: string | null;
  attempt?: number;
  started_at?: string | null;
  finished_at?: string | null;
  latency_ms?: number | null;
}

export interface WorkflowRunResponse {
  run_id: string;
  workflow_id?: string;
  session_id?: string | null;
  status: WorkflowRunStatus;
  step_logs: WorkflowStepLog[];
  final_output: unknown;
  error_message?: string | null;
  trace_id: string | null;
  started_at?: string;
  finished_at?: string | null;
  latency_ms?: number | null;
}

// ============================================================================
// 10. Chat, Pipeline & SSE Payloads
// ============================================================================

export interface ChatSendRequest {
  session_id?: string;
  message: string;
  mode?: ChatRouteMode;
  workflow_id?: string;
  attachment_ids?: string[];
  llm_profile_id?: string | null;
  use_query_rewrite?: boolean;
  rewrite_profile_id?: string | null;
  use_rerank?: boolean;
  rerank_profile_id?: string | null;
  fts_weight?: number | null;
  vector_weight?: number | null;
  wiki_tags?: string[] | null;
}

export interface ChatSendResponse {
  session_id: string;
  message_id: string;
  answer: string;
  intent: IntentClassification | null;
  wiki_hits: WikiSearchHit[];
  rewritten_queries?: string[];
  llm_profile_id?: string | null;
  model?: string | null;
  tool_calls: ToolCallRecord[];
  mcp_calls: ToolCallRecord[];
  workflow_run_id: string | null;
  usage: UsageSummary | null;
  trace_id: string | null;
}

export interface PipelineE2ERequest {
  text?: string;
  ocr_text?: string;
  ocr_job_id?: string;
  wiki_title?: string;
  message?: string;
  query?: string;
  session_id?: string;
  workflow_id?: string;
  ingest_to_wiki?: boolean;
  llm_profile_id?: string | null;
  use_query_rewrite?: boolean;
  rewrite_profile_id?: string | null;
  use_rerank?: boolean;
  rerank_profile_id?: string | null;
  fts_weight?: number | null;
  vector_weight?: number | null;
}

export interface PipelineE2EResponse {
  session_id: string;
  ocr_job_id?: string | null;
  wiki_document_id?: string | null;
  intent: IntentClassification | null;
  wiki_hits?: WikiSearchHit[];
  tool_calls?: ToolCallRecord[];
  mcp_calls?: ToolCallRecord[];
  workflow_run_id: string | null;
  answer: string;
  usage: UsageSummary | null;
  trace_id: string | null;
}

export interface ChatSseEventMap {
  session: { session_id: string; title?: string; is_new?: boolean };
  intent: IntentClassification;
  context: { budget?: TokenBudget; attached_count?: number; session_id?: string };
  query_rewrite: { queries: string[]; query?: string };
  wiki_hits: {
    hits: WikiSearchHit[];
    rewritten_queries?: string[];
    rerank_profile_id?: string | null;
    rerank_provider?: string | null;
    rerank_model?: string | null;
  };
  tool_start: { kind?: 'tool' | 'mcp'; server_id?: string; name: string; arguments?: Record<string, unknown> };
  tool_end: { kind?: 'tool' | 'mcp'; server_id?: string; name: string; result?: unknown; latency_ms?: number; status?: string; is_error?: boolean };
  token: { delta?: string; content?: string; text?: string };
  usage: UsageSummary & { trace_id?: string | null };
  done: {
    session_id?: string;
    message_id?: string;
    answer?: string;
    workflow_run_id?: string | null;
    trace_id?: string | null;
    usage?: UsageSummary | null;
  };
  error: { code?: string; message: string; details?: Record<string, unknown> };
}

export interface WorkflowSseEventMap {
  status: { run_id: string; status: WorkflowRunStatus; trace_id?: string | null };
  step_start: { step_index?: number; node_id: string; node_name?: string; node_type?: WorkflowNodeType; input?: unknown };
  step_end: WorkflowStepLog;
  step_update: WorkflowStepLog;
  token: { node_id?: string; delta?: string; content?: string };
  done: WorkflowRunResponse;
  error: { code?: string; message: string; node_id?: string; details?: Record<string, unknown> };
}

// ============================================================================
// 11. Monitoring & Observability
// ============================================================================

export type MonitoringRange = '1h' | '24h' | '7d' | 'all';

export interface MonitoringFilterParams {
  range?: MonitoringRange;
  run_type?: string;
  status?: 'ok' | 'error' | string;
  model?: string;
  provider?: string;
  limit?: number;
  offset?: number;
}

export interface MonitoringModelBreakdown {
  provider: string;
  model: string;
  run_type: string;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  avg_latency_ms: number;
  error_count: number;
}

export interface MonitoringSummaryResponse {
  range: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_calls: number;
  avg_latency_ms: number;
  p95_latency_ms: number;
  error_rate: number;
  by_model: MonitoringModelBreakdown[];
}

export interface TraceSpan {
  id: string;
  trace_id: string;
  parent_run_id: string | null;
  name: string;
  run_type: string;
  status: 'running' | 'ok' | 'error';
  provider: string | null;
  model: string | null;
  session_id: string | null;
  workflow_run_id: string | null;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  error_message: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
  langsmith_sync_status: 'disabled' | 'synced' | 'degraded' | 'pending';
  langsmith_run_id: string | null;
  langsmith_url: string | null;
  langsmith_error: string | null;
  metadata: Record<string, unknown>;
  started_at: string;
  ended_at: string | null;
}

export interface TraceSummary extends TraceSpan {
  span_count: number;
}

export interface TracesListResponse {
  traces: TraceSummary[];
}

export interface TraceDetailResponse {
  trace_id: string;
  root_run: TraceSpan;
  spans: TraceSpan[];
  langsmith_sync: {
    status: string;
    run_id: string | null;
    url: string | null;
    error: string | null;
  };
}
