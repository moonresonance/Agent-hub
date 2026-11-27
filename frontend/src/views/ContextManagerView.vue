<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { sessionsApi } from '@/api/endpoints';
import type {
  AttachmentSourceType,
  SessionContextResponse,
  SessionSummary,
} from '@/api/types';
import TokenBudgetBar from '@/components/domain/TokenBudgetBar.vue';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhModal from '@/components/ui/AhModal.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhTabs, { type TabItem } from '@/components/ui/AhTabs.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import { useChatStore } from '@/stores/chat';
import { useNotificationStore } from '@/stores/notifications';
import { t } from '@/i18n';

const chatStore = useChatStore();
const notify = useNotificationStore();

const sessions = ref<SessionSummary[]>([]);
const selectedSessionId = ref<string>('');
const contextData = ref<SessionContextResponse | null>(null);
const loadingSessions = ref(false);
const loadingContext = ref(false);
const errorBanner = ref<string | null>(null);

const activeTab = ref<'system' | 'pinned' | 'turns'>('system');
const draftSystemPrompt = ref('');
const draftSummary = ref('');
const draftMaxTokens = ref('16000');
const savingSystem = ref(false);
const compacting = ref(false);

const pinModalOpen = ref(false);
const pinTitle = ref('');
const pinSourceType = ref<AttachmentSourceType>('custom');
const pinContent = ref('');
const addingPin = ref(false);
const expandedAttachmentIds = ref<Record<string, boolean>>({});
const togglingPinId = ref<string | null>(null);
const deletingAttachmentId = ref<string | null>(null);
const deletingMessageId = ref<string | null>(null);

const sessionOptions = computed<SelectOption[]>(() =>
  sessions.value.map((s) => ({
    value: s.id,
    label: s.title || t('context.untitledSession'),
  })),
);

const workspaceTabs = computed<TabItem[]>(() => [
  { id: 'system', label: t('context.tab.system'), testId: 'ctx-tab-system' },
  {
    id: 'pinned',
    label: t('context.tab.pinned'),
    count: contextData.value?.attachments.length ?? 0,
    testId: 'ctx-tab-pinned',
  },
  {
    id: 'turns',
    label: t('context.tab.turns'),
    count: contextData.value?.messages.length ?? 0,
    testId: 'ctx-tab-turns',
  },
]);

const usedPct = computed(() => {
  const b = contextData.value?.budget;
  if (!b || b.max_tokens <= 0) return 0;
  return Math.round((b.total_used / b.max_tokens) * 100);
});

const sourceTypeOptions = computed<SelectOption[]>(() => [
  { value: 'custom', label: t('context.source.custom') },
  { value: 'wiki', label: t('context.source.wiki') },
  { value: 'ocr', label: t('context.source.ocr') },
]);

function syncChatStoreIfActive(ctx: SessionContextResponse): void {
  if (chatStore.activeSessionId === ctx.session.id) {
    chatStore.activeContext = ctx;
    chatStore.messages = [...ctx.messages];
  }
  chatStore.sessions = [...sessions.value];
}

function hydrateDrafts(ctx: SessionContextResponse): void {
  draftSystemPrompt.value = ctx.system_prompt ?? '';
  draftSummary.value = ctx.summary ?? '';
  draftMaxTokens.value = String(ctx.budget?.max_tokens ?? ctx.session?.max_tokens ?? 16000);
}

let loadContextSeq = 0;
let loadSessionsSeq = 0;
let sessionMutationSeq = 0;
const deletingSessionIds = new Set<string>();
const deletedSessionIds = new Set<string>();

async function loadSessionContext(sessionId: string): Promise<void> {
  const seq = ++loadContextSeq;
  if (!sessionId) {
    contextData.value = null;
    loadingContext.value = false;
    return;
  }
  loadingContext.value = true;
  errorBanner.value = null;
  try {
    const ctx = await sessionsApi.getContext(sessionId);
    if (seq !== loadContextSeq || selectedSessionId.value !== sessionId) {
      return;
    }
    contextData.value = ctx;
    hydrateDrafts(ctx);
    syncChatStoreIfActive(ctx);
  } catch (err) {
    if (seq === loadContextSeq && selectedSessionId.value === sessionId) {
      errorBanner.value = err instanceof Error ? err.message : t('context.err.loadContext');
    }
  } finally {
    if (seq === loadContextSeq) {
      loadingContext.value = false;
    }
  }
}

