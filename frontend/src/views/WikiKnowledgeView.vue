<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { RouterLink } from 'vue-router';
import { sessionsApi, wikiApi } from '@/api/endpoints';
import { t } from '@/i18n';
import type {
  WikiChunk,
  WikiDocument,
  WikiSearchHit,
  WikiSearchMode,
  WikiSearchRequest,
  WikiSourceType,
} from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhModal from '@/components/ui/AhModal.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import AhTabs, { type TabItem } from '@/components/ui/AhTabs.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import { useChatStore } from '@/stores/chat';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';

const systemStore = useSystemStore();
const chatStore = useChatStore();
const notify = useNotificationStore();

const documents = ref<WikiDocument[]>([]);
const selectedDocId = ref<string>('');
const chunks = ref<WikiChunk[]>([]);
const loadingDocs = ref(false);
const loadingChunks = ref(false);
const reindexing = ref(false);
const errorBanner = ref<string | null>(null);

const ingestModalOpen = ref(false);
const ingestTitle = ref('');
const ingestSourceType = ref<WikiSourceType>('markdown');
const ingestTagsText = ref('');
const ingestContent = ref('');
const ingesting = ref(false);
const uploadingFile = ref(false);
const fileInputRef = ref<HTMLInputElement | null>(null);

const activeTab = ref<'search' | 'chunks'>('search');
const searchQuery = ref('');
const searchMode = ref<WikiSearchMode>('hybrid');
const searchTopK = ref('5');
const filterTagsText = ref('');
const filterSourceType = ref('');
const filterDocId = ref('');
const hybridAlpha = ref('0.5');
const useQueryRewrite = ref(false);
const rewriteProfileId = ref('');
const rewriteSessionId = ref('');
const useRerank = ref(false);
const rerankProfileId = ref('');
const rerankTopN = ref('');
const searching = ref(false);
const searchExecuted = ref(false);
const searchHits = ref<WikiSearchHit[]>([]);
const rewrittenQueries = ref<string[]>([]);
const rerankMeta = ref<{
  rerank_profile_id?: string | null;
  rerank_provider?: string | null;
  rerank_model?: string | null;
} | null>(null);
const pinningHitIdx = ref<number | null>(null);

const showTokenizedPreview = ref(false);

const sourceTypeOptions = computed<SelectOption[]>(() => [
  { value: 'markdown', label: t('wiki.source.markdown') },
  { value: 'text', label: t('wiki.source.text') },
  { value: 'manual', label: t('wiki.source.manual') },
]);

const filterSourceOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('wiki.filterSourceAll') },
  { value: 'manual', label: t('wiki.source.manual') },
  { value: 'markdown', label: t('wiki.source.markdown') },
  { value: 'text', label: t('wiki.source.text') },
  { value: 'ocr', label: t('wiki.source.ocr') },
  { value: 'file', label: t('wiki.source.file') },
]);

const filterDocOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('wiki.filterDocAll') },
  ...documents.value.map((d) => ({
    value: resolveDocId(d),
    label: d.title,
  })),
]);

const searchModeOptions = computed<SelectOption[]>(() => [
  { value: 'hybrid', label: t('wiki.mode.hybrid') },
  { value: 'fts', label: t('wiki.mode.fts') },
  { value: 'vector', label: t('wiki.mode.vector') },
]);

const rewriteProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('wiki.rewriteProfileActive') },
  ...(systemStore.providers?.llm_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

const rewriteSessionOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('wiki.rewriteSessionNone') },
  ...chatStore.sessions.map((s) => ({
    value: s.id,
    label: s.title || s.id.slice(0, 8),
  })),
]);

const rerankProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('wiki.rerankProfileActive') },
  ...(systemStore.providers?.rerank_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

const vecWeightNum = computed(() => {
  const n = Number(hybridAlpha.value);
  return Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : 0.5;
});
const ftsWeightStr = computed(() => (1 - vecWeightNum.value).toFixed(2));
const vecWeightStr = computed(() => vecWeightNum.value.toFixed(2));

const workspaceTabs = computed<TabItem[]>(() => [
  { id: 'search', label: t('wiki.tabSearch'), testId: 'wiki-tab-search' },
  {
    id: 'chunks',
    label: t('wiki.tabChunks'),
    count: chunks.value.length,
    testId: 'wiki-tab-chunks',
  },
]);

const activeEmbeddingModel = computed(
  () => systemStore.activeEmbeddingProfile?.model ?? '',
);

const mismatchedEmbeddingDocs = computed(() => {
  const activeModel = activeEmbeddingModel.value;
  if (!activeModel) return false;
  return documents.value.some(
    (doc) => Boolean(doc.embedding_model) && doc.embedding_model !== activeModel,
  );
});

const showReindexAdvisory = computed(
  () => systemStore.embeddingReindexNeeded || mismatchedEmbeddingDocs.value,
);

const maxRrfInHits = computed(() =>
  Math.max(0.0328, ...searchHits.value.map((h) => h.rrf_score || 0)),
);

function resolveDocId(doc: WikiDocument): string {
  return doc.id || doc.document_id || '';
}

function clamp01(val: unknown): number {
  const num = Number(val);
  if (!Number.isFinite(num) || num <= 0) return 0;
  return Math.min(1, num);
}

function rrfBarPct(score: number): number {
  const denom = maxRrfInHits.value || 0.0328;
  return Math.min(100, Math.max(0, (clamp01(score) / denom) * 100));
}

function hasChunkEmbedding(chunk: WikiChunk): boolean {
  if (chunk.has_embedding !== undefined) return chunk.has_embedding;
  return Boolean(chunk.embedding_model) || (chunk.embedding_dim ?? 0) > 0;
}

function clientTokenizePreview(text: string): string {
  const tokens: string[] = [];
  let asciiBuf = '';
  const cjkRun: string[] = [];

  const flushAscii = () => {
    if (asciiBuf) {
      tokens.push(asciiBuf.toLowerCase());
      asciiBuf = '';
    }
  };

  const flushCjk = () => {
    if (cjkRun.length === 0) return;
    for (let i = 0; i < cjkRun.length; i += 1) {
      tokens.push(cjkRun[i]);
      if (i + 1 < cjkRun.length) {
        tokens.push(cjkRun[i] + cjkRun[i + 1]);
      }
    }
    cjkRun.length = 0;
  };

  for (const ch of text) {
    if (/[\u4e00-\u9fff]/.test(ch)) {
      flushAscii();
      cjkRun.push(ch);
    } else if (/[a-zA-Z0-9_-]/.test(ch)) {
      flushCjk();
      asciiBuf += ch;
    } else {
      flushAscii();
      flushCjk();
    }
  }
  flushAscii();
  flushCjk();
  return tokens.join(' ');
}

async function loadChunks(docId: string): Promise<void> {
  if (!docId) {
    chunks.value = [];
    return;
  }
  loadingChunks.value = true;
  try {
    chunks.value = await wikiApi.getDocumentChunks(docId);
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.loadChunks');
  } finally {
    loadingChunks.value = false;
  }
}

async function loadDocuments(): Promise<void> {
  loadingDocs.value = true;
  errorBanner.value = null;
  try {
    const list = await wikiApi.listDocuments();
    documents.value = list;
    const nextId =
      (selectedDocId.value && list.some((d) => resolveDocId(d) === selectedDocId.value)
        ? selectedDocId.value
        : null) ??
      (list[0] ? resolveDocId(list[0]) : '');
    selectedDocId.value = nextId;
    if (nextId) {
      await loadChunks(nextId);
    } else {
      chunks.value = [];
    }
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.loadDocs');
  } finally {
    loadingDocs.value = false;
  }
}

async function handleSelectDoc(doc: WikiDocument): Promise<void> {
  const id = resolveDocId(doc);
  if (!id) return;
  selectedDocId.value = id;
  await loadChunks(id);
}

function openIngestModal(): void {
  ingestTitle.value = '';
  ingestSourceType.value = 'markdown';
  ingestTagsText.value = '';
  ingestContent.value = '';
  ingestModalOpen.value = true;
}

async function handleIngestText(): Promise<void> {
  if (!ingestTitle.value.trim() || !ingestContent.value.trim()) return;
  ingesting.value = true;
  errorBanner.value = null;
  try {
    const tags = ingestTagsText.value
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean);
    const created = await wikiApi.ingestText({
      title: ingestTitle.value.trim(),
      content: ingestContent.value,
      source_type: ingestSourceType.value,
      tags,
    });
    ingestModalOpen.value = false;
    const createdId = resolveDocId(created);
    await loadDocuments();
    if (createdId) {
      selectedDocId.value = createdId;
      await loadChunks(createdId);
    }
    notify.success(t('wiki.notify.ingested', { title: created.title || ingestTitle.value }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.ingestFailed');
  } finally {
    ingesting.value = false;
  }
}

function triggerFileUpload(): void {
  fileInputRef.value?.click();
}

async function onFileSelected(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  uploadingFile.value = true;
  errorBanner.value = null;
  try {
    const created = await wikiApi.ingestFile(file);
    const createdId = resolveDocId(created);
    await loadDocuments();
    if (createdId) {
      selectedDocId.value = createdId;
      await loadChunks(createdId);
    }
    notify.success(t('wiki.notify.uploaded', { name: file.name }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.uploadFailed');
  } finally {
    uploadingFile.value = false;
    input.value = '';
  }
}

async function handleDeleteDoc(doc: WikiDocument): Promise<void> {
  const id = resolveDocId(doc);
  if (!id) return;
  errorBanner.value = null;
  try {
    await wikiApi.deleteDocument(id);
    documents.value = documents.value.filter((d) => resolveDocId(d) !== id);
    if (selectedDocId.value === id) {
      const next = documents.value[0];
      const nextId = next ? resolveDocId(next) : '';
      selectedDocId.value = nextId;
      if (nextId) {
        await loadChunks(nextId);
      } else {
        chunks.value = [];
      }
    }
    notify.info(t('wiki.notify.deleted'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.deleteFailed');
  }
}

async function handleReindex(): Promise<void> {
  reindexing.value = true;
  errorBanner.value = null;
  try {
    const res = await wikiApi.reindex();
    systemStore.setEmbeddingReindexNeeded(false);
    await loadDocuments();
    notify.success(
      t('wiki.notify.reindexed', {
        chunks: res.reindexed_chunks,
        docs: res.reindexed_documents,
        model: res.embedding_model,
      }),
    );
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.reindexFailed');
  } finally {
    reindexing.value = false;
  }
}

async function handleSearch(): Promise<void> {
  const q = searchQuery.value.trim();
  if (!q) return;
  searching.value = true;
  searchExecuted.value = true;
  errorBanner.value = null;
  try {
    const topK = Math.min(50, Math.max(1, Number(searchTopK.value) || 5));
    const req: WikiSearchRequest = {
      query: q,
      mode: searchMode.value,
      top_k: topK,
    };

    const parsedTags = filterTagsText.value
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (parsedTags.length > 0) {
      req.tags = parsedTags;
    }
    if (filterSourceType.value) {
      req.source_types = [filterSourceType.value as WikiSourceType];
    }
    if (filterDocId.value) {
      req.document_ids = [filterDocId.value];
    }
    if (searchMode.value === 'hybrid' && vecWeightNum.value !== 0.5) {
      req.alpha = vecWeightNum.value;
    }
    if (useQueryRewrite.value) {
      req.use_query_rewrite = true;
      if (rewriteProfileId.value) {
        req.rewrite_profile_id = rewriteProfileId.value;
      }
      if (rewriteSessionId.value) {
        req.session_id = rewriteSessionId.value;
      }
    }
    if (useRerank.value) {
      req.use_rerank = true;
      if (rerankProfileId.value) {
        req.rerank_profile_id = rerankProfileId.value;
      }
      const parsedTopN = Number(rerankTopN.value);
      if (rerankTopN.value.trim() && Number.isFinite(parsedTopN) && parsedTopN >= 1) {
        req.rerank_top_n = Math.min(100, Math.round(parsedTopN));
      }
    }

    const res = await wikiApi.search(req);
    searchHits.value = res.hits ?? [];
    rewrittenQueries.value = Array.isArray(res.rewritten_queries) ? res.rewritten_queries : [];
    rerankMeta.value = res.rerank_provider
      ? {
          rerank_profile_id: res.rerank_profile_id,
          rerank_provider: res.rerank_provider,
          rerank_model: res.rerank_model,
        }
      : null;
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.searchFailed');
  } finally {
    searching.value = false;
  }
}

async function handlePinHitToSession(hit: WikiSearchHit, idx: number): Promise<void> {
  pinningHitIdx.value = idx;
  errorBanner.value = null;
  try {
    let targetSessionId = chatStore.activeSessionId;
    if (!targetSessionId) {
      if (chatStore.sessions.length === 0) {
        await chatStore.fetchSessions().catch(() => {});
      }
      targetSessionId = chatStore.sessions[0]?.id ?? null;
    }
    if (!targetSessionId) {
      const created = await chatStore.createSession('Wiki Context');
      targetSessionId = created.id;
    }
    await sessionsApi.addAttachment(targetSessionId, {
      source_type: 'wiki',
      source_id: hit.chunk_id,
      title: hit.title,
      content: hit.content,
      is_pinned: true,
      metadata: hit.metadata,
    });
    if (chatStore.activeSessionId === targetSessionId) {
      try {
        chatStore.activeContext = await sessionsApi.getContext(targetSessionId);
      } catch {
        // non-fatal
      }
    }
    notify.success(t('wiki.notify.pinned', { title: hit.title }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('wiki.err.pinFailed');
  } finally {
    pinningHitIdx.value = null;
  }
}

onMounted(() => {
  void loadDocuments();
  if (!systemStore.providers) {
    void systemStore.fetchProviders().catch(() => {});
  }
  if (chatStore.sessions.length === 0) {
    void chatStore.fetchSessions().catch(() => {});
  }
});
</script>

<template>
  <div class="wiki-view">
    <div v-if="showReindexAdvisory" class="wiki-advisory-banner" role="status">
      <div class="wiki-advisory-text">
        <AhIcon name="warning" :size="16" />
        <span>
          {{ t('wiki.advisoryPrefix') }}
          <template v-if="activeEmbeddingModel">
            ({{ t('wiki.advisoryActive') }} <strong class="font-mono">{{ activeEmbeddingModel }}</strong>)
          </template>
          {{ t('wiki.advisorySuffix') }}
        </span>
      </div>
      <AhButton
        size="sm"
        variant="primary"
        :loading="reindexing"
        @click="handleReindex"
      >
        {{ t('wiki.reindexNow') }}
      </AhButton>
    </div>

    <div v-if="errorBanner" class="wiki-error-banner" role="alert">
      <span>{{ errorBanner }}</span>
      <AhButton size="sm" variant="ghost" @click="errorBanner = null">{{ t('common.dismiss') }}</AhButton>
    </div>

    <div class="pane-split wiki-split">
      <!-- Left Pane (42%): Document Library & Ingest -->
      <AhCard :title="t('wiki.documentLibrary')" padding="md" class="wiki-docs-card">
        <template #actions>
          <div class="wiki-doc-actions">
            <AhButton
              size="sm"
              variant="primary"
              data-testid="wiki-ingest-open-btn"
              @click="openIngestModal"
            >
              <template #icon-left>
                <AhIcon name="plus" :size="13" />
              </template>
              {{ t('wiki.ingestTextMd') }}
            </AhButton>

            <AhButton
              size="sm"
              variant="secondary"
              :loading="uploadingFile"
              @click="triggerFileUpload"
            >
              <template #icon-left>
                <AhIcon name="upload" :size="13" />
              </template>
              {{ t('wiki.uploadFile') }}
            </AhButton>

            <AhButton
              size="sm"
              variant="secondary"
              data-testid="wiki-reindex-btn"
              :loading="reindexing"
              @click="handleReindex"
            >
              <template #icon-left>
                <AhIcon name="refresh" :size="13" />
              </template>
              {{ t('wiki.reindexEmbeddings') }}
            </AhButton>
          </div>
        </template>

        <input
          ref="fileInputRef"
          type="file"
          accept=".md,.txt,.pdf"
          class="sr-only-file-input"
          data-testid="wiki-ingest-file-input"
          @change="onFileSelected"
        />

        <div class="wiki-doc-list" data-testid="wiki-doc-list">
          <div v-if="loadingDocs" class="wiki-skeleton-stack">
            <div v-for="n in 4" :key="n" class="wiki-skeleton-row" />
          </div>

          <AhEmptyState
            v-else-if="documents.length === 0"
            icon="wiki"
            :title="t('wiki.noDocsTitle')"
            :description="t('wiki.noDocsDesc')"
            compact
          >
            <template #actions>
              <div class="wiki-empty-actions">
                <AhButton size="sm" variant="primary" @click="openIngestModal">
                  {{ t('wiki.ingestText') }}
                </AhButton>
                <RouterLink to="/ocr" class="wiki-ocr-link">{{ t('wiki.goToOcr') }}</RouterLink>
              </div>
            </template>
          </AhEmptyState>

          <div
            v-for="doc in documents"
            v-else
            :key="resolveDocId(doc)"
            class="wiki-doc-item"
            :class="{ 'is-active': resolveDocId(doc) === selectedDocId }"
            :data-testid="`wiki-doc-item-${resolveDocId(doc)}`"
            role="button"
            tabindex="0"
            @click="handleSelectDoc(doc)"
            @keydown.enter="handleSelectDoc(doc)"
          >
            <div class="wiki-doc-main">
              <div class="wiki-doc-title-row">
                <span class="wiki-doc-title">{{ doc.title }}</span>
                <AhBadge
                  :variant="doc.source_type === 'ocr' ? 'ocr' : 'wiki'"
                  size="sm"
                >
                  {{ doc.source_type }}
                </AhBadge>
              </div>
              <div class="wiki-doc-meta font-mono tabular-nums">
                <span>{{ t('wiki.chunksCount', { count: doc.chunk_count }) }}</span>
                <span v-if="doc.embedding_model">· {{ doc.embedding_model }}</span>
                <span v-if="doc.created_at">· {{ doc.created_at.slice(0, 10) }}</span>
              </div>
            </div>

            <button
              type="button"
              class="wiki-doc-del"
              :data-testid="`wiki-doc-delete-${resolveDocId(doc)}`"
              :aria-label="t('wiki.deleteDocAria')"
              @click.stop="handleDeleteDoc(doc)"
            >
              <AhIcon name="trash" :size="13" />
            </button>
          </div>
        </div>
      </AhCard>

      <!-- Right Pane (58%): Hybrid Search & Chunk Inspector -->
      <AhCard padding="md" class="wiki-inspector-card">
        <AhTabs v-model="activeTab" :tabs="workspaceTabs">
          <!-- Tab 1: Hybrid Search Playground -->
          <div v-if="activeTab === 'search'" class="wiki-tab-body">
            <form class="wiki-search-form" @submit.prevent="handleSearch">
              <div class="wiki-search-query">
                <AhInput
                  v-model="searchQuery"
                  :placeholder="t('wiki.searchPlaceholder')"
                  data-testid="wiki-search-input"
                />
              </div>

              <div class="wiki-search-mode">
                <AhSelect
                  v-model="searchMode"
                  :options="searchModeOptions"
                  data-testid="wiki-search-mode-select"
                  :aria-label="t('wiki.searchModeAria')"
                />
              </div>

              <div class="wiki-search-topk">
                <AhInput
                  v-model="searchTopK"
                  type="number"
                  mono
                  placeholder="5"
                  :aria-label="t('wiki.topKAria')"
                />
              </div>

              <AhButton
                type="submit"
                variant="primary"
                data-testid="wiki-search-btn"
                :loading="searching"
                :disabled="!searchQuery.trim()"
              >
                <template #icon-left>
                  <AhIcon name="search" :size="14" />
                </template>
                {{ t('wiki.searchBtn') }}
              </AhButton>
            </form>

            <!-- Advanced Hybrid RAG Toolbar -->
            <div class="wiki-advanced-toolbar">
              <div class="wiki-filter-row">
                <AhInput
                  v-model="filterTagsText"
                  :label="t('wiki.filterTagsLabel')"
                  :placeholder="t('wiki.filterTagsPlaceholder')"
                  data-testid="wiki-filter-tags-input"
                />
                <AhSelect
                  v-model="filterSourceType"
                  :label="t('wiki.filterSourceLabel')"
                  :options="filterSourceOptions"
                  data-testid="wiki-filter-source-select"
                />
                <AhSelect
                  v-model="filterDocId"
                  :label="t('wiki.filterDocLabel')"
                  :options="filterDocOptions"
                  data-testid="wiki-filter-doc-select"
                />
              </div>

              <div class="wiki-rag-controls-row">
                <div class="wiki-weight-control">
                  <div class="wiki-weight-head">
                    <span class="wiki-control-label">{{ t('wiki.weightLabel') }}</span>
                    <span
                      class="wiki-weight-readout font-mono tabular-nums"
                      data-testid="wiki-weight-readout"
                    >
                      {{ t('wiki.weightReadout', { fts: ftsWeightStr, vec: vecWeightStr }) }}
                    </span>
                  </div>
                  <input
                    v-model="hybridAlpha"
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    class="wiki-weight-slider"
                    :disabled="searchMode !== 'hybrid'"
                    data-testid="wiki-weight-slider"
                    :aria-label="t('wiki.weightLabel')"
                  />
                </div>

                <div class="wiki-subcontrol-group">
                  <AhSwitch
                    v-model="useQueryRewrite"
                    :label="t('wiki.rewriteToggle')"
                    data-testid="wiki-rewrite-toggle"
                  />
                  <AhSelect
                    v-model="rewriteProfileId"
                    :label="t('wiki.rewriteProfileLabel')"
                    :options="rewriteProfileOptions"
                    :disabled="!useQueryRewrite"
                    data-testid="wiki-rewrite-profile-select"
                  />
                  <AhSelect
                    v-model="rewriteSessionId"
                    :label="t('wiki.rewriteSessionLabel')"
                    :options="rewriteSessionOptions"
                    :disabled="!useQueryRewrite"
                    data-testid="wiki-rewrite-session-select"
                  />
                </div>

                <div class="wiki-subcontrol-group">
                  <AhSwitch
                    v-model="useRerank"
                    :label="t('wiki.rerankToggle')"
                    data-testid="wiki-rerank-toggle"
                  />
                  <AhSelect
                    v-model="rerankProfileId"
                    :label="t('wiki.rerankProfileLabel')"
                    :options="rerankProfileOptions"
                    :disabled="!useRerank"
                    data-testid="wiki-rerank-profile-select"
                  />
                  <AhInput
                    v-model="rerankTopN"
                    type="number"
                    mono
                    placeholder="5"
                    :label="t('wiki.rerankTopNLabel')"
                    :disabled="!useRerank"
                    data-testid="wiki-rerank-topn-input"
                  />
                </div>
              </div>
            </div>

            <div class="wiki-search-results" data-testid="wiki-search-results">
              <div
                v-if="rewrittenQueries.length > 0 || rerankMeta?.rerank_provider"
                class="wiki-rag-summary-strip"
              >
                <div
                  v-if="rewrittenQueries.length > 0"
                  class="wiki-rewritten-queries"
                  data-testid="wiki-rewritten-queries"
                >
                  <span class="wiki-rag-strip-label">{{ t('wiki.rewrittenQueriesTitle') }}</span>
                  <AhBadge
                    v-for="(rq, rIdx) in rewrittenQueries"
                    :key="`${rq}-${rIdx}`"
                    variant="info"
                    size="sm"
                    :data-testid="`wiki-rewritten-query-${rIdx}`"
                  >
                    {{ rq }}
                  </AhBadge>
                </div>

                <AhBadge
                  v-if="rerankMeta?.rerank_provider"
                  variant="intent"
                  size="sm"
                  mono
                  data-testid="wiki-rerank-badge"
                >
                  {{
                    t('wiki.rerankBadge', {
                      provider: rerankMeta.rerank_provider,
                      model: rerankMeta.rerank_model || '',
                    })
                  }}
                </AhBadge>
              </div>

              <AhEmptyState
                v-if="!searchExecuted"
                icon="search"
                :title="t('wiki.playgroundTitle')"
                :description="t('wiki.playgroundDesc')"
                compact
              />

              <AhEmptyState
                v-else-if="searchHits.length === 0"
                icon="search"
                :title="t('wiki.noHitsTitle')"
                :description="t('wiki.noHitsDesc')"
                compact
              />

              <div
                v-for="(hit, idx) in searchHits"
                v-else
                :key="`${hit.chunk_id}-${idx}`"
                class="wiki-hit-card"
                :data-testid="`wiki-search-hit-${idx}`"
              >
                <div class="wiki-hit-header">
                  <div class="wiki-hit-title-group">
                    <AhBadge variant="wiki" size="sm" mono>
                      #{{ hit.metadata?.chunk_index ?? idx }}
                    </AhBadge>
                    <span class="wiki-hit-title">{{ hit.title }}</span>
                    <span class="id-chip">{{ hit.chunk_id.slice(0, 8) }}</span>
                    <AhBadge
                      v-if="hit.metadata?.source_type"
                      :variant="hit.metadata.source_type === 'ocr' ? 'ocr' : 'neutral'"
                      size="sm"
                    >
                      {{ hit.metadata.source_type }}
                    </AhBadge>
                    <AhBadge
                      v-for="tag in Array.isArray(hit.metadata?.tags) ? hit.metadata.tags : []"
                      :key="String(tag)"
                      variant="primary"
                      size="sm"
                    >
                      {{ tag }}
                    </AhBadge>
                  </div>

                  <AhButton
                    size="sm"
                    variant="secondary"
                    :data-testid="`wiki-hit-pin-${idx}`"
                    :loading="pinningHitIdx === idx"
                    @click="handlePinHitToSession(hit, idx)"
                  >
                    <template #icon-left>
                      <AhIcon name="pin" :size="12" />
                    </template>
                    {{ t('wiki.pinToSession') }}
                  </AhButton>
                </div>

                <!-- Score Breakdown Strip -->
                <div
                  class="wiki-score-strip"
                  :class="{
                    'has-rerank': hit.rerank_score !== null && hit.rerank_score !== undefined,
                  }"
                >
                  <div class="wiki-score-metric">
                    <div class="wiki-score-label-row font-mono tabular-nums">
                      <span>{{ t('wiki.scoreRrf') }}</span>
                      <span>{{ (hit.rrf_score ?? 0).toFixed(4) }}</span>
                    </div>
                    <div class="wiki-score-track">
                      <div
                        class="wiki-score-fill is-rrf"
                        :style="{ width: `${rrfBarPct(hit.rrf_score ?? 0)}%` }"
                      />
                    </div>
                  </div>

                  <div class="wiki-score-metric">
                    <div class="wiki-score-label-row font-mono tabular-nums">
                      <span>{{ t('wiki.scoreFts') }}</span>
                      <span>{{ (hit.fts_score ?? 0).toFixed(3) }}</span>
                    </div>
                    <div class="wiki-score-track">
                      <div
                        class="wiki-score-fill is-fts"
                        :style="{ width: `${clamp01(hit.fts_score) * 100}%` }"
                      />
                    </div>
                  </div>

                  <div class="wiki-score-metric">
                    <div class="wiki-score-label-row font-mono tabular-nums">
                      <span>{{ t('wiki.scoreVector') }}</span>
                      <span>{{ (hit.vector_score ?? 0).toFixed(3) }}</span>
                    </div>
                    <div class="wiki-score-track">
                      <div
                        class="wiki-score-fill is-vec"
                        :style="{ width: `${clamp01(hit.vector_score) * 100}%` }"
                      />
                    </div>
                  </div>

                  <div
                    v-if="hit.rerank_score !== null && hit.rerank_score !== undefined"
                    class="wiki-score-metric"
                    :data-testid="`wiki-hit-rerank-score-${idx}`"
                  >
                    <div class="wiki-score-label-row font-mono tabular-nums">
                      <span>{{ t('wiki.scoreRerank') }}</span>
                      <span>{{ hit.rerank_score.toFixed(4) }}</span>
                    </div>
                    <div class="wiki-score-track">
                      <div
                        class="wiki-score-fill is-rerank"
                        :style="{ width: `${clamp01(hit.rerank_score) * 100}%` }"
                      />
                    </div>
                  </div>
                </div>

                <p class="wiki-hit-snippet wrap-anywhere">{{ hit.content }}</p>
              </div>
            </div>
          </div>

          <!-- Tab 2: Chunk Inspector -->
          <div v-else class="wiki-tab-body">
            <div class="wiki-chunk-toolbar">
              <span class="wiki-chunk-hint">
                {{
                  selectedDocId
                    ? t('wiki.chunksShowing', {
                        count: chunks.length,
                        id: selectedDocId.slice(0, 8),
                      })
                    : t('wiki.chunksSelectPrompt')
                }}
              </span>
              <AhSwitch
                v-model="showTokenizedPreview"
                :label="t('wiki.tokenizedPreview')"
              />
            </div>

            <div class="wiki-chunk-list" data-testid="wiki-chunk-list">
              <div v-if="loadingChunks" class="wiki-skeleton-stack">
                <div v-for="n in 3" :key="n" class="wiki-skeleton-row" />
              </div>

              <AhEmptyState
                v-else-if="chunks.length === 0"
                icon="database"
                :title="t('wiki.noChunksTitle')"
                :description="t('wiki.noChunksDesc')"
                compact
              />

              <div
                v-for="chunk in chunks"
                v-else
                :key="chunk.id"
                class="wiki-chunk-card"
              >
                <div class="wiki-chunk-header">
                  <div class="wiki-chunk-meta font-mono tabular-nums">
                    <AhBadge variant="wiki" size="sm" mono>
                      #{{ chunk.chunk_index }}
                    </AhBadge>
                    <span>{{ chunk.char_count }} {{ t('common.chars') }}</span>
                    <span>· {{ chunk.token_estimate }} {{ t('common.tok') }}</span>
                  </div>
                  <AhBadge
                    :variant="hasChunkEmbedding(chunk) ? 'success' : 'warning'"
                    size="sm"
                  >
                    {{ hasChunkEmbedding(chunk) ? t('wiki.embedded') : t('wiki.noEmbedding') }}
                  </AhBadge>
                </div>

                <pre class="wiki-chunk-content wrap-anywhere">{{
                  showTokenizedPreview
                    ? chunk.tokenized_content ?? clientTokenizePreview(chunk.content)
                    : chunk.content
                }}</pre>
              </div>
            </div>
          </div>
        </AhTabs>
      </AhCard>
    </div>

    <!-- Ingest Text / Markdown Modal -->
    <AhModal
      v-model:open="ingestModalOpen"
      :title="t('wiki.modalTitle')"
      :subtitle="t('wiki.modalSubtitle')"
      size="lg"
    >
      <div class="wiki-modal-form">
        <AhInput
          v-model="ingestTitle"
          :label="t('wiki.docTitleLabel')"
          :placeholder="t('wiki.docTitlePlaceholder')"
          data-testid="wiki-ingest-title-input"
          required
        />

        <div class="wiki-modal-row">
          <AhSelect
            v-model="ingestSourceType"
            :label="t('wiki.sourceTypeLabel')"
            :options="sourceTypeOptions"
          />
          <AhInput
            v-model="ingestTagsText"
            :label="t('wiki.tagsLabel')"
            :placeholder="t('wiki.tagsPlaceholder')"
          />
        </div>

        <AhTextarea
          v-model="ingestContent"
          :label="t('wiki.contentLabel')"
          :rows="8"
          :placeholder="t('wiki.contentPlaceholder')"
          data-testid="wiki-ingest-content-input"
          required
        />
      </div>

      <template #footer>
        <div class="wiki-modal-footer">
          <AhButton variant="ghost" @click="ingestModalOpen = false">{{ t('common.cancel') }}</AhButton>
          <AhButton
            variant="primary"
            data-testid="wiki-ingest-submit-btn"
            :loading="ingesting"
            :disabled="!ingestTitle.trim() || !ingestContent.trim()"
            @click="handleIngestText"
          >
            {{ t('wiki.ingestDocBtn') }}
          </AhButton>
        </div>
      </template>
    </AhModal>
  </div>
</template>

<style scoped>
.wiki-view {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

.wiki-advisory-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background-color: var(--status-warning-soft);
  border: 1px solid var(--status-warning);
  color: var(--text-primary);
  font-size: var(--text-sm);
  flex-wrap: wrap;
}

.wiki-advisory-text {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.wiki-error-banner {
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

.wiki-split {
  grid-template-columns: minmax(0, 42%) minmax(0, 58%);
  align-items: start;
}

.wiki-doc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.sr-only-file-input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
}

.wiki-doc-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wiki-empty-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.wiki-ocr-link {
  font-size: var(--text-sm);
  color: var(--accent-primary-hover);
}

.wiki-doc-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  cursor: pointer;
}

.wiki-doc-item:hover {
  border-color: var(--border-strong);
}

.wiki-doc-item.is-active {
  border-color: var(--domain-wiki);
  background-color: var(--domain-wiki-soft);
}

.wiki-doc-main {
  min-width: 0;
  flex: 1;
}

.wiki-doc-title-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.wiki-doc-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wiki-doc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
  margin-top: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.wiki-doc-del {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  flex-shrink: 0;
}

.wiki-doc-del:hover {
  background-color: var(--status-error-soft);
  color: var(--status-error);
}

.wiki-tab-body {
  margin-top: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wiki-search-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 150px 76px auto;
  gap: var(--space-2);
  align-items: start;
}

.wiki-advanced-toolbar {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  min-width: 0;
}

.wiki-filter-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-2);
}

.wiki-rag-controls-row {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wiki-weight-control {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.wiki-weight-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--text-xs);
}

.wiki-control-label {
  color: var(--text-secondary);
  font-weight: 500;
}

.wiki-weight-readout {
  color: var(--text-primary);
}

.wiki-weight-slider {
  width: 100%;
  accent-color: var(--accent-primary);
  cursor: pointer;
}

.wiki-weight-slider:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.wiki-subcontrol-group {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) minmax(0, 1fr);
  gap: var(--space-2);
  align-items: end;
}

.wiki-rag-summary-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.wiki-rewritten-queries {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.wiki-rag-strip-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
}

.wiki-search-results,
.wiki-chunk-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wiki-hit-card,
.wiki-chunk-card {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wiki-hit-header,
.wiki-chunk-header,
.wiki-chunk-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.wiki-hit-title-group,
.wiki-chunk-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  flex-wrap: wrap;
}

.wiki-hit-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.wiki-score-strip {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
}

.wiki-score-strip.has-rerank {
  grid-template-columns: repeat(4, minmax(0, 1fr));
}

.wiki-score-metric {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.wiki-score-label-row {
  display: flex;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.wiki-score-track {
  height: 5px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-surface);
  overflow: hidden;
}

.wiki-score-fill {
  height: 100%;
  border-radius: var(--radius-pill);
}

.wiki-score-fill.is-rrf {
  background-color: var(--accent-primary);
}

.wiki-score-fill.is-fts {
  background-color: var(--domain-wiki);
}

.wiki-score-fill.is-vec {
  background-color: var(--status-running);
}

.wiki-score-fill.is-rerank {
  background-color: var(--domain-intent);
}

.wiki-hit-snippet {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-primary);
  white-space: pre-wrap;
}

.wiki-chunk-hint {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.wiki-chunk-content {
  margin: 0;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: pre-wrap;
}

.wiki-modal-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wiki-modal-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.wiki-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}

.wiki-skeleton-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wiki-skeleton-row {
  height: 52px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
}

@media (max-width: 767px) {
  .wiki-search-form,
  .wiki-filter-row,
  .wiki-subcontrol-group,
  .wiki-score-strip,
  .wiki-score-strip.has-rerank,
  .wiki-modal-row {
    grid-template-columns: 1fr;
  }
}
</style>
