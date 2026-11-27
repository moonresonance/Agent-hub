import { del, get, patch, post, put, upload } from './client';
import { streamChat, streamWorkflowRun } from './sse';
import type {
  AppendMessageRequest,
  ChatMessage,
  ChatSendRequest,
  ChatSendResponse,
  CompactSessionResponse,
  ContextAttachment,
  CreateAttachmentRequest,
  CreateSessionRequest,
  HealthResponse,
  IntentClassification,
  IntentClassifyRequest,
  IntentRulesConfig,
  IntentRulesUpdateRequest,
  LangSmithConfigResponse,
  LangSmithConfigUpdateRequest,
  LangSmithStatusResponse,
  LangSmithTestRequest,
  LangSmithTestResponse,
  McpCallRequest,
  McpCallResponse,
  McpReadResourceRequest,
  McpReadResourceResponse,
  McpResourceDefinition,
  McpResourcesListResponse,
  McpServer,
  McpServerUpsertRequest,
  McpServersListResponse,
  McpToolDefinition,
  McpToolsListResponse,
  MonitoringFilterParams,
  MonitoringSummaryResponse,
  NativeToolDefinition,
  OcrExtractResponse,
  OcrJob,
  OcrJobsListResponse,
  OcrToContextRequest,
  OcrToContextResponse,
  OcrToWikiRequest,
  OcrToWikiResponse,
  PipelineE2ERequest,
  PipelineE2EResponse,
  ProviderDeleteResponse,
  ProviderTestRequest,
  ProviderTestResponse,
  ProvidersConfigResponse,
  ProvidersConfigUpdateRequest,
  SessionContextResponse,
  SessionSummary,
  SessionsListResponse,
  SystemCapabilitiesResponse,
  ToolInvokeResponse,
  ToolsListResponse,
  TraceDetailResponse,
  TracesListResponse,
  UpdateSessionContextRequest,
  WikiChunk,
  WikiDeleteResponse,
  WikiDocument,
  WikiDocumentChunksResponse,
  WikiDocumentsListResponse,
  WikiIngestTextRequest,
  WikiReindexResponse,
  WikiSearchRequest,
  WikiSearchResponse,
  Workflow,
  WorkflowRunRequest,
  WorkflowRunResponse,
  WorkflowUpsertRequest,
  WorkflowsListResponse,
} from './types';

function unwrapList<T>(res: T[] | object, key: string): T[] {
  if (Array.isArray(res)) {
    return res;
  }
  const value = (res as Record<string, unknown>)?.[key];
  return Array.isArray(value) ? (value as T[]) : [];
}

export const healthApi = {
  getHealth(): Promise<HealthResponse> {
    return get<HealthResponse>('/health');
  },
  getCapabilities(): Promise<SystemCapabilitiesResponse> {
    return get<SystemCapabilitiesResponse>('/system/capabilities');
  },
};

export const configApi = {
  getProviders(): Promise<ProvidersConfigResponse> {
    return get<ProvidersConfigResponse>('/config/providers');
  },
  updateProviders(
    payload: ProvidersConfigUpdateRequest,
  ): Promise<ProvidersConfigResponse> {
    return put<ProvidersConfigResponse>('/config/providers', payload);
  },
  deleteProviderProfile(profileId: string): Promise<ProviderDeleteResponse> {
    return del<ProviderDeleteResponse>(
      `/config/providers/${encodeURIComponent(profileId)}`,
    );
  },
  testProvider(payload: ProviderTestRequest): Promise<ProviderTestResponse> {
    return post<ProviderTestResponse>('/config/providers/test', payload);
  },
  getLangSmith(): Promise<LangSmithConfigResponse> {
    return get<LangSmithConfigResponse>('/config/langsmith');
  },
  updateLangSmith(
    payload: LangSmithConfigUpdateRequest,
  ): Promise<LangSmithConfigResponse> {
    return put<LangSmithConfigResponse>('/config/langsmith', payload);
  },
  testLangSmith(
    payload?: LangSmithTestRequest,
  ): Promise<LangSmithTestResponse> {
    return post<LangSmithTestResponse>('/config/langsmith/test', payload);
  },
};

