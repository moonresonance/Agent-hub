<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { ocrApi, sessionsApi, workflowsApi } from '@/api/endpoints';
import { t } from '@/i18n';
import type {
  ChatMessage,
  ChatRouteMode,
  OcrExtractResponse,
  TokenBudget,
  ToolCallRecord,
  Workflow,
} from '@/api/types';
import MarkdownView, { type CitationClickPayload } from '@/components/domain/MarkdownView.vue';
import TokenBudgetBar from '@/components/domain/TokenBudgetBar.vue';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhDrawer from '@/components/ui/AhDrawer.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhJsonViewer from '@/components/ui/AhJsonViewer.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import AhTabs, { type TabItem } from '@/components/ui/AhTabs.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import { useChatStore } from '@/stores/chat';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';

const chatStore = useChatStore();
const systemStore = useSystemStore();
const notify = useNotificationStore();

const viewportWidth = ref<number>(typeof window !== 'undefined' ? window.innerWidth : 1440);
const isCompactViewport = computed(() => viewportWidth.value < 1280);
const isNarrowViewport = computed(() => viewportWidth.value < 1024);

const drawerOpen = ref<boolean>(typeof window !== 'undefined' ? window.innerWidth >= 1280 : true);
const drawerTab = ref<'context' | 'trace'>('context');
const sessionStripOpen = ref<boolean>(typeof window !== 'undefined' ? window.innerWidth >= 1024 : true);

const loadingSessions = ref(false);
const loadingMessages = ref(false);
const workflows = ref<Workflow[]>([]);

const composerText = ref('');
const lastSubmittedPrompt = ref('');
const ocrUploading = ref(false);
const isDragOver = ref(false);
const ocrFileInputRef = ref<HTMLInputElement | null>(null);
const messageListRef = ref<HTMLElement | null>(null);
const isPinnedToBottom = ref(true);
const showScrollBottomBtn = ref(false);
let scrollRafId: number | null = null;
let initialLoadTimer: ReturnType<typeof setTimeout> | null = null;
let selectCallSeq = 0;

const expandedIntent = ref<Record<string, boolean>>({});
const expandedWiki = ref<Record<string, boolean>>({});
const expandedTools = ref<Record<string, boolean>>({});
const expandedSpanDetail = ref<Record<string, boolean>>({});
const highlightedCitation = ref<{ msgKey: string; doc: string; chunk: string } | null>(null);
const keptAttachmentIds = ref<Record<string, boolean>>({});
const pinningAttachmentId = ref<string | null>(null);
const unpinningAttachmentId = ref<string | null>(null);

// Follow-up #5 & #5b: Per-chat LLM Profile & RAG Options
const selectedLlmProfileId = ref('');
const ragOptionsOpen = ref(false);
const useQueryRewrite = ref(false);
const rewriteProfileId = ref('');
const useRerank = ref(false);
const rerankProfileId = ref('');

const drawerTabs = computed<TabItem[]>(() => [
  { id: 'context', label: t('chat.drawerTabContext'), count: pinnedAttachments.value.length },
  { id: 'trace', label: t('chat.drawerTabTrace'), count: chatStore.liveSpans.length },
]);

const starterPrompts = computed(() => [
  t('chat.starter1'),
  t('chat.starter2'),
  t('chat.starter3'),
]);

const emptyBudget: TokenBudget = {
  max_tokens: 16000,
  system_tokens: 0,
  summary_tokens: 0,
  pinned_tokens: 0,
  history_tokens: 0,
  total_used: 0,
};

const activeBudget = computed<TokenBudget>(() => chatStore.activeContext?.budget ?? emptyBudget);

const pinnedAttachments = computed(() =>
  (chatStore.activeContext?.attachments ?? []).filter((att) => att.is_pinned),
);

const activeSession = computed(
  () => chatStore.sessions.find((s) => s.id === chatStore.activeSessionId) ?? chatStore.activeContext?.session ?? null,
);

const routeModeOptions = computed<SelectOption[]>(() => {
  const base: SelectOption[] = [
    { value: 'auto', label: t('chat.route.auto') },
    { value: 'chat', label: t('chat.route.chat') },
    { value: 'wiki_qa', label: t('chat.route.wikiQa') },
  ];
  for (const wf of workflows.value) {
    base.push({
      value: `workflow:${wf.id}`,
      label: t('chat.route.workflow', { name: wf.name }),
    });
  }
  return base;
});

const llmProfileOptions = computed<SelectOption[]>(() => {
  const activeModel = systemStore.activeLlmProfile?.model;
  const defaultLabel = activeModel
    ? t('chat.llmProfileActive', { model: activeModel })
    : t('chat.llmProfileDefault');
  return [
    { value: '', label: defaultLabel },
    ...(systemStore.providers?.llm_profiles ?? []).map((p) => ({
      value: p.id,
      label: p.model ? `${p.name} (${p.model})` : p.name,
    })),
  ];
});

const rewriteProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('chat.rewriteProfileFollow') },
  ...(systemStore.providers?.llm_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

const rerankProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('chat.rerankProfileDefault') },
  ...(systemStore.providers?.rerank_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

const selectedModeValue = computed<string>({
  get() {
    if (chatStore.routeMode === 'workflow') {
      if (chatStore.selectedWorkflowId) {
        return `workflow:${chatStore.selectedWorkflowId}`;
      }
      if (workflows.value.length > 0) {
        return `workflow:${workflows.value[0].id}`;
      }
      return 'auto';
    }
    return chatStore.routeMode;
  },
  set(nextValue: string) {
    if (nextValue.startsWith('workflow:')) {
      chatStore.routeMode = 'workflow';
      chatStore.selectedWorkflowId = nextValue.slice('workflow:'.length);
    } else {
      chatStore.routeMode = nextValue as ChatRouteMode;
      chatStore.selectedWorkflowId = null;
    }
  },
});

interface IndexedChatMessage {
  msg: ChatMessage;
  key: string;
  roleIdx: number;
}

const indexedMessages = computed<IndexedChatMessage[]>(() => {
  let userCounter = 0;
  let assistantCounter = 0;
  return chatStore.messages.map((msg, rawIdx) => {
    let roleIdx = -1;
    if (msg.role === 'user') {
      roleIdx = userCounter++;
    } else if (msg.role === 'assistant') {
      roleIdx = assistantCounter++;
    }
    return {
      msg,
      key: msg.id || `msg-${rawIdx}`,
      roleIdx,
    };
  });
});

function handleResize(): void {
  if (typeof window === 'undefined') return;
  const prevCompact = viewportWidth.value < 1280;
  const prevNarrow = viewportWidth.value < 1024;
  viewportWidth.value = window.innerWidth;
  const nextCompact = viewportWidth.value < 1280;
  const nextNarrow = viewportWidth.value < 1024;
  if (prevCompact !== nextCompact) {
    drawerOpen.value = !nextCompact;
  }
  if (prevNarrow !== nextNarrow) {
    sessionStripOpen.value = !nextNarrow;
  }
}

function getToolKind(tc: ToolCallRecord): 'tool' | 'mcp' {
  if (tc.kind === 'mcp' || tc.kind === 'tool') return tc.kind;
  return tc.server_id ? 'mcp' : 'tool';
}

function getToolName(tc: ToolCallRecord): string {
  return tc.name || tc.tool || 'tool';
}

function formatToolChipLabel(calls: ToolCallRecord[]): string {
  if (calls.length === 1) {
    const tc = calls[0];
    const prefix = getToolKind(tc) === 'mcp' ? t('chat.prefixMcp') : t('chat.prefixTool');
    const ms = tc.latency_ms !== undefined ? ` · ${Math.round(tc.latency_ms)}ms` : '';
    return `${prefix}: ${getToolName(tc)}${ms}`;
  }
  return t('chat.toolChipMulti', { count: calls.length });
}

function formatRelativeTime(iso?: string | null): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return t('chat.justNow');
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return t('chat.minutesAgo', { n: diffMin });
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return t('chat.hoursAgo', { n: diffHr });
  const diffDays = Math.floor(diffHr / 24);
  return t('chat.daysAgo', { n: diffDays });
}

