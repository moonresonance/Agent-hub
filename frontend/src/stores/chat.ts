import { defineStore } from 'pinia';
import { ref, shallowRef } from 'vue';
import { isAbortError } from '@/api/client';
import { chatApi, sessionsApi } from '@/api/endpoints';
import { t } from '@/i18n';
import type {
  ChatMessage,
  ChatRouteMode,
  ChatSendRequest,
  OcrExtractResponse,
  SessionContextResponse,
  SessionSummary,
  ToolCallRecord,
} from '@/api/types';

export type LiveSpanKind =
  | 'session'
  | 'intent'
  | 'context'
  | 'query_rewrite'
  | 'wiki'
  | 'tool'
  | 'mcp'
  | 'llm';

export type LiveSpanStatus = 'running' | 'completed' | 'error';

export interface LiveTraceSpan {
  id: string;
  kind: LiveSpanKind;
  label: string;
  status: LiveSpanStatus;
  latencyMs?: number;
  detail?: unknown;
  startedAt: string;
}

export interface SendMessageOptions {
  mode?: ChatRouteMode;
  workflowId?: string;
  attachmentIds?: string[];
  llmProfileId?: string;
  useQueryRewrite?: boolean;
  rewriteProfileId?: string;
  useRerank?: boolean;
  rerankProfileId?: string;
}

let tempIdSeq = 0;