export const ocrApi = {
  extract(
    file: File | Blob,
    opts?: { engine?: string; languages?: string; session_id?: string },
  ): Promise<OcrExtractResponse> {
    const formData = new FormData();
    formData.append('file', file);
    if (opts?.engine) formData.append('engine', opts.engine);
    if (opts?.languages) formData.append('languages', opts.languages);
    if (opts?.session_id) formData.append('session_id', opts.session_id);
    return upload<OcrExtractResponse>('/ocr/extract', formData);
  },
  async listJobs(params?: { limit?: number; offset?: number }): Promise<OcrJob[]> {
    const res = await get<OcrJobsListResponse | OcrJob[]>('/ocr/jobs', params);
    return unwrapList<OcrJob>(res, 'jobs');
  },
  getJob(id: string): Promise<OcrJob> {
    return get<OcrJob>(`/ocr/jobs/${encodeURIComponent(id)}`);
  },
  toWiki(id: string, payload: OcrToWikiRequest = {}): Promise<OcrToWikiResponse> {
    return post<OcrToWikiResponse>(
      `/ocr/jobs/${encodeURIComponent(id)}/to-wiki`,
      payload,
    );
  },
  toContext(
    id: string,
    payload: OcrToContextRequest,
  ): Promise<OcrToContextResponse> {
    return post<OcrToContextResponse>(
      `/ocr/jobs/${encodeURIComponent(id)}/to-context`,
      payload,
    );
  },
};

export const wikiApi = {
  async listDocuments(): Promise<WikiDocument[]> {
    const res = await get<WikiDocumentsListResponse | WikiDocument[]>(
      '/wiki/documents',
    );
    return unwrapList<WikiDocument>(res, 'documents');
  },
  ingestText(payload: WikiIngestTextRequest): Promise<WikiDocument> {
    return post<WikiDocument>('/wiki/ingest/text', payload);
  },
  ingestFile(
    file: File | Blob,
    opts?: { title?: string; tags?: string[] },
  ): Promise<WikiDocument> {
    const formData = new FormData();
    formData.append('file', file);
    if (opts?.title) formData.append('title', opts.title);
    if (opts?.tags?.length) formData.append('tags', JSON.stringify(opts.tags));
    return upload<WikiDocument>('/wiki/ingest/file', formData);
  },
  deleteDocument(id: string): Promise<WikiDeleteResponse | void> {
    return del<WikiDeleteResponse | void>(
      `/wiki/documents/${encodeURIComponent(id)}`,
    );
  },
  async getDocumentChunks(id: string): Promise<WikiChunk[]> {
    const res = await get<WikiDocumentChunksResponse | WikiChunk[]>(
      `/wiki/documents/${encodeURIComponent(id)}/chunks`,
    );
    return unwrapList<WikiChunk>(res, 'chunks');
  },
  search(payload: WikiSearchRequest): Promise<WikiSearchResponse> {
    return post<WikiSearchResponse>('/wiki/search', payload);
  },
  reindex(): Promise<WikiReindexResponse> {
    return post<WikiReindexResponse>('/wiki/reindex');
  },
};