function sessionTurnCountLabel(sessionId: string, msgCount?: number): string | null {
  if (typeof msgCount === 'number') {
    return t('chat.turnsCount', { count: msgCount });
  }
  if (sessionId === chatStore.activeSessionId && chatStore.activeContext) {
    return t('chat.turnsCount', { count: chatStore.activeContext.messages.length });
  }
  return null;
}

function toggleIntent(key: string): void {
  expandedIntent.value = { ...expandedIntent.value, [key]: !expandedIntent.value[key] };
}

function toggleWiki(key: string): void {
  expandedWiki.value = { ...expandedWiki.value, [key]: !expandedWiki.value[key] };
}

function toggleTools(key: string): void {
  expandedTools.value = { ...expandedTools.value, [key]: !expandedTools.value[key] };
}

function toggleSpanDetail(key: string): void {
  expandedSpanDetail.value = { ...expandedSpanDetail.value, [key]: !expandedSpanDetail.value[key] };
}

function handleCitationClick(msgKey: string, payload: CitationClickPayload): void {
  expandedWiki.value = {
    ...expandedWiki.value,
    [msgKey]: true,
  };
  highlightedCitation.value = {
    msgKey,
    doc: payload.doc,
    chunk: payload.chunk,
  };
}

function isHitHighlighted(msgKey: string, hitTitle: string, chunkIndex: unknown): boolean {
  const hl = highlightedCitation.value;
  if (!hl || hl.msgKey !== msgKey) return false;
  const docMatch = hitTitle.toLowerCase().includes(hl.doc.toLowerCase()) || hl.doc.toLowerCase().includes(hitTitle.toLowerCase());
  const chunkMatch = hl.chunk ? String(chunkIndex ?? '') === hl.chunk : true;
  return docMatch && chunkMatch;
}

function isRefreshableSession(sid: string | null): sid is string {
  return Boolean(
    sid &&
      chatStore.activeSessionId === sid &&
      !chatStore.isDeletingSession(sid) &&
      chatStore.sessions.some((s) => s.id === sid),
  );
}

async function softlyRefreshActiveContext(): Promise<void> {
  const sid = chatStore.activeSessionId;
  if (!isRefreshableSession(sid)) return;
  try {
    const ctx = await sessionsApi.getContext(sid);
    if (!isRefreshableSession(sid)) return;
    if (ctx && ctx.session) {
      chatStore.activeContext = ctx;
      const idx = chatStore.sessions.findIndex((s) => s.id === sid);
      if (idx !== -1) {
        const updated = [...chatStore.sessions];
        updated[idx] = { ...updated[idx], ...ctx.session };
        chatStore.sessions = updated;
      }
    }
  } catch {
    // Non-fatal: active context sync should not overwrite live streamed messages
  }
}

async function loadInitialData(): Promise<void> {
  loadingSessions.value = true;
  const hadActiveSessionBefore = Boolean(chatStore.activeSessionId);
  if (!systemStore.providers) {
    void systemStore.fetchProviders().catch(() => {});
  }
  try {
    const [sessionsRes, workflowsRes] = await Promise.allSettled([
      chatStore.fetchSessions(),
      workflowsApi.list(),
    ]);
    if (workflowsRes.status === 'fulfilled') {
      workflows.value = workflowsRes.value;
    }
    if (sessionsRes.status === 'fulfilled') {
      const targetId = chatStore.activeSessionId ?? chatStore.sessions[0]?.id ?? null;
      const shouldHydrate =
        Boolean(targetId) &&
        !chatStore.streaming &&
        !chatStore.pendingSessionId &&
        (hadActiveSessionBefore || !chatStore.activeSessionId) &&
        (!chatStore.activeContext || chatStore.activeContext.session.id !== targetId);
      if (shouldHydrate && targetId) {
        const callSeq = ++selectCallSeq;
        loadingMessages.value = true;
        try {
          await chatStore.selectSession(targetId);
        } catch {
          // Leave store state safe if session context fails
        } finally {
          if (callSeq === selectCallSeq) {
            loadingMessages.value = false;
          }
        }
      }
    }
  } finally {
    loadingSessions.value = false;
  }
}

async function handleCreateSession(): Promise<void> {
  try {
    await chatStore.createSession();
    selectCallSeq += 1;
    loadingMessages.value = false;
    await softlyRefreshActiveContext();
    if (isNarrowViewport.value) {
      sessionStripOpen.value = false;
    }
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('chat.notify.createFailed'));
  }
}

async function handleSelectSession(id: string): Promise<void> {
  if (
    id === chatStore.activeSessionId &&
    chatStore.activeContext?.session.id === id
  ) {
    if (chatStore.pendingSessionId && chatStore.pendingSessionId !== id) {
      selectCallSeq += 1;
      chatStore.cancelPendingSelect();
      loadingMessages.value = false;
    }
    if (isNarrowViewport.value) sessionStripOpen.value = false;
    return;
  }
  const callSeq = ++selectCallSeq;
  loadingMessages.value = true;
  try {
    await chatStore.selectSession(id);
    if (callSeq === selectCallSeq && isNarrowViewport.value) {
      sessionStripOpen.value = false;
    }
  } catch (err) {
    if (callSeq === selectCallSeq) {
      notify.error(err instanceof Error ? err.message : t('chat.notify.loadFailed'));
    }
  } finally {
    if (callSeq === selectCallSeq) {
      loadingMessages.value = false;
    }
  }
}

