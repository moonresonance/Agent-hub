<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { RouterLink } from 'vue-router';
import { ocrApi, sessionsApi } from '@/api/endpoints';
import type { OcrBlock, OcrExtractResponse, OcrJob, SessionSummary } from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import { useChatStore } from '@/stores/chat';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';
import { t } from '@/i18n';

const ALLOWED_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tiff', '.tif', '.pdf'];
const DEFAULT_ENGINES = ['rapidocr', 'pypdf', 'vision_llm', 'http_custom', 'tesseract', 'mock'];

const systemStore = useSystemStore();
const chatStore = useChatStore();
const notify = useNotificationStore();

const fileInputRef = ref<HTMLInputElement | null>(null);
const selectedFile = ref<File | null>(null);
const previewObjectUrl = ref<string | null>(null);
const isDragOver = ref(false);
const zoomMode = ref<'fit' | 'actual'>('fit');

const selectedEngine = ref<string>('');
const languages = ref<string>('ch,en');
const extracting = ref(false);
const errorBanner = ref<string | null>(null);

const currentJob = ref<(OcrExtractResponse & Partial<OcrJob>) | null>(null);
const editableText = ref<string>('');
const viewMode = ref<'text' | 'blocks'>('text');
const copyFeedback = ref<'idle' | 'copied' | 'failed'>('idle');
let copyTimer: ReturnType<typeof setTimeout> | null = null;

// Send to Wiki inline state
const wikiPanelOpen = ref(false);
const wikiTitle = ref('');
const wikiTagsText = ref('');
const sendingToWiki = ref(false);
const wikiSuccessDocId = ref<string | null>(null);

// Attach to Session Context state
const sessions = ref<SessionSummary[]>([]);
const selectedSessionId = ref<string>('');
const attachingContext = ref(false);

// Recent jobs history
const recentJobs = ref<OcrJob[]>([]);
const loadingJobs = ref(false);
const loadingJobId = ref<string | null>(null);

const engineOptions = computed<SelectOption[]>(() => {
  const activeType = systemStore.activeOcrProfile?.provider_type || 'rapidocr';
  const available = systemStore.capabilities?.ocr_engines?.length
    ? systemStore.capabilities.ocr_engines
    : DEFAULT_ENGINES;
  return [
    { value: '', label: t('ocr.activeDefaultEngine', { engine: activeType }) },
    ...available.map((eng) => ({ value: eng, label: eng })),
  ];
});

const sessionOptions = computed<SelectOption[]>(() => {
  if (sessions.value.length === 0) {
    return [{ value: '', label: t('ocr.autoCreateSession') }];
  }
  return sessions.value.map((s) => ({
    value: s.id,
    label: `${s.title || t('chat.untitledSession')} (${s.id.slice(0, 8)})`,
  }));
});

function checkIsPdfFile(file: File): boolean {
  const name = file.name.toLowerCase();
  const mime = file.type.toLowerCase();
  return mime === 'application/pdf' || name.endsWith('.pdf');
}

function checkIsImageFile(file: File): boolean {
  if (checkIsPdfFile(file)) return false;
  const name = file.name.toLowerCase();
  const mime = file.type.toLowerCase();
  return mime.startsWith('image/') || /\.(png|jpe?g|webp|bmp|tiff?)$/.test(name);
}

const isImageFile = computed(() =>
  selectedFile.value ? checkIsImageFile(selectedFile.value) : false,
);

const isPdfFile = computed(() =>
  selectedFile.value ? checkIsPdfFile(selectedFile.value) : false,
);

const jobConfidencePct = computed(() => {
  if (!currentJob.value) return 0;
  return normalizeConfidencePct(currentJob.value.mean_confidence);
});

const jobBlocks = computed<OcrBlock[]>(() => currentJob.value?.blocks ?? []);

function normalizeConfidencePct(raw: number | undefined | null): number {
  const val = Number(raw ?? 0);
  if (!Number.isFinite(val) || val <= 0) return 0;
  return val <= 1 ? Math.round(val * 100) : Math.round(val);
}

function confidenceBadgeVariant(raw: number): 'success' | 'warning' | 'error' {
  const pct = normalizeConfidencePct(raw);
  if (pct >= 90) return 'success';
  if (pct >= 70) return 'warning';
  return 'error';
}