export const sessionsApi = {
  async list(): Promise<SessionSummary[]> {
    const res = await get<SessionsListResponse | SessionSummary[]>('/sessions');
    return unwrapList<SessionSummary>(res, 'sessions');
  },
  create(payload: CreateSessionRequest = {}): Promise<SessionSummary> {
    return post<SessionSummary>('/sessions', payload);
  },
  get(id: string): Promise<SessionSummary> {
    return get<SessionSummary>(`/sessions/${encodeURIComponent(id)}`);
  },
  remove(id: string): Promise<void> {
    return del<void>(`/sessions/${encodeURIComponent(id)}`);
  },
  getContext(id: string): Promise<SessionContextResponse> {
    return get<SessionContextResponse>(
      `/sessions/${encodeURIComponent(id)}/context`,
    );
  },
  updateContext(
    id: string,
    payload: UpdateSessionContextRequest,
  ): Promise<SessionContextResponse> {
    return put<SessionContextResponse>(
      `/sessions/${encodeURIComponent(id)}/context`,
      payload,
    );
  },
  addAttachment(
    id: string,
    payload: CreateAttachmentRequest,
  ): Promise<ContextAttachment> {
    return post<ContextAttachment>(
      `/sessions/${encodeURIComponent(id)}/attachments`,
      payload,
    );
  },
  toggleAttachmentPin(
    id: string,
    attId: string,
    isPinned = true,
  ): Promise<ContextAttachment> {
    return patch<ContextAttachment>(
      `/sessions/${encodeURIComponent(id)}/attachments/${encodeURIComponent(attId)}`,
      { is_pinned: isPinned },
    );
  },
  deleteAttachment(id: string, attId: string): Promise<void> {
    return del<void>(
      `/sessions/${encodeURIComponent(id)}/attachments/${encodeURIComponent(attId)}`,
    );
  },
  appendMessage(
    id: string,
    payload: AppendMessageRequest,
  ): Promise<ChatMessage> {
    return post<ChatMessage>(
      `/sessions/${encodeURIComponent(id)}/messages`,
      payload,
    );
  },
  deleteMessage(id: string, msgId: string): Promise<void> {
    return del<void>(
      `/sessions/${encodeURIComponent(id)}/messages/${encodeURIComponent(msgId)}`,
    );
  },
  compact(
    id: string,
    opts?: { keep_recent_turns?: number },
  ): Promise<CompactSessionResponse> {
    return post<CompactSessionResponse>(
      `/sessions/${encodeURIComponent(id)}/compact`,
      opts,
    );
  },
};

export const toolsApi = {
  async list(): Promise<NativeToolDefinition[]> {
    const res = await get<ToolsListResponse | NativeToolDefinition[]>('/tools');
    return unwrapList<NativeToolDefinition>(res, 'tools');
  },
  invoke(
    name: string,
    argumentsPayload: Record<string, unknown>,
  ): Promise<ToolInvokeResponse> {
    return post<ToolInvokeResponse>(
      `/tools/${encodeURIComponent(name)}/invoke`,
      { arguments: argumentsPayload },
    );
  },
};

export const mcpApi = {
  async listServers(): Promise<McpServer[]> {
    const res = await get<McpServersListResponse | McpServer[]>(
      '/mcp/servers',
    );
    return unwrapList<McpServer>(res, 'servers');
  },
  createServer(payload: McpServerUpsertRequest): Promise<McpServer> {
    return post<McpServer>('/mcp/servers', payload);
  },
  updateServer(
    id: string,
    payload: Partial<McpServerUpsertRequest>,
  ): Promise<McpServer> {
    return put<McpServer>(
      `/mcp/servers/${encodeURIComponent(id)}`,
      payload,
    );
  },
  deleteServer(id: string): Promise<void> {
    return del<void>(`/mcp/servers/${encodeURIComponent(id)}`);
  },
  connect(id: string): Promise<McpServer> {
    return post<McpServer>(`/mcp/servers/${encodeURIComponent(id)}/connect`);
  },
  disconnect(id: string): Promise<McpServer> {
    return post<McpServer>(
      `/mcp/servers/${encodeURIComponent(id)}/disconnect`,
    );
  },
  async listTools(id: string): Promise<McpToolDefinition[]> {
    const res = await get<McpToolsListResponse | McpToolDefinition[]>(
      `/mcp/servers/${encodeURIComponent(id)}/tools`,
    );
    return unwrapList<McpToolDefinition>(res, 'tools');
  },
  async listResources(id: string): Promise<McpResourceDefinition[]> {
    const res = await get<McpResourcesListResponse | McpResourceDefinition[]>(
      `/mcp/servers/${encodeURIComponent(id)}/resources`,
    );
    return unwrapList<McpResourceDefinition>(res, 'resources');
  },
  callTool(id: string, payload: McpCallRequest): Promise<McpCallResponse> {
    return post<McpCallResponse>(
      `/mcp/servers/${encodeURIComponent(id)}/call`,
      payload,
    );
  },
  readResource(
    id: string,
    payload: McpReadResourceRequest,
  ): Promise<McpReadResourceResponse> {
    return post<McpReadResourceResponse>(
      `/mcp/servers/${encodeURIComponent(id)}/read-resource`,
      payload,
    );
  },
};