async function handleDeleteSession(id: string): Promise<void> {
  const affectsSelection =
    id === chatStore.activeSessionId || id === chatStore.pendingSessionId;
  const callSeq = affectsSelection ? ++selectCallSeq : selectCallSeq;
  try {
    await chatStore.deleteSession(id);
    notify.info(t('chat.notify.deleted'));
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('chat.notify.deleteFailed'));
  } finally {
    if (affectsSelection && callSeq === selectCallSeq) {
      loadingMessages.value = false;
    }
  }
}

async function submitPrompt(overrideText?: string): Promise<void> {
  const raw = overrideText ?? composerText.value;
  const trimmed = raw.trim();
  if (!trimmed || chatStore.streaming) return;

  lastSubmittedPrompt.value = raw;
  if (overrideText === undefined || composerText.value.trim() === trimmed) {
    composerText.value = '';
  }

  const effectiveWorkflowId =
    chatStore.routeMode === 'workflow'
      ? chatStore.selectedWorkflowId ?? workflows.value[0]?.id ?? undefined
      : undefined;
  if (chatStore.routeMode === 'workflow' && !chatStore.selectedWorkflowId && effectiveWorkflowId) {
    chatStore.selectedWorkflowId = effectiveWorkflowId;
  }

  const activeAttachmentIds = chatStore.pendingAttachments
    .filter((att) => keptAttachmentIds.value[att.id] ?? true)
    .map((att) => att.id);

  selectCallSeq += 1;
  loadingMessages.value = false;
  scrollToBottom(true);

  await chatStore.sendMessageStream(raw, {
    mode: chatStore.routeMode,
    workflowId: effectiveWorkflowId,
    attachmentIds: activeAttachmentIds,
    llmProfileId: selectedLlmProfileId.value || undefined,
    useQueryRewrite: useQueryRewrite.value || undefined,
    rewriteProfileId:
      useQueryRewrite.value && rewriteProfileId.value ? rewriteProfileId.value : undefined,
    useRerank: useRerank.value || undefined,
    rerankProfileId: useRerank.value && rerankProfileId.value ? rerankProfileId.value : undefined,
  });

  if (chatStore.error) {
    if (!composerText.value.trim()) {
      composerText.value = lastSubmittedPrompt.value;
    }
  } else {
    if (composerText.value.trim() === trimmed) {
      composerText.value = '';
    }
    lastSubmittedPrompt.value = '';
    await softlyRefreshActiveContext();
  }
}

async function handleRetryLast(): Promise<void> {
  const prompt = lastSubmittedPrompt.value || composerText.value;
  chatStore.clearError();
  if (!prompt.trim()) return;
  await submitPrompt(prompt);
}

function handleComposerKeydown(event: KeyboardEvent): void {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    void submitPrompt();
  }
}

function useStarterPrompt(prompt: string): void {
  composerText.value = prompt;
}

function triggerOcrFilePicker(): void {
  ocrFileInputRef.value?.click();
}

async function processOcrFiles(files: FileList | File[] | null | undefined): Promise<void> {
  if (!files || files.length === 0) return;
  ocrUploading.value = true;
  try {
    for (const file of Array.from(files)) {
      const result = await ocrApi.extract(file, {
        session_id: chatStore.activeSessionId ?? undefined,
      });
      chatStore.addPendingAttachment(result);
      keptAttachmentIds.value = {
        ...keptAttachmentIds.value,
        [result.id]: true,
      };
    }
    notify.success(t('chat.notify.ocrAttached'));
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('chat.notify.ocrFailed'));
  } finally {
    ocrUploading.value = false;
  }
}

function onOcrFilePicked(event: Event): void {
  const input = event.target as HTMLInputElement;
  void processOcrFiles(input.files).finally(() => {
    input.value = '';
  });
}

function onDropzoneDragOver(event: DragEvent): void {
  event.preventDefault();
  isDragOver.value = true;
}

function onDropzoneDragLeave(): void {
  isDragOver.value = false;
}

function onDropzoneDrop(event: DragEvent): void {
  event.preventDefault();
  isDragOver.value = false;
  void processOcrFiles(event.dataTransfer?.files);
}

function toggleKeepAttachment(att: OcrExtractResponse): void {
  const next = !(keptAttachmentIds.value[att.id] ?? true);
  keptAttachmentIds.value = {
    ...keptAttachmentIds.value,
    [att.id]: next,
  };
}

async function handlePinAttachmentToContext(att: OcrExtractResponse): Promise<void> {
  pinningAttachmentId.value = att.id;
  try {
    let sid = chatStore.activeSessionId;
    if (!sid) {
      const created = await chatStore.createSession(att.filename);
      sid = created.id;
    }
    await ocrApi.toContext(att.id, {
      session_id: sid,
      label: att.filename,
    });
    chatStore.removePendingAttachment(att.id);
    await softlyRefreshActiveContext();
    notify.success(t('chat.notify.pinned', { name: att.filename }));
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('chat.notify.pinFailed'));
  } finally {
    pinningAttachmentId.value = null;
  }
}

function handleRemovePendingAttachment(id: string): void {
  chatStore.removePendingAttachment(id);
}

async function handleUnpinContextAttachment(attId: string): Promise<void> {
  const sid = chatStore.activeSessionId;
  if (!sid) return;
  unpinningAttachmentId.value = attId;
  try {
    await sessionsApi.toggleAttachmentPin(sid, attId, false);
    await softlyRefreshActiveContext();
    notify.info(t('chat.notify.unpinned'));
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('chat.notify.unpinFailed'));
  } finally {
    unpinningAttachmentId.value = null;
  }
}

function isLastAssistantMessage(msg: ChatMessage): boolean {
  for (let i = chatStore.messages.length - 1; i >= 0; i -= 1) {
    if (chatStore.messages[i].role === 'assistant') {
      return chatStore.messages[i].id === msg.id;
    }
  }
  return false;
}

watch(
  [() => chatStore.routeMode, () => chatStore.selectedWorkflowId, workflows],
  ([mode, wfId, list]) => {
    if (mode === 'workflow' && !wfId && list.length > 0) {
      chatStore.selectedWorkflowId = list[0].id;
    }
  },
  { immediate: true },
);

const AUTO_SCROLL_THRESHOLD_PX = 72;

function onMessageListScroll(): void {
  const el = messageListRef.value;
  if (!el) return;
  const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
  const nearBottom = distanceFromBottom <= AUTO_SCROLL_THRESHOLD_PX;
  isPinnedToBottom.value = nearBottom;
  showScrollBottomBtn.value = !nearBottom;
}