async function loadSessions(): Promise<void> {
  const seq = ++loadSessionsSeq;
  loadingSessions.value = true;
  errorBanner.value = null;
  const mutSeqAtStart = sessionMutationSeq;
  try {
    const list = await sessionsApi.list();
    if (seq !== loadSessionsSeq) {
      return;
    }
    const filtered = list.filter(
      (s) => !deletingSessionIds.has(s.id) && !deletedSessionIds.has(s.id),
    );
    const existingExtras =
      mutSeqAtStart === sessionMutationSeq
        ? []
        : sessions.value.filter(
            (s) =>
              !deletingSessionIds.has(s.id) &&
              !deletedSessionIds.has(s.id) &&
              !filtered.some((item) => item.id === s.id),
          );
    const merged = [...existingExtras, ...filtered];
    sessions.value = merged;
    chatStore.sessions = [...merged];

    if (
      mutSeqAtStart !== sessionMutationSeq &&
      selectedSessionId.value &&
      merged.some((s) => s.id === selectedSessionId.value)
    ) {
      return;
    }

    const preferredId =
      (selectedSessionId.value && merged.some((s) => s.id === selectedSessionId.value)
        ? selectedSessionId.value
        : null) ??
      (chatStore.activeSessionId && merged.some((s) => s.id === chatStore.activeSessionId)
        ? chatStore.activeSessionId
        : null) ??
      merged[0]?.id ??
      '';

    selectedSessionId.value = preferredId;
    if (preferredId) {
      await loadSessionContext(preferredId);
    } else {
      contextData.value = null;
    }
  } catch (err) {
    if (seq === loadSessionsSeq) {
      errorBanner.value = err instanceof Error ? err.message : t('context.err.listSessions');
    }
  } finally {
    if (seq === loadSessionsSeq) {
      loadingSessions.value = false;
    }
  }
}

async function handleSelectSession(id: string): Promise<void> {
  if (!id) return;
  sessionMutationSeq += 1;
  selectedSessionId.value = id;
  await loadSessionContext(id);
}