export const intentApi = {
  getRules(): Promise<IntentRulesConfig> {
    return get<IntentRulesConfig>('/intent/rules');
  },
  updateRules(payload: IntentRulesUpdateRequest): Promise<IntentRulesConfig> {
    return put<IntentRulesConfig>('/intent/rules', payload);
  },
  classify(payload: IntentClassifyRequest): Promise<IntentClassification> {
    return post<IntentClassification>('/intent/classify', payload);
  },
};

export const workflowsApi = {
  async list(): Promise<Workflow[]> {
    const res = await get<WorkflowsListResponse | Workflow[]>('/workflows');
    return unwrapList<Workflow>(res, 'workflows');
  },
  create(payload: WorkflowUpsertRequest): Promise<Workflow> {
    return post<Workflow>('/workflows', payload);
  },
  get(id: string): Promise<Workflow> {
    return get<Workflow>(`/workflows/${encodeURIComponent(id)}`);
  },
  update(id: string, payload: WorkflowUpsertRequest): Promise<Workflow> {
    return put<Workflow>(`/workflows/${encodeURIComponent(id)}`, payload);
  },
  remove(id: string): Promise<void> {
    return del<void>(`/workflows/${encodeURIComponent(id)}`);
  },
  run(id: string, payload: WorkflowRunRequest): Promise<WorkflowRunResponse> {
    return post<WorkflowRunResponse>(
      `/workflows/${encodeURIComponent(id)}/run`,
      payload,
    );
  },
  getRun(runId: string): Promise<WorkflowRunResponse> {
    return get<WorkflowRunResponse>(
      `/workflow-runs/${encodeURIComponent(runId)}`,
    );
  },
  cancelRun(runId: string): Promise<WorkflowRunResponse> {
    return post<WorkflowRunResponse>(
      `/workflow-runs/${encodeURIComponent(runId)}/cancel`,
    );
  },
  streamRun: streamWorkflowRun,
};

export const chatApi = {
  send(payload: ChatSendRequest): Promise<ChatSendResponse> {
    return post<ChatSendResponse>('/chat/send', payload);
  },
  stream: streamChat,
  runE2E(payload: PipelineE2ERequest): Promise<PipelineE2EResponse> {
    return post<PipelineE2EResponse>('/pipeline/e2e', payload);
  },
};

export const monitoringApi = {
  getSummary(
    params: MonitoringFilterParams = {},
  ): Promise<MonitoringSummaryResponse> {
    return get<MonitoringSummaryResponse>('/monitoring/summary', {
      range: params.range,
      run_type: params.run_type,
      status: params.status,
      model: params.model,
      provider: params.provider,
    });
  },
  listTraces(params: MonitoringFilterParams = {}): Promise<TracesListResponse> {
    return get<TracesListResponse>('/monitoring/traces', {
      range: params.range,
      run_type: params.run_type,
      status: params.status,
      model: params.model,
      provider: params.provider,
      limit: params.limit,
      offset: params.offset,
    });
  },
  getTraceDetail(traceId: string): Promise<TraceDetailResponse> {
    return get<TraceDetailResponse>(
      `/monitoring/traces/${encodeURIComponent(traceId)}`,
    );
  },
  getLangSmithStatus(): Promise<LangSmithStatusResponse> {
    return get<LangSmithStatusResponse>('/monitoring/langsmith/status');
  },
};

export const endpoints = {
  health: healthApi,
  config: configApi,
  ocr: ocrApi,
  wiki: wikiApi,
  sessions: sessionsApi,
  tools: toolsApi,
  mcp: mcpApi,
  intent: intentApi,
  workflows: workflowsApi,
  chat: chatApi,
  monitoring: monitoringApi,
};