function applyScrollToBottom(smooth: boolean): void {
  const el = messageListRef.value;
  if (!el) return;
  if (smooth && typeof el.scrollTo === 'function') {
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
  } else {
    el.scrollTop = el.scrollHeight;
  }
}

function scrollToBottom(force = false, smooth = false): void {
  if (!force && !isPinnedToBottom.value) return;
  if (force) {
    isPinnedToBottom.value = true;
    showScrollBottomBtn.value = false;
  }
  void nextTick(() => {
    applyScrollToBottom(smooth);
    if (typeof requestAnimationFrame === 'function') {
      if (scrollRafId !== null) {
        cancelAnimationFrame(scrollRafId);
      }
      scrollRafId = requestAnimationFrame(() => {
        scrollRafId = null;
        if (force || isPinnedToBottom.value) {
          applyScrollToBottom(false);
        }
      });
    }
  });
}

watch(
  [
    () => chatStore.messages.length,
    () => {
      const last = chatStore.messages[chatStore.messages.length - 1];
      return last
        ? `${last.id}:${last.content.length}:${last.wiki_hits?.length ?? 0}:${last.tool_calls?.length ?? 0}`
        : '';
    },
    () => chatStore.streaming,
  ],
  () => {
    scrollToBottom(false);
  },
  { flush: 'post' },
);

watch(
  () => chatStore.activeSessionId,
  () => {
    scrollToBottom(true);
  },
  { flush: 'post' },
);

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', handleResize);
  }
  initialLoadTimer = setTimeout(() => {
    initialLoadTimer = null;
    void loadInitialData();
  }, 0);
});

onBeforeUnmount(() => {
  if (scrollRafId !== null && typeof cancelAnimationFrame === 'function') {
    cancelAnimationFrame(scrollRafId);
    scrollRafId = null;
  }
  if (initialLoadTimer !== null) {
    clearTimeout(initialLoadTimer);
    initialLoadTimer = null;
  }
  if (typeof window !== 'undefined') {
    window.removeEventListener('resize', handleResize);
  }
});
</script>