async function handleCreateSession(): Promise<void> {
  errorBanner.value = null;
  try {
    const created = await sessionsApi.create({
      title: t('context.newSessionTitle', { n: sessions.value.length + 1 }),
    });
    deletedSessionIds.delete(created.id);
    sessionMutationSeq += 1;
    sessions.value = [created, ...sessions.value.filter((s) => s.id !== created.id)];
    chatStore.sessions = [...sessions.value];
    selectedSessionId.value = created.id;
    await loadSessionContext(created.id);
    notify.success(t('context.notify.sessionCreated'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.createSession');
  }
}

async function handleDeleteSession(id: string): Promise<void> {
  errorBanner.value = null;
  deletingSessionIds.add(id);
  sessionMutationSeq += 1;
  try {
    if (chatStore.activeSessionId === id && chatStore.streaming) {
      chatStore.stopStream();
    }
    await sessionsApi.remove(id);
    deletedSessionIds.add(id);
    sessions.value = sessions.value.filter((s) => s.id !== id);
    chatStore.sessions = [...sessions.value];
    if (chatStore.activeSessionId === id) {
      chatStore.activeSessionId = null;
      chatStore.activeContext = null;
      chatStore.messages = [];
      chatStore.liveSpans = [];
    }
    if (selectedSessionId.value === id) {
      const nextId = sessions.value[0]?.id ?? '';
      selectedSessionId.value = nextId;
      if (nextId) {
        await loadSessionContext(nextId);
      } else {
        contextData.value = null;
      }
    }
    notify.info(t('context.notify.sessionDeleted'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.deleteSession');
  } finally {
    deletingSessionIds.delete(id);
  }
}

async function handleSaveSystemContext(): Promise<void> {
  if (!selectedSessionId.value) return;
  const parsedMax = Number(draftMaxTokens.value);
  if (!Number.isFinite(parsedMax) || parsedMax < 64) {
    errorBanner.value = t('context.err.minMaxTokens');
    return;
  }
  savingSystem.value = true;
  errorBanner.value = null;
  try {
    const updated = await sessionsApi.updateContext(selectedSessionId.value, {
      system_prompt: draftSystemPrompt.value,
      summary: draftSummary.value,
      max_tokens: Math.round(parsedMax),
    });
    contextData.value = updated;
    hydrateDrafts(updated);
    syncChatStoreIfActive(updated);
    notify.success(t('context.notify.saved'));
  } catch (err) {
    // Preserve unsaved prompt/summary edits on error
    errorBanner.value = err instanceof Error ? err.message : t('context.err.updateFailed');
  } finally {
    savingSystem.value = false;
  }
}

async function handleCompact(): Promise<void> {
  if (!selectedSessionId.value) return;
  compacting.value = true;
  errorBanner.value = null;
  try {
    const res = await sessionsApi.compact(selectedSessionId.value);
    if (contextData.value) {
      contextData.value = {
        ...contextData.value,
        summary: res.summary,
        budget: res.budget,
      };
      draftSummary.value = res.summary;
    }
    await loadSessionContext(selectedSessionId.value);
    notify.success(t('context.notify.compacted', { count: res.compacted_turns }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.compactFailed');
  } finally {
    compacting.value = false;
  }
}

function openPinModal(): void {
  pinTitle.value = '';
  pinSourceType.value = 'custom';
  pinContent.value = '';
  pinModalOpen.value = true;
}

async function handleAddPinnedArtifact(): Promise<void> {
  if (!selectedSessionId.value || !pinTitle.value.trim() || !pinContent.value.trim()) return;
  addingPin.value = true;
  errorBanner.value = null;
  try {
    await sessionsApi.addAttachment(selectedSessionId.value, {
      source_type: pinSourceType.value,
      title: pinTitle.value.trim(),
      content: pinContent.value,
      is_pinned: true,
    });
    pinModalOpen.value = false;
    await loadSessionContext(selectedSessionId.value);
    notify.success(t('context.notify.pinnedAdded'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.addAttachment');
  } finally {
    addingPin.value = false;
  }
}

async function handleTogglePin(attId: string, currentlyPinned: boolean): Promise<void> {
  if (!selectedSessionId.value) return;
  togglingPinId.value = attId;
  errorBanner.value = null;
  try {
    await sessionsApi.toggleAttachmentPin(selectedSessionId.value, attId, !currentlyPinned);
    await loadSessionContext(selectedSessionId.value);
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.togglePin');
  } finally {
    togglingPinId.value = null;
  }
}

async function handleDeleteAttachment(attId: string): Promise<void> {
  if (!selectedSessionId.value) return;
  deletingAttachmentId.value = attId;
  errorBanner.value = null;
  try {
    await sessionsApi.deleteAttachment(selectedSessionId.value, attId);
    await loadSessionContext(selectedSessionId.value);
    notify.info(t('context.notify.attachmentRemoved'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.deleteAttachment');
  } finally {
    deletingAttachmentId.value = null;
  }
}

async function handleDeleteTurn(msgId: string): Promise<void> {
  if (!selectedSessionId.value) return;
  deletingMessageId.value = msgId;
  errorBanner.value = null;
  try {
    await sessionsApi.deleteMessage(selectedSessionId.value, msgId);
    await loadSessionContext(selectedSessionId.value);
    notify.info(t('context.notify.turnDeleted'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('context.err.deleteTurn');
  } finally {
    deletingMessageId.value = null;
  }
}

function togglePreview(attId: string): void {
  expandedAttachmentIds.value = {
    ...expandedAttachmentIds.value,
    [attId]: !expandedAttachmentIds.value[attId],
  };
}

onMounted(() => {
  void loadSessions();
});
</script>

<template>
  <div class="context-view">
    <div class="pane-split context-split">
      <!-- Left Session List (250px) -->
      <AhCard :title="t('context.sessions')" padding="sm" class="ctx-session-card">
        <template #actions>
          <AhButton size="sm" variant="primary" @click="handleCreateSession">
            <template #icon-left>
              <AhIcon name="plus" :size="13" />
            </template>
            {{ t('context.new') }}
          </AhButton>
        </template>

        <div v-if="loadingSessions && sessions.length === 0" class="ctx-skeleton-stack">
          <div v-for="n in 4" :key="n" class="ctx-skeleton-row" />
        </div>

        <AhEmptyState
          v-else-if="sessions.length === 0"
          icon="context"
          :title="t('context.noSessions')"
          :description="t('context.noSessionsDesc')"
          compact
        />

        <div v-else class="ctx-session-list">
          <div
            v-for="session in sessions"
            :key="session.id"
            class="ctx-session-item"
            :class="{ 'is-active': session.id === selectedSessionId }"
            :data-testid="`ctx-session-item-${session.id}`"
            role="button"
            tabindex="0"
            @click="handleSelectSession(session.id)"
            @keydown.enter="handleSelectSession(session.id)"
          >
            <div class="ctx-session-main">
              <div class="ctx-session-title">{{ session.title || t('context.untitledSession') }}</div>
              <div class="ctx-session-sub font-mono tabular-nums">
                <span>{{ t('context.maxBadge', { max: session.max_tokens }) }}</span>
                <span v-if="session.message_count !== undefined">
                  {{ t('context.turnsSuffix', { count: session.message_count }) }}
                </span>
              </div>
            </div>
            <button
              type="button"
              class="ctx-session-del"
              :aria-label="t('context.deleteSessionAria')"
              @click.stop="handleDeleteSession(session.id)"
            >
              <AhIcon name="trash" :size="13" />
            </button>
          </div>
        </div>
      </AhCard>

      <!-- Right Context Workspace -->
      <div class="ctx-workspace">
        <div v-if="errorBanner" class="ctx-error-banner" role="alert">
          <span>{{ errorBanner }}</span>
          <AhButton size="sm" variant="ghost" @click="errorBanner = null">{{ t('common.dismiss') }}</AhButton>
        </div>

        <!-- Top Budget & Switcher Card -->
        <AhCard padding="md">
          <template #header>
            <div class="ctx-budget-header">
              <div class="ctx-select-wrap">
                <AhSelect
                  :model-value="selectedSessionId"
                  :options="sessionOptions"
                  :placeholder="t('context.selectSessionPlaceholder')"
                  data-testid="ctx-session-select"
                  :aria-label="t('context.activeSessionAria')"
                  @update:model-value="handleSelectSession"
                />
              </div>

              <div class="ctx-budget-actions">
                <span
                  v-if="contextData"
                  class="ctx-token-used font-mono tabular-nums"
                  data-testid="ctx-token-used"
                >
                  {{ contextData.budget.total_used }} / {{ contextData.budget.max_tokens }} ({{ usedPct }}%)
                </span>

                <AhButton
                  variant="secondary"
                  size="sm"
                  data-testid="ctx-compact-btn"
                  :loading="compacting"
                  :disabled="!selectedSessionId || compacting"
                  @click="handleCompact"
                >
                  <template #icon-left>
                    <AhIcon name="refresh" :size="13" />
                  </template>
                  {{ compacting ? t('context.compacting') : t('context.compactHistory') }}
                </AhButton>
              </div>
            </div>
          </template>

          <div v-if="loadingContext" class="ctx-skeleton-bar" />
          <div v-else-if="contextData" data-testid="ctx-token-bar">
            <TokenBudgetBar :budget="contextData.budget" />
          </div>
          <AhEmptyState
            v-else
            icon="context"
            :title="t('context.emptyTitle')"
            :description="t('context.emptyDesc')"
            compact
          />
        </AhCard>

        <!-- Workspace Tabs -->
        <AhCard v-if="contextData" padding="md">
          <AhTabs v-model="activeTab" :tabs="workspaceTabs">
            <!-- Tab 1: System & Summary -->
            <div v-if="activeTab === 'system'" class="ctx-tab-panel">
              <div class="ctx-form-grid">
                <AhTextarea
                  v-model="draftSystemPrompt"
                  :label="t('context.systemPrompt')"
                  :rows="5"
                  :placeholder="t('context.systemPromptPlaceholder')"
                  data-testid="ctx-system-prompt-input"
                />

                <div class="ctx-meta-row">
                  <AhInput
                    v-model="draftMaxTokens"
                    :label="t('context.maxContextTokens')"
                    type="number"
                    mono
                  />
                  <div class="ctx-compaction-meta font-mono tabular-nums">
                    <span>{{ t('context.compactionsCount', { count: contextData.session.compaction_count }) }}</span>
                    <span v-if="contextData.session.last_compacted_at">
                      {{ t('context.lastCompacted', { time: contextData.session.last_compacted_at }) }}
                    </span>
                  </div>
                </div>

                <AhTextarea
                  v-model="draftSummary"
                  :label="t('context.compactedSummary')"
                  :rows="4"
                  :placeholder="t('context.compactedSummaryPlaceholder')"
                />

                <div class="ctx-form-actions">
                  <AhButton
                    variant="primary"
                    size="sm"
                    data-testid="ctx-save-system-btn"
                    :loading="savingSystem"
                    @click="handleSaveSystemContext"
                  >
                    {{ t('context.saveSystemSummary') }}
                  </AhButton>
                </div>
              </div>
            </div>

            <!-- Tab 2: Pinned Artifacts -->
            <div v-else-if="activeTab === 'pinned'" class="ctx-tab-panel">
              <div class="ctx-panel-toolbar">
                <span class="ctx-panel-desc">
                  {{ t('context.pinnedNote') }}
                </span>
                <AhButton
                  variant="primary"
                  size="sm"
                  data-testid="ctx-pin-add-btn"
                  @click="openPinModal"
                >
                  <template #icon-left>
                    <AhIcon name="plus" :size="13" />
                  </template>
                  {{ t('context.addCustomContext') }}
                </AhButton>
              </div>

              <div class="ctx-pinned-list" data-testid="ctx-pinned-list">
                <AhEmptyState
                  v-if="contextData.attachments.length === 0"
                  icon="pin"
                  :title="t('context.noPinnedTitle')"
                  :description="t('context.noPinnedDesc')"
                  compact
                />

                <div
                  v-for="att in contextData.attachments"
                  :key="att.id"
                  class="ctx-pinned-item"
                  :data-testid="`ctx-pinned-item-${att.id}`"
                >
                  <div class="ctx-pinned-top">
                    <div class="ctx-pinned-title-group">
                      <AhBadge
                        :variant="
                          att.source_type === 'wiki'
                            ? 'wiki'
                            : att.source_type === 'ocr'
                              ? 'ocr'
                              : 'neutral'
                        "
                        size="sm"
                      >
                        {{ att.source_type }}
                      </AhBadge>
                      <span class="ctx-pinned-title">{{ att.title }}</span>
                      <AhBadge v-if="att.is_pinned" variant="success" size="sm">
                        {{ t('common.pinned') }}
                      </AhBadge>
                      <AhBadge v-else variant="neutral" size="sm">
                        {{ t('common.unpinned') }}
                      </AhBadge>
                    </div>

                    <div class="ctx-pinned-actions">
                      <span class="font-mono tabular-nums ctx-tok-badge">
                        {{ att.token_estimate }} {{ t('common.tok') }}
                      </span>
                      <AhButton size="sm" variant="ghost" @click="togglePreview(att.id)">
                        {{ expandedAttachmentIds[att.id] ? t('common.hide') : t('common.preview') }}
                      </AhButton>
                      <AhButton
                        size="sm"
                        variant="secondary"
                        :data-testid="`ctx-unpin-${att.id}`"
                        :loading="togglingPinId === att.id"
                        @click="handleTogglePin(att.id, att.is_pinned)"
                      >
                        {{ att.is_pinned ? t('common.unpin') : t('common.pin') }}
                      </AhButton>
                      <AhButton
                        size="sm"
                        variant="danger"
                        :loading="deletingAttachmentId === att.id"
                        @click="handleDeleteAttachment(att.id)"
                      >
                        {{ t('common.delete') }}
                      </AhButton>
                    </div>
                  </div>

                  <pre v-if="expandedAttachmentIds[att.id]" class="ctx-pinned-content">{{ att.content }}</pre>
                </div>
              </div>
            </div>

            <!-- Tab 3: Turn History -->
            <div v-else class="ctx-tab-panel">
              <div class="ctx-turn-list" data-testid="ctx-turn-list">
                <AhEmptyState
                  v-if="contextData.messages.length === 0"
                  icon="chat"
                  :title="t('context.noTurnsTitle')"
                  :description="t('context.noTurnsDesc')"
                  compact
                />

                <div
                  v-for="(msg, idx) in contextData.messages"
                  :key="msg.id"
                  class="ctx-turn-item"
                  :data-testid="`ctx-turn-item-${idx}`"
                >
                  <div class="ctx-turn-top">
                    <div class="ctx-turn-badges">
                      <AhBadge
                        :variant="msg.role === 'user' ? 'primary' : msg.role === 'assistant' ? 'info' : 'neutral'"
                        size="sm"
                      >
                        {{ msg.role }}
                      </AhBadge>
                      <span class="font-mono tabular-nums ctx-tok-badge">
                        {{ msg.token_estimate }} {{ t('common.tok') }}
                      </span>
                      <AhBadge v-if="msg.in_window !== false" variant="success" size="sm">
                        {{ t('context.inWindow') }}
                      </AhBadge>
                      <AhBadge v-if="msg.is_compacted" variant="warning" size="sm">
                        {{ t('context.compacted') }}
                      </AhBadge>
                    </div>

                    <AhButton
                      size="sm"
                      variant="ghost"
                      :data-testid="`ctx-turn-delete-${idx}`"
                      :loading="deletingMessageId === msg.id"
                      @click="handleDeleteTurn(msg.id)"
                    >
                      <template #icon-left>
                        <AhIcon name="trash" :size="13" />
                      </template>
                      {{ t('context.deleteTurn') }}
                    </AhButton>
                  </div>
                  <div class="ctx-turn-content wrap-anywhere">{{ msg.content }}</div>
                </div>
              </div>
            </div>
          </AhTabs>
        </AhCard>
      </div>
    </div>

    <!-- Add Custom Context Modal -->
    <AhModal
      v-model:open="pinModalOpen"
      :title="t('context.modalTitle')"
      :subtitle="t('context.modalSubtitle')"
    >
      <div class="ctx-modal-form">
        <AhInput
          v-model="pinTitle"
          :label="t('context.fieldTitle')"
          :placeholder="t('context.fieldTitlePlaceholder')"
          required
        />
        <AhSelect
          v-model="pinSourceType"
          :label="t('context.fieldSourceType')"
          :options="sourceTypeOptions"
        />
        <AhTextarea
          v-model="pinContent"
          :label="t('context.fieldContent')"
          :rows="6"
          :placeholder="t('context.fieldContentPlaceholder')"
          required
        />
      </div>

      <template #footer>
        <div class="ctx-modal-footer">
          <AhButton variant="ghost" @click="pinModalOpen = false">{{ t('common.cancel') }}</AhButton>
          <AhButton
            variant="primary"
            :loading="addingPin"
            :disabled="!pinTitle.trim() || !pinContent.trim()"
            @click="handleAddPinnedArtifact"
          >
            {{ t('context.pinContext') }}
          </AhButton>
        </div>
      </template>
    </AhModal>
  </div>
</template>

<style scoped>
.context-view {
  padding: var(--space-4);
  min-width: 0;
}

.context-split {
  grid-template-columns: 250px minmax(0, 1fr);
  align-items: start;
}

.ctx-session-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.ctx-session-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  cursor: pointer;
}

.ctx-session-item:hover {
  background-color: var(--bg-hover);
}

.ctx-session-item.is-active {
  background-color: var(--bg-elevated);
  border-color: var(--accent-primary);
}

.ctx-session-main {
  min-width: 0;
  flex: 1;
}

.ctx-session-title {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-session-sub {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.ctx-session-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
}

.ctx-session-del:hover {
  background-color: var(--status-error-soft);
  color: var(--status-error);
}

.ctx-workspace {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

.ctx-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
  color: var(--text-primary);
  font-size: var(--text-sm);
}

.ctx-budget-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  width: 100%;
  flex-wrap: wrap;
}

.ctx-select-wrap {
  min-width: 220px;
  flex: 1;
}

.ctx-budget-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.ctx-token-used {
  font-size: var(--text-sm);
  color: var(--text-primary);
}

.ctx-tab-panel {
  margin-top: var(--space-4);
}

.ctx-form-grid {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ctx-meta-row {
  display: grid;
  grid-template-columns: minmax(160px, 220px) minmax(0, 1fr);
  gap: var(--space-3);
  align-items: end;
}

.ctx-compaction-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-muted);
  padding-bottom: var(--space-2);
}

.ctx-form-actions {
  display: flex;
  justify-content: flex-end;
}

.ctx-panel-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
  flex-wrap: wrap;
}

.ctx-panel-desc {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ctx-pinned-list,
.ctx-turn-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ctx-pinned-item,
.ctx-turn-item {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.ctx-pinned-top,
.ctx-turn-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.ctx-pinned-title-group,
.ctx-pinned-actions,
.ctx-turn-badges {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.ctx-pinned-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.ctx-tok-badge {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.ctx-pinned-content {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: pre-wrap;
  max-height: 220px;
  overflow-y: auto;
}

.ctx-turn-content {
  font-size: var(--text-sm);
  color: var(--text-primary);
  white-space: pre-wrap;
}

.ctx-modal-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.ctx-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}

.ctx-skeleton-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.ctx-skeleton-row {
  height: 44px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
}

.ctx-skeleton-bar {
  height: 56px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
}

@media (max-width: 767px) {
  .ctx-meta-row {
    grid-template-columns: 1fr;
  }
}
</style>