function formatBytes(bytes: number | undefined): string {
  if (!bytes || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function stripExtension(filename: string): string {
  const idx = filename.lastIndexOf('.');
  return idx > 0 ? filename.slice(0, idx) : filename;
}

function revokePreviewUrl(): void {
  if (
    previewObjectUrl.value &&
    typeof URL !== 'undefined' &&
    typeof URL.revokeObjectURL === 'function'
  ) {
    URL.revokeObjectURL(previewObjectUrl.value);
  }
  previewObjectUrl.value = null;
}

function setSelectedFile(file: File): void {
  const lower = file.name.toLowerCase();
  const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lower.endsWith(ext));
  if (!hasAllowedExt) {
    errorBanner.value = t('ocr.err.unsupportedFormat', {
      name: file.name,
      exts: ALLOWED_EXTENSIONS.join(', '),
    });
    return;
  }
  if (file.size === 0) {
    errorBanner.value = t('ocr.err.emptyFile', { name: file.name });
    return;
  }
  errorBanner.value = null;
  revokePreviewUrl();
  selectedFile.value = file;
  zoomMode.value = 'fit';

  if (
    checkIsImageFile(file) &&
    typeof URL !== 'undefined' &&
    typeof URL.createObjectURL === 'function'
  ) {
    previewObjectUrl.value = URL.createObjectURL(file);
  }
}

function openFilePicker(): void {
  fileInputRef.value?.click();
}

function handleFileInputChange(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (file) {
    setSelectedFile(file);
  }
  input.value = '';
}

function handleDragOver(event: DragEvent): void {
  event.preventDefault();
  isDragOver.value = true;
}

function handleDragLeave(): void {
  isDragOver.value = false;
}

function handleDrop(event: DragEvent): void {
  event.preventDefault();
  isDragOver.value = false;
  const file = event.dataTransfer?.files?.[0];
  if (file) {
    setSelectedFile(file);
  }
}

async function loadRecentJobs(): Promise<void> {
  loadingJobs.value = true;
  try {
    recentJobs.value = await ocrApi.listJobs({ limit: 20 });
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('ocr.err.loadJobs');
  } finally {
    loadingJobs.value = false;
  }
}

async function loadSessions(): Promise<void> {
  try {
    const list = await sessionsApi.list();
    sessions.value = list;
    if (!selectedSessionId.value) {
      if (chatStore.activeSessionId && list.some((s) => s.id === chatStore.activeSessionId)) {
        selectedSessionId.value = chatStore.activeSessionId;
      } else if (list[0]) {
        selectedSessionId.value = list[0].id;
      }
    }
  } catch {
    // Non-blocking: user can still auto-create on attach
  }
}

async function handleExtract(): Promise<void> {
  if (!selectedFile.value || extracting.value) return;
  extracting.value = true;
  errorBanner.value = null;
  wikiSuccessDocId.value = null;

  try {
    const result = await ocrApi.extract(selectedFile.value, {
      engine: selectedEngine.value || undefined,
      languages: languages.value.trim() || undefined,
    });
    applyJobResult(result);
    notify.success(
      t('ocr.notify.extracted', { count: result.char_count, engine: result.engine }),
    );
    await loadRecentJobs();
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('ocr.err.extractFailed');
  } finally {
    extracting.value = false;
  }
}

function applyJobResult(job: OcrExtractResponse & Partial<OcrJob>): void {
  currentJob.value = job;
  editableText.value = job.text ?? job.extracted_text ?? '';
  wikiTitle.value = stripExtension(job.filename || `ocr-${job.id.slice(0, 8)}`);
  wikiTagsText.value = 'ocr';
  wikiPanelOpen.value = false;
  wikiSuccessDocId.value = null;
}

async function handleSelectHistoryJob(job: OcrJob): Promise<void> {
  selectedFile.value = null;
  revokePreviewUrl();
  loadingJobId.value = job.id;
  errorBanner.value = null;
  try {
    const fresh = await ocrApi.getJob(job.id);
    applyJobResult(fresh);
  } catch {
    applyJobResult(job);
  } finally {
    loadingJobId.value = null;
  }
}

function switchToFallbackMockEngine(): void {
  selectedEngine.value = 'mock';
  errorBanner.value = null;
  notify.info(t('ocr.notify.switchedMock'));
}

function toggleWikiPanel(): void {
  if (!currentJob.value) return;
  if (!wikiTitle.value.trim()) {
    wikiTitle.value = stripExtension(currentJob.value.filename || t('ocr.defaultWikiTitle'));
  }
  wikiPanelOpen.value = !wikiPanelOpen.value;
}

async function handleSendToWiki(): Promise<void> {
  if (!currentJob.value || sendingToWiki.value) return;
  sendingToWiki.value = true;
  errorBanner.value = null;
  try {
    const tags = wikiTagsText.value
      .split(',')
      .map((t) => t.trim())
      .filter(Boolean);
    const res = await ocrApi.toWiki(currentJob.value.id, {
      title: wikiTitle.value.trim() || null,
      tags,
    });
    wikiSuccessDocId.value = res.document_id;
    wikiPanelOpen.value = false;
    notify.success(t('ocr.notify.savedToWiki', { count: res.chunk_count }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('ocr.err.sendWikiFailed');
  } finally {
    sendingToWiki.value = false;
  }
}

async function handleAttachToContext(): Promise<void> {
  if (!currentJob.value || attachingContext.value) return;
  attachingContext.value = true;
  errorBanner.value = null;

  try {
    let targetSessionId = selectedSessionId.value;
    if (!targetSessionId) {
      const created = await chatStore.createSession(
        `OCR: ${currentJob.value.filename || currentJob.value.id.slice(0, 8)}`,
      );
      targetSessionId = created.id;
      selectedSessionId.value = created.id;
      sessions.value = [created, ...sessions.value.filter((s) => s.id !== created.id)];
    }

    const res = await ocrApi.toContext(currentJob.value.id, {
      session_id: targetSessionId,
      label: currentJob.value.filename,
    });

    if (chatStore.activeSessionId === targetSessionId) {
      chatStore.activeContext = await sessionsApi.getContext(targetSessionId);
    }

    notify.success(t('ocr.notify.attachedContext', { tokens: res.token_estimate }));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('ocr.err.attachContextFailed');
  } finally {
    attachingContext.value = false;
  }
}

async function handleCopyText(): Promise<void> {
  const text = editableText.value;
  if (!text) return;
  let ok = false;
  if (
    typeof navigator !== 'undefined' &&
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === 'function'
  ) {
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      ok = false;
    }
  }
  if (!ok && typeof document !== 'undefined') {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try {
      ok = typeof document.execCommand === 'function' && document.execCommand('copy');
    } catch {
      ok = false;
    } finally {
      document.body.removeChild(ta);
    }
  }
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
  }
  copyFeedback.value = ok ? 'copied' : 'failed';
  if (ok) {
    notify.success(t('ocr.notify.copied'));
  }
  copyTimer = setTimeout(() => {
    copyFeedback.value = 'idle';
  }, 1800);
}

onMounted(() => {
  void Promise.all([loadRecentJobs(), loadSessions()]);
});

onBeforeUnmount(() => {
  revokePreviewUrl();
  if (copyTimer !== null) {
    clearTimeout(copyTimer);
  }
});
</script>

<template>
  <div class="ocr-workbench">
    <div v-if="errorBanner" class="ocr-error-banner" role="alert">
      <div class="ocr-error-content">
        <AhIcon name="warning" :size="16" />
        <span class="wrap-anywhere">{{ errorBanner }}</span>
      </div>
      <div class="ocr-error-actions">
        <AhButton
          v-if="selectedEngine !== 'mock'"
          size="sm"
          variant="secondary"
          @click="switchToFallbackMockEngine"
        >
          {{ t('ocr.switchEngineMock') }}
        </AhButton>
        <RouterLink to="/settings#ocr" class="ocr-switch-link">
          {{ t('ocr.configureProvider') }}
        </RouterLink>
        <AhButton size="sm" variant="ghost" :aria-label="t('common.dismissError')" @click="errorBanner = null">
          <AhIcon name="close" :size="14" />
        </AhButton>
      </div>
    </div>

    <div class="pane-split ocr-split">
      <!-- Left Pane (44%): Upload & Preview -->
      <AhCard :title="t('ocr.inputCardTitle')" :subtitle="t('ocr.inputCardSubtitle')">
        <div class="ocr-left-stack">
          <div
            data-testid="ocr-dropzone"
            class="ocr-dropzone"
            :class="{ 'is-drag-over': isDragOver }"
            role="button"
            tabindex="0"
            @click="openFilePicker"
            @keydown.enter.prevent="openFilePicker"
            @keydown.space.prevent="openFilePicker"
            @dragover="handleDragOver"
            @dragleave="handleDragLeave"
            @drop="handleDrop"
          >
            <input
              ref="fileInputRef"
              data-testid="ocr-file-input"
              type="file"
              accept=".png,.jpg,.jpeg,.webp,.bmp,.tiff,.tif,.pdf"
              class="sr-only"
              @change="handleFileInputChange"
            />
            <AhIcon name="upload" :size="22" class="ocr-drop-icon" />
            <div class="ocr-drop-copy">
              <strong>{{ t('ocr.dropTitle') }}</strong>
              <span>{{ t('ocr.dropDesc') }}</span>
            </div>
            <span v-if="selectedFile" class="ocr-file-pill font-mono wrap-anywhere">
              {{ selectedFile.name }} · {{ formatBytes(selectedFile.size) }}
            </span>
          </div>

          <div data-testid="ocr-preview" class="ocr-preview-box">
            <template v-if="selectedFile && isImageFile && previewObjectUrl">
              <div class="ocr-preview-toolbar">
                <span class="ocr-preview-meta font-mono wrap-anywhere">{{ selectedFile.name }}</span>
                <AhButton
                  size="sm"
                  variant="ghost"
                  @click="zoomMode = zoomMode === 'fit' ? 'actual' : 'fit'"
                >
                  {{ zoomMode === 'fit' ? t('ocr.zoom100') : t('ocr.fitView') }}
                </AhButton>
              </div>
              <div class="ocr-preview-stage" :class="{ 'is-actual': zoomMode === 'actual' }">
                <img
                  :src="previewObjectUrl"
                  :alt="selectedFile.name"
                  class="ocr-preview-img"
                />
              </div>
            </template>

            <template v-else-if="selectedFile && isPdfFile">
              <div class="ocr-metadata-card">
                <div class="ocr-metadata-head">
                  <AhIcon name="file" :size="20" />
                  <span class="wrap-anywhere">{{ selectedFile.name }}</span>
                  <AhBadge variant="ocr">{{ t('ocr.pdfBadge') }}</AhBadge>
                </div>
                <div class="ocr-metadata-grid font-mono tabular-nums">
                  <span>{{ t('ocr.sizeLabel', { size: formatBytes(selectedFile.size) }) }}</span>
                  <span>{{ t('ocr.mimeLabel', { mime: selectedFile.type || 'application/pdf' }) }}</span>
                </div>
                <p class="ocr-metadata-note">
                  {{ t('ocr.pdfNote') }}
                </p>
              </div>
            </template>

            <template v-else-if="currentJob">
              <div class="ocr-metadata-card">
                <div class="ocr-metadata-head">
                  <AhIcon name="ocr" :size="18" />
                  <span class="wrap-anywhere">{{ currentJob.filename }}</span>
                  <AhBadge variant="info">{{ currentJob.engine }}</AhBadge>
                </div>
                <div class="ocr-metadata-grid font-mono tabular-nums">
                  <span>
                    {{
                      t('ocr.mimeLabel', {
                        mime: currentJob.mime_type || t('ocr.storedArtifact'),
                      })
                    }}
                  </span>
                  <span v-if="currentJob.file_size_bytes">
                    {{ t('ocr.sizeLabel', { size: formatBytes(currentJob.file_size_bytes) }) }}
                  </span>
                  <span v-if="currentJob.file_sha256" class="id-chip">
                    SHA256: {{ currentJob.file_sha256.slice(0, 16) }}...
                  </span>
                </div>
              </div>
            </template>

            <AhEmptyState
              v-else
              icon="ocr"
              :title="t('ocr.noPreviewTitle')"
              :description="t('ocr.noPreviewDesc')"
            />
          </div>

          <div class="ocr-controls-grid">
            <AhSelect
              v-model="selectedEngine"
              data-testid="ocr-engine-select"
              :label="t('ocr.engineSelectLabel')"
              :options="engineOptions"
            />
            <AhInput
              v-model="languages"
              data-testid="ocr-lang-input"
              :label="t('ocr.languageHint')"
              placeholder="ch,en"
              mono
            />
          </div>

          <div class="ocr-extract-row">
            <AhButton
              data-testid="ocr-extract-btn"
              variant="primary"
              block
              :loading="extracting"
              :disabled="!selectedFile"
              @click="handleExtract"
            >
              <template #icon-left>
                <AhIcon name="sparkles" :size="15" />
              </template>
              {{ extracting ? t('ocr.extracting') : t('ocr.extractText') }}
            </AhButton>
          </div>
        </div>
      </AhCard>

      <!-- Right Pane (56%): Extracted Text & Downstream Actions -->
      <AhCard :title="t('ocr.resultCardTitle')">
        <template #actions>
          <div class="ocr-view-toggle">
            <AhButton
              data-testid="ocr-view-text-btn"
              size="sm"
              :variant="viewMode === 'text' ? 'primary' : 'secondary'"
              @click="viewMode = 'text'"
            >
              {{ t('ocr.viewText') }}
            </AhButton>
            <AhButton
              data-testid="ocr-view-blocks-btn"
              size="sm"
              :variant="viewMode === 'blocks' ? 'primary' : 'secondary'"
              @click="viewMode = 'blocks'"
            >
              {{ t('ocr.viewBlocks', { count: jobBlocks.length }) }}
            </AhButton>
          </div>
        </template>

        <div v-if="currentJob" class="ocr-right-stack">
          <div class="ocr-summary-bar">
            <div class="ocr-summary-chip">
              <span class="ocr-summary-label">{{ t('ocr.jobId') }}</span>
              <span class="id-chip font-mono">{{ currentJob.id }}</span>
            </div>
            <div class="ocr-summary-chip">
              <span class="ocr-summary-label">{{ t('ocr.engine') }}</span>
              <AhBadge variant="ocr">{{ currentJob.engine }}</AhBadge>
            </div>
            <div class="ocr-summary-chip">
              <span class="ocr-summary-label">{{ t('ocr.confidence') }}</span>
              <AhBadge :variant="confidenceBadgeVariant(currentJob.mean_confidence)" mono>
                {{ jobConfidencePct }}%
              </AhBadge>
            </div>
            <div class="ocr-summary-chip">
              <span class="ocr-summary-label">{{ t('ocr.latency') }}</span>
              <span class="font-mono tabular-nums">{{ Math.round(currentJob.latency_ms) }} ms</span>
            </div>
            <div class="ocr-summary-chip">
              <span class="ocr-summary-label">{{ t('ocr.chars') }}</span>
              <span class="font-mono tabular-nums">{{ currentJob.char_count }}</span>
            </div>
          </div>

          <div class="ocr-pipeline-bar">
            <div class="ocr-pipeline-group">
              <AhButton
                data-testid="ocr-send-wiki-btn"
                size="sm"
                variant="secondary"
                :disabled="!editableText.trim()"
                @click="toggleWikiPanel"
              >
                <template #icon-left>
                  <AhIcon name="wiki" :size="14" />
                </template>
                {{ t('ocr.sendToWiki') }}
              </AhButton>

              <AhButton
                data-testid="ocr-copy-btn"
                size="sm"
                variant="ghost"
                :disabled="!editableText"
                @click="handleCopyText"
              >
                <template #icon-left>
                  <AhIcon :name="copyFeedback === 'copied' ? 'check' : 'copy'" :size="14" />
                </template>
                {{ copyFeedback === 'copied' ? t('common.copied') : t('ocr.copyText') }}
              </AhButton>
            </div>

            <div class="ocr-context-bridge">
              <AhSelect
                v-model="selectedSessionId"
                data-testid="ocr-attach-session-select"
                :aria-label="t('ocr.targetSessionAria')"
                :options="sessionOptions"
                class="ocr-session-select"
              />
              <AhButton
                data-testid="ocr-attach-context-btn"
                size="sm"
                variant="secondary"
                :loading="attachingContext"
                :disabled="!editableText.trim()"
                @click="handleAttachToContext"
              >
                <template #icon-left>
                  <AhIcon name="pin" :size="14" />
                </template>
                {{ t('ocr.attachToContext') }}
              </AhButton>
            </div>
          </div>

          <div v-if="wikiPanelOpen" class="ocr-wiki-inline-panel">
            <div class="ocr-wiki-fields">
              <AhInput
                v-model="wikiTitle"
                :label="t('ocr.wikiTitleLabel')"
                :placeholder="t('ocr.wikiTitlePlaceholder')"
              />
              <AhInput
                v-model="wikiTagsText"
                :label="t('ocr.tagsLabel')"
                placeholder="ocr, specification"
              />
            </div>
            <div class="ocr-wiki-panel-actions">
              <AhButton size="sm" variant="ghost" @click="wikiPanelOpen = false">
                {{ t('common.cancel') }}
              </AhButton>
              <AhButton
                data-testid="ocr-send-wiki-confirm-btn"
                size="sm"
                variant="primary"
                :loading="sendingToWiki"
                @click="handleSendToWiki"
              >
                {{ t('ocr.confirmIngestWiki') }}
              </AhButton>
            </div>
          </div>

          <div v-if="wikiSuccessDocId" class="ocr-wiki-success">
            <span>{{ t('ocr.ingestedPrefix') }} <code class="id-chip">{{ wikiSuccessDocId }}</code>.</span>
            <RouterLink to="/wiki" class="ocr-switch-link">{{ t('ocr.openWikiKb') }}</RouterLink>
          </div>

          <div v-show="viewMode === 'text'" class="ocr-text-panel">
            <AhTextarea
              v-model="editableText"
              data-testid="ocr-result-text"
              :label="t('ocr.viewText')"
              :rows="12"
              mono
              :placeholder="t('ocr.extractedTextPlaceholder')"
            />
          </div>

          <div v-show="viewMode === 'blocks'" class="table-scroll">
            <table data-testid="ocr-blocks-table" class="ocr-blocks-table">
              <thead>
                <tr>
                  <th>{{ t('ocr.colIndex') }}</th>
                  <th>{{ t('ocr.colPage') }}</th>
                  <th>{{ t('ocr.colConfidence') }}</th>
                  <th>{{ t('ocr.colText') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="jobBlocks.length === 0">
                  <td colspan="4" class="ocr-empty-row">{{ t('ocr.noBlocks') }}</td>
                </tr>
                <tr v-for="(blk, idx) in jobBlocks" :key="idx">
                  <td class="font-mono tabular-nums">{{ idx + 1 }}</td>
                  <td class="font-mono tabular-nums">{{ blk.page }}</td>
                  <td>
                    <AhBadge :variant="confidenceBadgeVariant(blk.confidence)" mono>
                      {{ normalizeConfidencePct(blk.confidence) }}%
                    </AhBadge>
                  </td>
                  <td class="wrap-anywhere">{{ blk.text }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <AhEmptyState
          v-else
          icon="ocr"
          :title="t('ocr.noResultTitle')"
          :description="t('ocr.noResultDesc')"
        />
      </AhCard>
    </div>

    <!-- Bottom Strip: Recent OCR Jobs -->
    <AhCard :title="t('ocr.recentJobsTitle')" :subtitle="t('ocr.recentJobsSubtitle')">
      <template #actions>
        <AhButton size="sm" variant="ghost" :loading="loadingJobs" @click="loadRecentJobs">
          <template #icon-left>
            <AhIcon name="refresh" :size="14" />
          </template>
          {{ t('common.refresh') }}
        </AhButton>
      </template>

      <div data-testid="ocr-jobs-list" class="ocr-jobs-strip">
        <button
          v-for="job in recentJobs"
          :key="job.id"
          type="button"
          :data-testid="`ocr-job-item-${job.id}`"
          class="ocr-job-chip"
          :class="{ 'is-active': currentJob?.id === job.id }"
          :disabled="loadingJobId === job.id"
          @click="handleSelectHistoryJob(job)"
        >
          <div class="ocr-job-chip-top">
            <strong class="wrap-anywhere">{{ job.filename }}</strong>
            <AhBadge :variant="job.status === 'failed' ? 'error' : 'ocr'">
              {{ job.engine }}
            </AhBadge>
          </div>
          <div class="ocr-job-chip-meta font-mono tabular-nums">
            <span>{{ t('ocr.confPct', { pct: normalizeConfidencePct(job.mean_confidence) }) }}</span>
            <span>{{ t('ocr.charsCount', { count: job.char_count }) }}</span>
            <span>{{ Math.round(job.latency_ms) }}ms</span>
          </div>
        </button>

        <AhEmptyState
          v-if="!loadingJobs && recentJobs.length === 0"
          icon="ocr"
          :title="t('ocr.noJobsTitle')"
          :description="t('ocr.noJobsDesc')"
        />
      </div>
    </AhCard>
  </div>
</template>

<style scoped>
.ocr-workbench {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
  max-width: 100%;
}

.ocr-split {
  grid-template-columns: minmax(0, 44%) minmax(0, 56%);
  align-items: start;
}

.ocr-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
  color: var(--text-primary);
}

.ocr-error-content {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--status-error);
  min-width: 0;
}

.ocr-error-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.ocr-switch-link {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--accent-primary-hover);
  text-decoration: underline;
}

.ocr-left-stack,
.ocr-right-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.ocr-dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  gap: var(--space-2);
  padding: var(--space-5);
  border: 2px dashed var(--border-default);
  border-radius: var(--radius-lg);
  background-color: var(--bg-inset);
  cursor: pointer;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.ocr-dropzone:hover,
.ocr-dropzone.is-drag-over {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.ocr-drop-icon {
  color: var(--domain-ocr);
}

.ocr-drop-copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ocr-drop-copy strong {
  font-size: var(--text-sm);
  color: var(--text-primary);
}

.ocr-file-pill {
  padding: 2px var(--space-2);
  border-radius: var(--radius-pill);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.ocr-preview-box {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  padding: var(--space-3);
  min-height: 200px;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.ocr-preview-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.ocr-preview-meta {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ocr-preview-stage {
  display: flex;
  align-items: center;
  justify-content: center;
  max-height: 280px;
  overflow: auto;
  border-radius: var(--radius-sm);
  background-color: var(--bg-canvas);
}

.ocr-preview-img {
  max-width: 100%;
  max-height: 260px;
  object-fit: contain;
}

.ocr-preview-stage.is-actual .ocr-preview-img {
  max-width: none;
  max-height: none;
}

.ocr-metadata-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.ocr-metadata-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-weight: 600;
  color: var(--text-primary);
}

.ocr-metadata-grid {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ocr-metadata-note {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.ocr-controls-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.ocr-view-toggle {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.ocr-summary-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.ocr-summary-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
}

.ocr-summary-label {
  color: var(--text-muted);
}

.ocr-pipeline-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.ocr-pipeline-group,
.ocr-context-bridge {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
  min-width: 0;
}

.ocr-session-select {
  min-width: 190px;
  max-width: 260px;
}

.ocr-wiki-inline-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
}

.ocr-wiki-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

.ocr-wiki-panel-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}

.ocr-wiki-success {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--status-success-soft);
  border: 1px solid var(--status-success);
  font-size: var(--text-xs);
}

.ocr-blocks-table th,
.ocr-blocks-table td {
  padding: var(--space-2) var(--space-3);
  text-align: left;
  border-bottom: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
}

.ocr-blocks-table th {
  color: var(--text-secondary);
  font-weight: 600;
  background-color: var(--bg-elevated);
}

.ocr-empty-row {
  text-align: center;
  color: var(--text-muted);
  padding: var(--space-4);
}

.ocr-jobs-strip {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: var(--space-3);
}

.ocr-job-chip {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  text-align: left;
  transition: border-color 0.15s ease, background-color 0.15s ease;
  min-width: 0;
}

.ocr-job-chip:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-hover);
}

.ocr-job-chip.is-active {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.ocr-job-chip-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--text-sm);
}

.ocr-job-chip-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

@media (max-width: 767px) {
  .ocr-controls-grid,
  .ocr-wiki-fields {
    grid-template-columns: 1fr;
  }
}
</style>