<template>
  <div class="chat-studio">
    <!-- Left Session Strip -->
    <aside
      v-if="sessionStripOpen"
      class="chat-session-strip"
      :class="{ 'is-narrow-overlay': isNarrowViewport }"
    >
      <div class="chat-strip-header">
        <AhButton
          variant="primary"
          size="sm"
          block
          data-testid="chat-new-session-btn"
          @click="handleCreateSession"
        >
          <template #icon-left>
            <AhIcon name="plus" :size="14" />
          </template>
          {{ t('chat.newSession') }}
        </AhButton>
      </div>

      <div class="chat-session-list" data-testid="chat-session-list">
        <div v-if="loadingSessions" class="chat-skeleton-stack">
          <div v-for="n in 4" :key="n" class="chat-skeleton-row" />
        </div>

        <AhEmptyState
          v-else-if="chatStore.sessions.length === 0"
          icon="chat"
          :title="t('chat.noSessions')"
          :description="t('chat.noSessionsDesc')"
          compact
        />

        <div
          v-for="session in chatStore.sessions"
          v-else
          :key="session.id"
          class="chat-session-item"
          :class="{ 'is-active': session.id === chatStore.activeSessionId }"
          :data-testid="`chat-session-item-${session.id}`"
          role="button"
          tabindex="0"
          @click="handleSelectSession(session.id)"
          @keydown.enter="handleSelectSession(session.id)"
        >
          <div class="chat-session-item-main">
            <div class="chat-session-title">{{ session.title || t('chat.untitledSession') }}</div>
            <div class="chat-session-meta font-mono tabular-nums">
              <span v-if="sessionTurnCountLabel(session.id, session.message_count)">
                {{ sessionTurnCountLabel(session.id, session.message_count) }}
              </span>
              <span v-if="formatRelativeTime(session.updated_at)">
                {{ formatRelativeTime(session.updated_at) }}
              </span>
            </div>
          </div>

          <button
            type="button"
            class="chat-session-delete-btn"
            :data-testid="`chat-session-delete-${session.id}`"
            :aria-label="t('chat.deleteSession')"
            :title="t('chat.deleteSession')"
            @click.stop="handleDeleteSession(session.id)"
          >
            <AhIcon name="trash" :size="13" />
          </button>
        </div>
      </div>
    </aside>

    <!-- Center Conversation Stage -->
    <section class="chat-stage">
      <header class="chat-stage-header">
        <div class="chat-stage-title-group">
          <AhButton
            variant="ghost"
            size="sm"
            :aria-label="t('chat.toggleSessionsAria')"
            @click="sessionStripOpen = !sessionStripOpen"
          >
            <AhIcon :name="sessionStripOpen ? 'chevron-left' : 'chevron-right'" :size="15" />
          </AhButton>
          <div class="chat-stage-title-wrap">
            <h2 class="chat-stage-title">
              {{ activeSession?.title || t('chat.newConversation') }}
            </h2>
            <span v-if="chatStore.activeSessionId" class="id-chip">
              {{ chatStore.activeSessionId.slice(0, 10) }}
            </span>
          </div>
        </div>

        <div class="chat-stage-controls">
          <div class="chat-mode-select-wrap">
            <AhSelect
              v-model="selectedModeValue"
              :options="routeModeOptions"
              data-testid="chat-route-mode-select"
              :aria-label="t('chat.routeModeAria')"
            />
          </div>

          <div class="chat-llm-select-wrap">
            <AhSelect
              v-model="selectedLlmProfileId"
              :options="llmProfileOptions"
              data-testid="chat-llm-profile-select"
              :aria-label="t('chat.llmProfileAria')"
            />
          </div>

          <AhButton
            variant="secondary"
            size="sm"
            data-testid="chat-rag-options-toggle"
            @click="ragOptionsOpen = !ragOptionsOpen"
          >
            <template #icon-left>
              <AhIcon name="sliders" :size="13" />
            </template>
            {{ t('chat.ragOptions') }}
          </AhButton>

          <AhButton
            variant="secondary"
            size="sm"
            data-testid="chat-drawer-toggle-btn"
            @click="drawerOpen = !drawerOpen"
          >
            <template #icon-left>
              <AhIcon name="context" :size="14" />
            </template>
            {{ t('chat.contextAndTrace') }}
          </AhButton>
        </div>
      </header>

      <!-- Collapsible Advanced RAG Options Panel -->
      <div
        v-if="ragOptionsOpen"
        class="chat-rag-options-panel"
        data-testid="chat-rag-options-panel"
      >
        <div class="chat-rag-option-group">
          <AhSwitch
            v-model="useQueryRewrite"
            :label="t('chat.rewriteToggle')"
            data-testid="chat-rewrite-toggle"
          />
          <AhSelect
            v-model="rewriteProfileId"
            :options="rewriteProfileOptions"
            :disabled="!useQueryRewrite"
            :aria-label="t('chat.rewriteProfileAria')"
            data-testid="chat-rewrite-profile-select"
          />
        </div>

        <div class="chat-rag-option-group">
          <AhSwitch
            v-model="useRerank"
            :label="t('chat.rerankToggle')"
            data-testid="chat-rerank-toggle"
          />
          <AhSelect
            v-model="rerankProfileId"
            :options="rerankProfileOptions"
            :disabled="!useRerank"
            :aria-label="t('chat.rerankProfileAria')"
            data-testid="chat-rerank-profile-select"
          />
        </div>
      </div>

      <!-- Dismissible Error Banner -->
      <div v-if="chatStore.error" class="chat-error-banner" role="alert">
        <div class="chat-error-content">
          <AhIcon name="error" :size="16" />
          <span>{{ chatStore.error }}</span>
        </div>
        <div class="chat-error-actions">
          <AhButton size="sm" variant="secondary" @click="handleRetryLast">
            {{ t('common.retry') }}
          </AhButton>
          <AhButton size="sm" variant="ghost" @click="chatStore.clearError()">
            {{ t('common.dismiss') }}
          </AhButton>
        </div>
      </div>

      <!-- Message Stream -->
      <div class="chat-message-stage">
        <div
          ref="messageListRef"
          class="chat-message-list"
          data-testid="chat-message-list"
          @scroll.passive="onMessageListScroll"
        >
        <div v-if="loadingMessages" class="chat-skeleton-messages">
          <div class="chat-skeleton-bubble is-user" />
          <div class="chat-skeleton-bubble is-assistant" />
        </div>

        <div v-else-if="indexedMessages.length === 0" class="chat-empty-wrap">
          <AhEmptyState
            icon="sparkles"
            :title="t('chat.emptyTitle')"
            :description="t('chat.emptyDesc')"
          >
            <template #actions>
              <div class="chat-starter-chips">
                <button
                  v-for="prompt in starterPrompts"
                  :key="prompt"
                  type="button"
                  class="chat-starter-chip"
                  @click="useStarterPrompt(prompt)"
                >
                  {{ prompt }}
                </button>
              </div>
            </template>
          </AhEmptyState>
        </div>

        <template v-else>
          <div
            v-for="item in indexedMessages"
            :key="item.key"
            class="chat-message-row"
            :class="`is-${item.msg.role}`"
          >
            <!-- User Turn -->
            <article
              v-if="item.msg.role === 'user'"
              class="chat-user-bubble"
              :data-testid="`chat-message-user-${item.roleIdx}`"
            >
              <div class="chat-user-content wrap-anywhere">{{ item.msg.content }}</div>
              <div class="chat-user-meta font-mono tabular-nums">
                <span>{{ item.msg.token_estimate }} {{ t('common.tok') }}</span>
              </div>
            </article>

            <!-- Assistant / Other Turn -->
            <article
              v-else
              class="chat-assistant-card"
              :data-testid="
                item.msg.role === 'assistant'
                  ? `chat-message-assistant-${item.roleIdx}`
                  : undefined
              "
            >
              <!-- Inline Execution Trace Strip -->
              <div
                v-if="
                  item.msg.intent ||
                  (item.msg.wiki_hits && item.msg.wiki_hits.length > 0) ||
                  (item.msg.tool_calls && item.msg.tool_calls.length > 0) ||
                  item.msg.workflow_run_id
                "
                class="chat-trace-strip"
              >
                <!-- Intent Badge -->
                <button
                  v-if="item.msg.intent"
                  type="button"
                  class="chat-trace-chip"
                  :data-testid="
                    item.msg.role === 'assistant'
                      ? `chat-trace-intent-${item.roleIdx}`
                      : undefined
                  "
                  @click="toggleIntent(item.key)"
                >
                  <AhBadge variant="intent" size="sm" mono>
                    {{ item.msg.intent.intent }} · {{ Math.round(item.msg.intent.confidence * 100) }}% · {{ item.msg.intent.method }}
                  </AhBadge>
                </button>

                <!-- Wiki Citations Chip -->
                <button
                  v-if="item.msg.wiki_hits && item.msg.wiki_hits.length > 0"
                  type="button"
                  class="chat-trace-chip"
                  :data-testid="
                    item.msg.role === 'assistant'
                      ? `chat-trace-wiki-${item.roleIdx}`
                      : undefined
                  "
                  @click="toggleWiki(item.key)"
                >
                  <AhBadge variant="wiki" size="sm" mono>
                    {{ t('chat.wikiChip', { count: item.msg.wiki_hits.length }) }}
                  </AhBadge>
                </button>

                <!-- Tool / MCP Calls Chip -->
                <button
                  v-if="item.msg.tool_calls && item.msg.tool_calls.length > 0"
                  type="button"
                  class="chat-trace-chip"
                  :data-testid="
                    item.msg.role === 'assistant'
                      ? `chat-trace-tool-${item.roleIdx}`
                      : undefined
                  "
                  @click="toggleTools(item.key)"
                >
                  <AhBadge
                    :variant="getToolKind(item.msg.tool_calls[0]) === 'mcp' ? 'mcp' : 'tool'"
                    size="sm"
                    mono
                  >
                    {{ formatToolChipLabel(item.msg.tool_calls) }}
                  </AhBadge>
                </button>

                <RouterLink
                  v-if="item.msg.workflow_run_id"
                  to="/workflows"
                  class="chat-wf-link"
                >
                  <AhBadge variant="primary" size="sm" mono>
                    {{ t('chat.workflowBadge', { id: item.msg.workflow_run_id.slice(0, 8) }) }}
                  </AhBadge>
                </RouterLink>
              </div>

              <!-- Expanded Intent Details -->
              <div v-if="item.msg.intent && expandedIntent[item.key]" class="chat-trace-panel">
                <div class="chat-trace-panel-title">{{ t('chat.intentDecisionTitle') }}</div>
                <p class="chat-trace-reasoning">
                  {{ item.msg.intent.reasoning || t('chat.intentMatchedFallback') }}
                </p>
                <div v-if="item.msg.intent.target_tools?.length" class="chat-trace-targets">
                  <span class="chat-trace-label">{{ t('chat.targetTools') }}</span>
                  <span class="font-mono">{{ item.msg.intent.target_tools.join(', ') }}</span>
                </div>
                <div v-if="item.msg.intent.target_workflow_id" class="chat-trace-targets">
                  <span class="chat-trace-label">{{ t('chat.targetWorkflow') }}</span>
                  <span class="font-mono">{{ item.msg.intent.target_workflow_id }}</span>
                </div>
              </div>

              <!-- Expanded Wiki Citations -->
              <div
                v-if="item.msg.wiki_hits?.length && expandedWiki[item.key]"
                class="chat-trace-panel"
              >
                <div class="chat-trace-panel-title">{{ t('chat.wikiCitationsTitle') }}</div>
                <div
                  v-if="item.msg.rewritten_queries?.length"
                  class="chat-wiki-rewritten"
                  :data-testid="`chat-wiki-rewritten-queries-${item.roleIdx}`"
                >
                  <span class="chat-trace-label">{{ t('chat.rewrittenQueriesLabel') }}</span>
                  <AhBadge
                    v-for="(rq, rIdx) in item.msg.rewritten_queries"
                    :key="`${rq}-${rIdx}`"
                    variant="info"
                    size="sm"
                  >
                    {{ rq }}
                  </AhBadge>
                </div>
                <div class="chat-wiki-hit-list">
                  <div
                    v-for="(hit, hIdx) in item.msg.wiki_hits"
                    :key="`${hit.chunk_id}-${hIdx}`"
                    class="chat-wiki-hit"
                    :class="{
                      'is-highlighted': isHitHighlighted(
                        item.key,
                        hit.title,
                        hit.metadata?.chunk_index,
                      ),
                    }"
                  >
                    <div class="chat-wiki-hit-header">
                      <span class="chat-wiki-hit-title">{{ hit.title }}</span>
                      <span class="font-mono tabular-nums chat-wiki-hit-score">
                        RRF {{ hit.rrf_score.toFixed(4) }} · {{ t('chat.chunkLabel', { idx: hit.metadata?.chunk_index ?? hit.chunk_id.slice(0, 6) }) }}
                        <template v-if="hit.rerank_score !== null && hit.rerank_score !== undefined">
                          · {{ t('chat.rerankScoreLabel', { score: hit.rerank_score.toFixed(4) }) }}
                        </template>
                      </span>
                    </div>
                    <p class="chat-wiki-hit-snippet">{{ hit.content }}</p>
                  </div>
                </div>
              </div>

              <!-- Expanded Tool / MCP Calls -->
              <div
                v-if="item.msg.tool_calls?.length && expandedTools[item.key]"
                class="chat-trace-panel"
              >
                <div class="chat-trace-panel-title">{{ t('chat.toolLogsTitle') }}</div>
                <div class="chat-tool-log-list">
                  <div
                    v-for="(tc, tIdx) in item.msg.tool_calls"
                    :key="`${getToolName(tc)}-${tIdx}`"
                    class="chat-tool-log-item"
                  >
                    <div class="chat-tool-log-header">
                      <AhBadge
                        :variant="getToolKind(tc) === 'mcp' ? 'mcp' : 'tool'"
                        size="sm"
                        mono
                      >
                        {{ getToolKind(tc) === 'mcp' ? t('chat.prefixMcp') : t('chat.prefixTool') }}: {{ getToolName(tc) }}
                      </AhBadge>
                      <span v-if="tc.latency_ms !== undefined" class="font-mono tabular-nums chat-tool-ms">
                        {{ Math.round(tc.latency_ms) }}ms
                      </span>
                    </div>
                    <AhJsonViewer
                      :value="{ arguments: tc.arguments, result: tc.result }"
                      :label="t('chat.payloadLabel')"
                      max-height="180px"
                    />
                  </div>
                </div>
              </div>

              <!-- Markdown Body -->
              <div class="chat-assistant-body">
                <MarkdownView
                  :content="item.msg.content"
                  @citation-click="handleCitationClick(item.key, $event)"
                />
                <span
                  v-if="chatStore.streaming && isLastAssistantMessage(item.msg)"
                  class="chat-streaming-cursor"
                  :aria-label="t('chat.streamingAria')"
                >
                  {{ t('chat.generating') }}
                </span>
              </div>

              <!-- Metadata Footer -->
              <footer
                v-if="item.msg.usage || item.msg.trace_id"
                class="chat-assistant-footer font-mono tabular-nums"
              >
                <span v-if="item.msg.usage">
                  {{ item.msg.usage.prompt_tokens }} + {{ item.msg.usage.completion_tokens }} =
                  {{ item.msg.usage.total_tokens }} {{ t('common.tok') }}
                </span>
                <span v-if="item.msg.usage?.latency_ms !== undefined">
                  · {{ Math.round(item.msg.usage.latency_ms) }}ms
                </span>
                <RouterLink
                  v-if="item.msg.trace_id"
                  :to="{ path: '/monitoring', query: { trace: item.msg.trace_id } }"
                  class="chat-trace-link"
                  :data-testid="
                    item.msg.role === 'assistant'
                      ? `chat-trace-link-${item.roleIdx}`
                      : undefined
                  "
                >
                  trace:{{ item.msg.trace_id.slice(0, 8) }}
                </RouterLink>
              </footer>
            </article>
          </div>
        </template>
        </div>

        <button
          v-if="showScrollBottomBtn"
          type="button"
          class="chat-scroll-bottom-btn"
          data-testid="chat-scroll-bottom-btn"
          @click="scrollToBottom(true, true)"
        >
          <AhIcon name="chevron-down" :size="14" />
          <span>{{ t('chat.scrollToBottom') }}</span>
        </button>
      </div>

      <!-- Composer & Quick-OCR Dropzone -->
      <div
        class="chat-composer-zone"
        :class="{ 'is-drag-over': isDragOver }"
        data-testid="chat-ocr-dropzone"
        @dragover="onDropzoneDragOver"
        @dragleave="onDropzoneDragLeave"
        @drop="onDropzoneDrop"
      >
        <input
          ref="ocrFileInputRef"
          type="file"
          accept=".png,.jpg,.jpeg,.webp,.pdf"
          class="sr-only-file-input"
          data-testid="chat-ocr-file-input"
          @change="onOcrFilePicked"
        />

        <!-- Pending Attachment Chips -->
        <div v-if="chatStore.pendingAttachments.length > 0" class="chat-attachment-row">
          <div
            v-for="(att, idx) in chatStore.pendingAttachments"
            :key="att.id"
            class="chat-attachment-chip"
            :data-testid="`chat-attachment-chip-${idx}`"
          >
            <div class="chat-attachment-info">
              <AhBadge variant="ocr" size="sm">OCR</AhBadge>
              <span class="chat-attachment-name">{{ att.filename }}</span>
              <span class="font-mono tabular-nums chat-attachment-stats">
                {{ Math.round((att.mean_confidence ?? 0) * 100) }}% · {{ att.char_count }} {{ t('common.chars') }}
              </span>
            </div>
            <div class="chat-attachment-actions">
              <button
                type="button"
                class="chat-chip-action"
                :class="{ 'is-kept': keptAttachmentIds[att.id] ?? true }"
                @click="toggleKeepAttachment(att)"
              >
                {{
                  (keptAttachmentIds[att.id] ?? true)
                    ? t('chat.keepAttached')
                    : t('chat.unattached')
                }}
              </button>
              <button
                type="button"
                class="chat-chip-action"
                :disabled="pinningAttachmentId === att.id"
                @click="handlePinAttachmentToContext(att)"
              >
                {{ t('chat.pinToContext') }}
              </button>
              <button
                type="button"
                class="chat-chip-remove"
                :aria-label="t('chat.removeAttachmentAria')"
                @click="handleRemovePendingAttachment(att.id)"
              >
                <AhIcon name="close" :size="12" />
              </button>
            </div>
          </div>
        </div>

        <div class="chat-composer-input-wrap">
          <AhTextarea
            v-model="composerText"
            data-testid="chat-input"
            :placeholder="t('chat.composerPlaceholder')"
            :rows="3"
            resize="none"
            @keydown="handleComposerKeydown"
          />
        </div>

        <div class="chat-composer-toolbar">
          <div class="chat-composer-left">
            <AhButton
              variant="secondary"
              size="sm"
              :loading="ocrUploading"
              @click="triggerOcrFilePicker"
            >
              <template #icon-left>
                <AhIcon name="upload" :size="14" />
              </template>
              {{ t('chat.attachQuickOcr') }}
            </AhButton>
            <span class="chat-composer-hint">{{ t('chat.composerHint') }}</span>
          </div>

          <div class="chat-composer-right">
            <AhButton
              v-if="chatStore.streaming"
              variant="danger"
              size="sm"
              data-testid="chat-stop-btn"
              @click="chatStore.stopStream()"
            >
              <template #icon-left>
                <AhIcon name="stop" :size="14" />
              </template>
              {{ t('chat.stopGenerating') }}
            </AhButton>
            <AhButton
              v-else
              variant="primary"
              size="sm"
              data-testid="chat-send-btn"
              :disabled="!composerText.trim()"
              @click="submitPrompt()"
            >
              <template #icon-left>
                <AhIcon name="play" :size="14" />
              </template>
              {{ t('chat.send') }}
            </AhButton>
          </div>
        </div>
      </div>
    </section>

    <!-- Right Collapsible Context & Live Trace Drawer -->
    <AhDrawer
      v-model:open="drawerOpen"
      :mode="isCompactViewport ? 'overlay' : 'inline'"
      :title="t('chat.drawerTitle')"
      side="right"
      width="360px"
      data-testid="chat-right-drawer"
    >
      <AhTabs v-model="drawerTab" :tabs="drawerTabs" variant="pill">
        <div v-if="drawerTab === 'context'" class="drawer-tab-body">
          <TokenBudgetBar :budget="activeBudget" compact />

          <div class="drawer-section">
            <div class="drawer-section-header">
              <span class="drawer-section-title">{{ t('chat.pinnedWikiOcr') }}</span>
              <span class="font-mono tabular-nums drawer-section-count">
                {{ pinnedAttachments.length }}
              </span>
            </div>

            <AhEmptyState
              v-if="pinnedAttachments.length === 0"
              icon="pin"
              :title="t('chat.noPinnedItems')"
              :description="t('chat.noPinnedDesc')"
              compact
            />

            <div v-else class="drawer-pin-list">
              <div v-for="att in pinnedAttachments" :key="att.id" class="drawer-pin-card">
                <div class="drawer-pin-top">
                  <AhBadge :variant="att.source_type === 'ocr' ? 'ocr' : att.source_type === 'wiki' ? 'wiki' : 'neutral'" size="sm">
                    {{ att.source_type }}
                  </AhBadge>
                  <span class="drawer-pin-title">{{ att.title }}</span>
                  <span class="font-mono tabular-nums drawer-pin-tok">
                    {{ att.token_estimate }} {{ t('common.tok') }}
                  </span>
                </div>
                <p class="drawer-pin-preview">{{ att.content }}</p>
                <div class="drawer-pin-actions">
                  <AhButton
                    size="sm"
                    variant="ghost"
                    :loading="unpinningAttachmentId === att.id"
                    @click="handleUnpinContextAttachment(att.id)"
                  >
                    {{ t('common.unpin') }}
                  </AhButton>
                </div>
              </div>
            </div>
          </div>

          <div class="drawer-section">
            <div class="drawer-section-header">
              <span class="drawer-section-title">{{ t('chat.systemPrompt') }}</span>
            </div>
            <p class="drawer-system-preview">
              {{ chatStore.activeContext?.system_prompt || t('chat.defaultSystemPrompt') }}
            </p>
          </div>

          <RouterLink to="/context" class="drawer-context-link">
            {{ t('chat.openContextManager') }}
          </RouterLink>
        </div>

        <div v-else class="drawer-tab-body">
          <AhEmptyState
            v-if="chatStore.liveSpans.length === 0"
            icon="monitoring"
            :title="t('chat.noLiveSpans')"
            :description="t('chat.noLiveSpansDesc')"
            compact
          />

          <div v-else class="drawer-span-list">
            <div v-for="span in chatStore.liveSpans" :key="span.id" class="drawer-span-card">
              <div class="drawer-span-header">
                <div class="drawer-span-left">
                  <AhStatusDot
                    :status="span.status === 'running' ? 'running' : span.status === 'error' ? 'error' : 'success'"
                    size="sm"
                  />
                  <span class="drawer-span-label">{{ span.label }}</span>
                </div>
                <span v-if="span.latencyMs !== undefined" class="font-mono tabular-nums drawer-span-ms">
                  {{ Math.round(span.latencyMs) }}ms
                </span>
              </div>

              <button
                v-if="span.detail !== undefined"
                type="button"
                class="drawer-span-toggle"
                @click="toggleSpanDetail(span.id)"
              >
                {{
                  expandedSpanDetail[span.id]
                    ? t('chat.hidePayload')
                    : t('chat.inspectPayload')
                }}
              </button>

              <AhJsonViewer
                v-if="span.detail !== undefined && expandedSpanDetail[span.id]"
                :value="span.detail"
                :label="t('chat.spanDetailLabel')"
                max-height="180px"
              />
            </div>
          </div>
        </div>
      </AhTabs>
    </AhDrawer>
  </div>