export const useChatStore = defineStore('chat', () => {
  const sessions = ref<SessionSummary[]>([]);
  const activeSessionId = ref<string | null>(null);
  const activeContext = ref<SessionContextResponse | null>(null);
  const messages = ref<ChatMessage[]>([]);
  const streaming = ref(false);
  const routeMode = ref<ChatRouteMode>('auto');
  const selectedWorkflowId = ref<string | null>(null);
  const pendingAttachments = ref<OcrExtractResponse[]>([]);
  const liveSpans = ref<LiveTraceSpan[]>([]);
  const error = ref<string | null>(null);
  const abortController = shallowRef<AbortController | null>(null);
  const deletingSessionIds = ref<Set<string>>(new Set());
  const pendingSessionId = ref<string | null>(null);
  let activeStreamSessionId: string | null = null;
  let selectSeq = 0;

  function isDeletingSession(id: string | null | undefined): boolean {
    return Boolean(id && deletingSessionIds.value.has(id));
  }

  function cancelPendingSelect(): void {
    selectSeq += 1;
    pendingSessionId.value = null;
    error.value = null;
  }

  function clearError(): void {
    error.value = null;
  }

  function addPendingAttachment(item: OcrExtractResponse): void {
    if (!pendingAttachments.value.some((existing) => existing.id === item.id)) {
      pendingAttachments.value = [...pendingAttachments.value, item];
    }
  }

  function removePendingAttachment(id: string): void {
    pendingAttachments.value = pendingAttachments.value.filter(
      (item) => item.id !== id,
    );
  }

  function clearPendingAttachments(): void {
    pendingAttachments.value = [];
  }

  async function fetchSessions(): Promise<void> {
    const list = await sessionsApi.list();
    const filtered = list.filter((s) => !deletingSessionIds.value.has(s.id));
    if (
      activeSessionId.value &&
      !isDeletingSession(activeSessionId.value) &&
      !filtered.some((s) => s.id === activeSessionId.value)
    ) {
      const existingActive = sessions.value.find(
        (s) => s.id === activeSessionId.value,
      );
      if (existingActive) {
        sessions.value = [existingActive, ...filtered];
        return;
      }
    }
    sessions.value = filtered;
  }

  async function selectSession(id: string): Promise<void> {
    if (isDeletingSession(id)) {
      return;
    }
    if (streaming.value) {
      stopStream();
    }
    const seq = ++selectSeq;
    pendingSessionId.value = id;
    const modeAtStart = routeMode.value;
    const workflowAtStart = selectedWorkflowId.value;
    error.value = null;
    try {
      const context = await sessionsApi.getContext(id);
      if (seq !== selectSeq || isDeletingSession(id)) {
        return;
      }
      const changed = activeSessionId.value !== id;
      activeSessionId.value = id;
      activeContext.value = context;
      messages.value = [...context.messages];
      if (changed) {
        liveSpans.value = [];
      }
      const userChangedMode =
        routeMode.value !== modeAtStart ||
        selectedWorkflowId.value !== workflowAtStart;
      if (!userChangedMode) {
        if (context.session?.default_mode) {
          routeMode.value = context.session.default_mode;
        }
        if (context.session?.default_workflow_id !== undefined) {
          selectedWorkflowId.value = context.session.default_workflow_id ?? null;
        }
      }
    } catch (err) {
      if (seq !== selectSeq || isDeletingSession(id)) {
        return;
      }
      throw err;
    } finally {
      if (seq === selectSeq) {
        pendingSessionId.value = null;
      }
    }
  }

  async function createSession(title?: string): Promise<SessionSummary> {
    error.value = null;
    const created = await sessionsApi.create({
      title,
      default_mode: routeMode.value,
      default_workflow_id: selectedWorkflowId.value,
    });
    selectSeq += 1;
    pendingSessionId.value = null;
    sessions.value = [created, ...sessions.value.filter((s) => s.id !== created.id)];
    activeSessionId.value = created.id;
    activeContext.value = null;
    messages.value = [];
    liveSpans.value = [];
    return created;
  }

  async function deleteSession(id: string): Promise<void> {
    if (isDeletingSession(id)) {
      return;
    }
    const nextDeleting = new Set(deletingSessionIds.value);
    nextDeleting.add(id);
    deletingSessionIds.value = nextDeleting;

    if (streaming.value && (id === activeSessionId.value || id === activeStreamSessionId)) {
      stopStream();
    }

    const prevSessions = [...sessions.value];
    const prevActiveSessionId = activeSessionId.value;
    const prevActiveContext = activeContext.value;
    const prevMessages = [...messages.value];
    const prevLiveSpans = [...liveSpans.value];
    const wasActive = activeSessionId.value === id;

    sessions.value = sessions.value.filter((s) => s.id !== id);
    if (wasActive || pendingSessionId.value === id) {
      selectSeq += 1;
      if (pendingSessionId.value === id) {
        pendingSessionId.value = null;
      }
    }
    if (wasActive) {
      activeSessionId.value = null;
      activeContext.value = null;
      messages.value = [];
      liveSpans.value = [];
    }

    try {
      try {
        await sessionsApi.remove(id);
      } catch (err) {
        const removedItem = prevSessions.find((s) => s.id === id);
        if (removedItem && !sessions.value.some((s) => s.id === id)) {
          const origIdx = prevSessions.findIndex((s) => s.id === id);
          const restored = [...sessions.value];
          restored.splice(Math.min(origIdx, restored.length), 0, removedItem);
          sessions.value = restored;
        }
        if (wasActive && activeSessionId.value === null) {
          activeSessionId.value = prevActiveSessionId;
          activeContext.value = prevActiveContext;
          messages.value = prevMessages;
          liveSpans.value = prevLiveSpans;
        }
        throw err;
      }

      if (wasActive && activeSessionId.value === null) {
        const nextSession = sessions.value.find((s) => !isDeletingSession(s.id)) ?? null;
        if (nextSession) {
          await selectSession(nextSession.id);
        }
      }
    } finally {
      const updatedDeleting = new Set(deletingSessionIds.value);
      updatedDeleting.delete(id);
      deletingSessionIds.value = updatedDeleting;
    }
  }

  function stopStream(): void {
    if (abortController.value) {
      abortController.value.abort();
      abortController.value = null;
    }
    streaming.value = false;
  }

  function upsertSpan(span: LiveTraceSpan): void {
    const idx = liveSpans.value.findIndex((s) => s.id === span.id);
    if (idx === -1) {
      liveSpans.value = [...liveSpans.value, span];
    } else {
      const updated = [...liveSpans.value];
      updated[idx] = span;
      liveSpans.value = updated;
    }
  }

  function findAssistantMessage(id: string): ChatMessage | undefined {
    return messages.value.find((m) => m.id === id);
  }

  async function sendMessageStream(
    text: string,
    opts: SendMessageOptions = {},
  ): Promise<void> {
    const trimmed = text.trim();
    if (!trimmed || streaming.value) {
      return;
    }
    if (activeSessionId.value && isDeletingSession(activeSessionId.value)) {
      return;
    }

    error.value = null;
    liveSpans.value = [];

    const now = new Date().toISOString();
    const userMsgId = `local-user-${++tempIdSeq}`;
    const assistantMsgId = `local-assistant-${++tempIdSeq}`;
    const currentSessionId = activeSessionId.value ?? '';
    activeStreamSessionId = activeSessionId.value;

    const userMsg: ChatMessage = {
      id: userMsgId,
      session_id: currentSessionId,
      role: 'user',
      content: text,
      token_estimate: Math.ceil(text.length / 4),
      created_at: now,
    };

    const assistantMsg: ChatMessage = {
      id: assistantMsgId,
      session_id: currentSessionId,
      role: 'assistant',
      content: '',
      token_estimate: 0,
      intent: null,
      wiki_hits: [],
      tool_calls: [],
      workflow_run_id: null,
      trace_id: null,
      usage: null,
      created_at: now,
    };

    messages.value = [...messages.value, userMsg, assistantMsg];

    const controller = new AbortController();
    abortController.value = controller;
    streaming.value = true;
    selectSeq += 1;
    pendingSessionId.value = null;

    let toolSpanSeq = 0;
    const pendingToolStarts: Array<{
      spanId: string;
      kind: 'tool' | 'mcp';
      name: string;
      serverId?: string;
      arguments: Record<string, unknown>;
      startedAt: string;
    }> = [];

    const attachmentIds =
      opts.attachmentIds ?? pendingAttachments.value.map((att) => att.id);
    const effectiveMode = opts.mode ?? routeMode.value;
    const effectiveWorkflowId =
      opts.workflowId ?? selectedWorkflowId.value ?? undefined;

    const streamPayload: ChatSendRequest = {
      session_id: activeSessionId.value ?? undefined,
      message: text,
      mode: effectiveMode,
      workflow_id: effectiveWorkflowId,
      attachment_ids: attachmentIds.length > 0 ? attachmentIds : undefined,
    };
    if (opts.llmProfileId) {
      streamPayload.llm_profile_id = opts.llmProfileId;
    }
    if (opts.useQueryRewrite) {
      streamPayload.use_query_rewrite = true;
      if (opts.rewriteProfileId) {
        streamPayload.rewrite_profile_id = opts.rewriteProfileId;
      }
    }
    if (opts.useRerank) {
      streamPayload.use_rerank = true;
      if (opts.rerankProfileId) {
        streamPayload.rerank_profile_id = opts.rerankProfileId;
      }
    }

    try {
      await chatApi.stream(
        streamPayload,
        {
          signal: controller.signal,
          handlers: {
            session: (payload) => {
              if (controller.signal.aborted) {
                return;
              }
              if (payload.session_id) {
                if (isDeletingSession(payload.session_id)) {
                  return;
                }
                activeStreamSessionId = payload.session_id;
                activeSessionId.value = payload.session_id;
                const targetUser = messages.value.find((m) => m.id === userMsgId);
                if (targetUser) {
                  targetUser.session_id = payload.session_id;
                }
                const target = findAssistantMessage(assistantMsgId);
                if (target) target.session_id = payload.session_id;

                if (!sessions.value.some((s) => s.id === payload.session_id)) {
                  const ts = new Date().toISOString();
                  sessions.value = [
                    {
                      id: payload.session_id,
                      title: payload.title || text.slice(0, 40),
                      default_mode: effectiveMode,
                      default_workflow_id: effectiveWorkflowId ?? null,
                      max_tokens: 16000,
                      compaction_count: 0,
                      created_at: ts,
                      updated_at: ts,
                    },
                    ...sessions.value,
                  ];
                }
              }
              upsertSpan({
                id: 'span-session',
                kind: 'session',
                label: t('chat.spanSession', { id: payload.session_id }),
                status: 'completed',
                detail: payload,
                startedAt: new Date().toISOString(),
              });
            },
            intent: (payload) => {
              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                target.intent = payload;
              }
              upsertSpan({
                id: 'span-intent',
                kind: 'intent',
                label: t('chat.spanIntent', {
                  intent: payload.intent,
                  pct: Math.round(payload.confidence * 100),
                }),
                status: 'completed',
                detail: payload,
                startedAt: new Date().toISOString(),
              });
            },
            context: (payload) => {
              upsertSpan({
                id: 'span-context',
                kind: 'context',
                label: t('chat.spanContext'),
                status: 'completed',
                detail: payload,
                startedAt: new Date().toISOString(),
              });
            },
            query_rewrite: (payload) => {
              const queries = Array.isArray(payload.queries) ? payload.queries : [];
              const target = findAssistantMessage(assistantMsgId);
              if (target && queries.length > 0) {
                target.rewritten_queries = queries;
              }
              upsertSpan({
                id: 'span-query-rewrite',
                kind: 'query_rewrite',
                label: t('chat.spanQueryRewrite', { count: queries.length }),
                status: 'completed',
                detail: payload,
                startedAt: new Date().toISOString(),
              });
            },
            wiki_hits: (payload) => {
              const hits = Array.isArray(payload.hits) ? payload.hits : [];
              const rewritten = Array.isArray(payload.rewritten_queries)
                ? payload.rewritten_queries
                : [];
              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                target.wiki_hits = hits;
                if (rewritten.length > 0) {
                  target.rewritten_queries = rewritten;
                }
              }
              upsertSpan({
                id: 'span-wiki',
                kind: 'wiki',
                label: payload.rerank_provider
                  ? t('chat.spanWikiReranked', { count: hits.length })
                  : t('chat.spanWiki', { count: hits.length }),
                status: 'completed',
                detail: payload.rerank_provider || rewritten.length > 0 ? payload : hits,
                startedAt: new Date().toISOString(),
              });
            },
            tool_start: (payload) => {
              const kind = payload.kind === 'mcp' ? 'mcp' : 'tool';
              const spanId = `span-${kind}-${payload.name}-${++toolSpanSeq}`;
              const args = payload.arguments ? { ...payload.arguments } : {};
              const startedAt = new Date().toISOString();
              pendingToolStarts.push({
                spanId,
                kind,
                name: payload.name,
                serverId: payload.server_id,
                arguments: args,
                startedAt,
              });
              upsertSpan({
                id: spanId,
                kind,
                label: `${kind === 'mcp' ? t('chat.prefixMcp') : t('chat.prefixTool')}: ${payload.name}`,
                status: 'running',
                detail: args,
                startedAt,
              });
            },
            tool_end: (payload) => {
              const kind = payload.kind === 'mcp' ? 'mcp' : 'tool';
              let matchIdx = -1;
              for (let i = pendingToolStarts.length - 1; i >= 0; i -= 1) {
                const item = pendingToolStarts[i];
                if (
                  item.kind === kind &&
                  item.name === payload.name &&
                  (payload.server_id === undefined ||
                    item.serverId === payload.server_id)
                ) {
                  matchIdx = i;
                  break;
                }
              }
              if (matchIdx === -1) {
                for (let i = pendingToolStarts.length - 1; i >= 0; i -= 1) {
                  const item = pendingToolStarts[i];
                  if (item.kind === kind && item.name === payload.name) {
                    matchIdx = i;
                    break;
                  }
                }
              }
              const matched =
                matchIdx !== -1
                  ? pendingToolStarts.splice(matchIdx, 1)[0]
                  : undefined;
              const spanId =
                matched?.spanId ?? `span-${kind}-${payload.name}-${++toolSpanSeq}`;
              const preservedArgs = matched?.arguments ?? {};

              upsertSpan({
                id: spanId,
                kind,
                label: `${kind === 'mcp' ? t('chat.prefixMcp') : t('chat.prefixTool')}: ${payload.name}`,
                status: payload.is_error ? 'error' : 'completed',
                latencyMs: payload.latency_ms,
                detail: payload.result,
                startedAt: matched?.startedAt ?? new Date().toISOString(),
              });

              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                const record: ToolCallRecord = {
                  kind,
                  server_id: payload.server_id ?? matched?.serverId,
                  name: payload.name,
                  arguments: preservedArgs,
                  result: payload.result,
                  latency_ms: payload.latency_ms,
                  status: payload.status,
                  is_error: payload.is_error,
                };
                target.tool_calls = [...(target.tool_calls ?? []), record];
              }
            },
            token: (payload) => {
              const delta = payload.delta ?? payload.content ?? payload.text ?? '';
              if (!delta) return;
              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                target.content += delta;
              }
            },
            usage: (payload) => {
              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                target.usage = {
                  prompt_tokens: payload.prompt_tokens,
                  completion_tokens: payload.completion_tokens,
                  total_tokens: payload.total_tokens,
                  latency_ms: payload.latency_ms,
                };
                if (payload.trace_id) {
                  target.trace_id = payload.trace_id;
                }
              }
            },
            done: (payload) => {
              if (controller.signal.aborted) {
                return;
              }
              const targetSessionId = payload.session_id ?? activeStreamSessionId;
              if (targetSessionId && isDeletingSession(targetSessionId)) {
                return;
              }
              const target = findAssistantMessage(assistantMsgId);
              if (target) {
                if (payload.session_id) {
                  activeStreamSessionId = payload.session_id;
                  activeSessionId.value = payload.session_id;
                  const targetUser = messages.value.find((m) => m.id === userMsgId);
                  if (targetUser) {
                    targetUser.session_id = payload.session_id;
                  }
                  target.session_id = payload.session_id;
                }
                if (payload.message_id) {
                  target.id = payload.message_id;
                }
                if (payload.answer && target.content.length === 0) {
                  target.content = payload.answer;
                }
                if (payload.workflow_run_id !== undefined) {
                  target.workflow_run_id = payload.workflow_run_id;
                }
                if (payload.trace_id !== undefined) {
                  target.trace_id = payload.trace_id;
                }
                if (payload.usage) {
                  target.usage = payload.usage;
                }
              }
            },
            error: (payload: unknown) => {
              if (typeof payload === 'string' && payload.trim()) {
                error.value = payload;
              } else if (
                payload !== null &&
                typeof payload === 'object' &&
                'message' in payload &&
                typeof (payload as { message?: unknown }).message === 'string' &&
                (payload as { message: string }).message
              ) {
                error.value = (payload as { message: string }).message;
              } else {
                error.value = t('chat.error.streamingOccurred');
              }
            },
          },
        },
      );
    } catch (err) {
      if (
        abortController.value === controller &&
        !isAbortError(err, controller.signal)
      ) {
        error.value =
          err instanceof Error ? err.message : t('chat.error.streamFailed');
      }
    } finally {
      if (abortController.value === controller) {
        streaming.value = false;
        abortController.value = null;
      }
      activeStreamSessionId = null;
    }
  }

  return {
    sessions,
    activeSessionId,
    activeContext,
    messages,
    streaming,
    routeMode,
    selectedWorkflowId,
    pendingAttachments,
    liveSpans,
    error,
    abortController,
    pendingSessionId,
    isDeletingSession,
    cancelPendingSelect,
    fetchSessions,
    createSession,
    deleteSession,
    selectSession,
    sendMessageStream,
    stopStream,
    addPendingAttachment,
    removePendingAttachment,
    clearPendingAttachments,
    clearError,
  };
});