</template>

<style scoped>
.chat-studio {
  position: relative;
  display: flex;
  height: 100%;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  background-color: var(--bg-canvas);
}

.chat-session-strip {
  width: 240px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  background-color: var(--bg-surface);
  border-right: 1px solid var(--border-subtle);
}

.chat-session-strip.is-narrow-overlay {
  position: absolute;
  top: 0;
  left: 0;
  bottom: 0;
  z-index: 25;
  box-shadow: var(--shadow-md);
}

.chat-strip-header {
  padding: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}

.chat-session-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-2);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.chat-session-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.chat-session-item:hover {
  background-color: var(--bg-hover);
}

.chat-session-item.is-active {
  background-color: var(--bg-elevated);
  border-color: var(--accent-primary);
}

.chat-session-item-main {
  min-width: 0;
  flex: 1;
}

.chat-session-title {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-session-meta {
  display: flex;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-muted);
  margin-top: 2px;
}

.chat-session-delete-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  flex-shrink: 0;
}

.chat-session-delete-btn:hover {
  background-color: var(--status-error-soft);
  color: var(--status-error);
}

.chat-stage {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.chat-stage-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  flex-wrap: wrap;
}

.chat-stage-title-group {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  flex: 1;
}

.chat-stage-title-wrap {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.chat-stage-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-stage-controls {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.chat-mode-select-wrap,
.chat-llm-select-wrap {
  min-width: 170px;
}

.chat-rag-options-panel {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  padding: var(--space-2) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
}

.chat-rag-option-group {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

.chat-wiki-rewritten {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.chat-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-4);
  background-color: var(--status-error-soft);
  border-bottom: 1px solid var(--status-error);
  color: var(--text-primary);
  font-size: var(--text-sm);
}

.chat-error-content {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.chat-error-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

.chat-message-stage {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.chat-message-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.chat-scroll-bottom-btn {
  position: absolute;
  left: 50%;
  bottom: 14px;
  transform: translateX(-50%);
  z-index: 12;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-strong);
  background-color: var(--bg-elevated);
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-weight: 500;
  box-shadow: var(--shadow-md);
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, transform 140ms ease;
}

.chat-scroll-bottom-btn:hover {
  background-color: var(--bg-hover);
  border-color: var(--accent-primary);
  transform: translateX(-50%) translateY(-1px);
}

.chat-empty-wrap {
  margin: auto 0;
}

.chat-starter-chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
}

.chat-starter-chip {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-default);
  background-color: var(--bg-surface);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  transition: border-color 0.15s ease, color 0.15s ease;
}

.chat-starter-chip:hover {
  border-color: var(--accent-primary);
  color: var(--text-primary);
}

.chat-message-row {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.chat-message-row.is-user {
  align-items: flex-end;
}

.chat-user-bubble {
  max-width: min(720px, 88%);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-lg);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  color: var(--text-primary);
}

.chat-user-content {
  white-space: pre-wrap;
  font-size: var(--text-base);
}

.chat-user-meta {
  margin-top: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-muted);
  text-align: right;
}

.chat-assistant-card {
  width: 100%;
  min-width: 0;
  padding: var(--space-4);
  border-radius: var(--radius-lg);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.chat-trace-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.chat-trace-chip {
  padding: 0;
  border: none;
  background: transparent;
  cursor: pointer;
}

.chat-trace-panel {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.chat-trace-panel-title {
  font-weight: 600;
  color: var(--text-primary);
}

.chat-trace-reasoning {
  margin: 0;
  color: var(--text-secondary);
}

.chat-trace-targets {
  display: flex;
  gap: var(--space-2);
  color: var(--text-secondary);
}

.chat-trace-label {
  color: var(--text-muted);
}

.chat-wiki-hit-list,
.chat-tool-log-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.chat-wiki-hit,
.chat-tool-log-item {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.chat-wiki-hit.is-highlighted {
  border-color: var(--domain-wiki);
  background-color: var(--domain-wiki-soft);
}

.chat-wiki-hit-header,
.chat-tool-log-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  margin-bottom: var(--space-1);
}

.chat-wiki-hit-title {
  font-weight: 600;
  color: var(--text-primary);
}

.chat-wiki-hit-score,
.chat-tool-ms {
  color: var(--text-muted);
}

.chat-wiki-hit-snippet {
  margin: 0;
  color: var(--text-secondary);
  white-space: pre-wrap;
}

.chat-assistant-body {
  min-width: 0;
}

.chat-streaming-cursor {
  display: inline-flex;
  align-items: center;
  margin-top: var(--space-2);
  padding: 2px var(--space-2);
  border-radius: var(--radius-pill);
  background-color: var(--status-running-soft);
  color: var(--status-running);
  font-size: var(--text-xs);
  animation: pulseDot 1.2s ease-in-out infinite;
}

.chat-assistant-footer {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.chat-trace-link {
  color: var(--accent-primary-hover);
  text-decoration: none;
}

.chat-trace-link:hover {
  text-decoration: underline;
}

.chat-composer-zone {
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.chat-composer-zone.is-drag-over {
  background-color: var(--accent-primary-soft);
  border-top-color: var(--accent-primary);
}

.sr-only-file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}

.chat-attachment-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.chat-attachment-chip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  font-size: var(--text-xs);
}

.chat-attachment-info,
.chat-attachment-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.chat-attachment-name {
  font-weight: 500;
  color: var(--text-primary);
}

.chat-attachment-stats {
  color: var(--text-muted);
}

.chat-chip-action {
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-default);
  background-color: var(--bg-surface);
  color: var(--text-secondary);
  font-size: var(--text-xs);
}

.chat-chip-action.is-kept {
  border-color: var(--domain-ocr);
  color: var(--domain-ocr);
}

.chat-chip-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
}

.chat-chip-remove:hover {
  color: var(--status-error);
}

.chat-composer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.chat-composer-left {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.chat-composer-hint {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.drawer-tab-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  margin-top: var(--space-3);
}

.drawer-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.drawer-section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.drawer-section-title {
  font-size: var(--text-xs);
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
}

.drawer-section-count {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.drawer-pin-list,
.drawer-span-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.drawer-pin-card,
.drawer-span-card {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.drawer-pin-top,
.drawer-span-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.drawer-pin-title {
  flex: 1;
  min-width: 0;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drawer-pin-tok,
.drawer-span-ms {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.drawer-pin-preview {
  margin: 0;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.drawer-pin-actions {
  display: flex;
  justify-content: flex-end;
}

.drawer-system-preview {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: pre-wrap;
}

.drawer-context-link {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--accent-primary-hover);
}

.drawer-span-left {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.drawer-span-label {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
}

.drawer-span-toggle {
  align-self: flex-start;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--accent-primary-hover);
  font-size: var(--text-xs);
}

.chat-skeleton-stack,
.chat-skeleton-messages {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.chat-skeleton-row {
  height: 44px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
}

.chat-skeleton-bubble {
  height: 76px;
  border-radius: var(--radius-lg);
  background-color: var(--bg-elevated);
}

.chat-skeleton-bubble.is-user {
  width: 55%;
  align-self: flex-end;
}

@keyframes pulseDot {
  0%,
  100% {
    opacity: 0.7;
  }
  50% {
    opacity: 1;
  }
}
</style>
