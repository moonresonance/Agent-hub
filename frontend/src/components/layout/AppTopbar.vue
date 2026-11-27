<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import { configApi } from '@/api/endpoints';
import type { ProviderCategory, ProviderProfile } from '@/api/types';
import { t } from '@/i18n';
import { useChatStore } from '@/stores/chat';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';
import AhButton from '@/components/ui/AhButton.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';

withDefaults(
  defineProps<{
    showMobileMenu?: boolean;
    mobileRailOpen?: boolean;
  }>(),
  {
    showMobileMenu: false,
    mobileRailOpen: false,
  },
);

const emit = defineEmits<{
  'toggle-mobile-rail': [];
}>();

const route = useRoute();
const systemStore = useSystemStore();
const chatStore = useChatStore();
const notify = useNotificationStore();

const healthAnchorRef = ref<HTMLElement | null>(null);
const healthPopoverOpen = ref(false);
const refreshingHealth = ref(false);

const quickSwitchAnchorRef = ref<HTMLElement | null>(null);
const quickSwitchOpen = ref(false);
const switchingProfile = ref(false);

const pageTitle = computed(() =>
  route.meta?.titleKey
    ? t(route.meta.titleKey)
    : String(route.meta?.title ?? t('common.appName')),
);

function formatCompactTokens(value: number): string {
  if (value >= 1000) {
    return `${(value / 1000).toFixed(1).replace(/\.0$/, '')}k`;
  }
  return String(value);
}

const sessionChipText = computed(() => {
  const sid = chatStore.activeSessionId;
  if (!sid) return null;
  const shortId = sid.length > 8 ? sid.slice(0, 8) : sid;
  const budget = chatStore.activeContext?.budget;
  if (budget) {
    return t('topbar.sessionChipWithBudget', {
      id: shortId,
      used: formatCompactTokens(budget.total_used),
      max: formatCompactTokens(budget.max_tokens),
    });
  }
  return t('topbar.sessionChip', { id: shortId });
});

function formatProviderPill(
  prefix: string,
  profile: { provider_type?: string; model?: string } | null,
): string {
  if (!profile || !profile.provider_type) {
    return t('topbar.pillUnconfigured', { prefix });
  }
  return profile.model
    ? `${prefix}: ${profile.provider_type} · ${profile.model}`
    : `${prefix}: ${profile.provider_type}`;
}

const llmPillLabel = computed(() =>
  formatProviderPill(t('topbar.pill.llm'), systemStore.activeLlmProfile),
);
const embeddingPillLabel = computed(() =>
  formatProviderPill(t('topbar.pill.embedding'), systemStore.activeEmbeddingProfile),
);
const ocrPillLabel = computed(() =>
  formatProviderPill(t('topbar.pill.ocr'), systemStore.activeOcrProfile),
);
const rerankPillLabel = computed(() =>
  formatProviderPill(t('topbar.pill.rerank'), systemStore.activeRerankProfile),
);

function toProfileOptions(list: ProviderProfile[] | undefined): SelectOption[] {
  return (list ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.provider_type} · ${p.model})` : `${p.name} (${p.provider_type})`,
  }));
}

const llmQuickOptions = computed(() => toProfileOptions(systemStore.providers?.llm_profiles));
const embeddingQuickOptions = computed(() =>
  toProfileOptions(systemStore.providers?.embedding_profiles),
);
const ocrQuickOptions = computed(() => toProfileOptions(systemStore.providers?.ocr_profiles));
const rerankQuickOptions = computed(() =>
  toProfileOptions(systemStore.providers?.rerank_profiles),
);

const activeLlmId = computed(
  () => systemStore.providers?.active?.llm_id ?? systemStore.activeLlmProfile?.id ?? '',
);
const activeEmbeddingId = computed(
  () =>
    systemStore.providers?.active?.embedding_id ?? systemStore.activeEmbeddingProfile?.id ?? '',
);
const activeOcrId = computed(
  () => systemStore.providers?.active?.ocr_id ?? systemStore.activeOcrProfile?.id ?? '',
);
const activeRerankId = computed(
  () => systemStore.providers?.active?.rerank_id ?? systemStore.activeRerankProfile?.id ?? '',
);

async function handleQuickSwitch(category: ProviderCategory, nextId: string): Promise<void> {
  if (!nextId || switchingProfile.value) return;
  const prevEmbeddingId = activeEmbeddingId.value;
  const prevEmbeddingModel = systemStore.activeEmbeddingProfile?.model ?? '';
  switchingProfile.value = true;
  try {
    const activePatch =
      category === 'llm'
        ? { llm_id: nextId }
        : category === 'embedding'
          ? { embedding_id: nextId }
          : category === 'ocr'
            ? { ocr_id: nextId }
            : { rerank_id: nextId };
    await configApi.updateProviders({ active: activePatch });
    if (category === 'embedding' && nextId !== prevEmbeddingId) {
      const nextProf = (systemStore.providers?.embedding_profiles ?? []).find(
        (p) => p.id === nextId,
      );
      if (!nextProf || nextProf.model !== prevEmbeddingModel || nextId !== prevEmbeddingId) {
        systemStore.setEmbeddingReindexNeeded(true);
      }
    }
    await systemStore.fetchAll();
    notify.success(t('topbar.quickSwitchSuccess', { category: category.toUpperCase() }));
  } catch (err) {
    notify.error(err instanceof Error ? err.message : t('topbar.quickSwitchFailed'));
  } finally {
    switchingProfile.value = false;
  }
}

const langsmithProject = computed(
  () =>
    systemStore.langsmith?.project ||
    systemStore.capabilities?.langsmith_status?.project ||
    'agent-hub',
);

const langsmithPillText = computed(() => {
  switch (systemStore.langsmithBadgeStatus) {
    case 'synced':
      return t('topbar.langsmithSynced', { project: langsmithProject.value });
    case 'degraded':
      return t('topbar.langsmithError');
    case 'local_only':
    default:
      return t('topbar.langsmithFallback');
  }
});

const healthLabel = computed(() => {
  switch (systemStore.healthStatus) {
    case 'ok':
      return t('topbar.health.ok');
    case 'degraded':
      return t('topbar.health.degraded');
    case 'offline':
    default:
      return t('topbar.health.offline');
  }
});

const sqliteWalLabel = computed(() => {
  if (systemStore.health?.db_ok === true) return t('topbar.health.sqliteConnected');
  if (systemStore.health?.db_ok === false) return t('topbar.health.sqliteError');
  return t('topbar.health.offline');
});

const fts5Label = computed(() => {
  const ok = systemStore.health?.fts5_ok ?? systemStore.capabilities?.fts5_ok;
  if (ok === true) return t('topbar.health.fts5Enabled');
  if (ok === false) return t('topbar.health.fts5Unavailable');
  return t('common.unknown');
});

const vectorEngineLabel = computed(() => {
  const raw = systemStore.health?.vector_backend ?? systemStore.capabilities?.vector_backend;
  if (raw === 'sqlite_vec') return 'sqlite-vec';
  if (raw === 'numpy') return t('topbar.health.vectorNumpy');
  return raw ? String(raw) : t('common.unknown');
});

const mcpConnectedLabel = computed(() => {
  const count = systemStore.capabilities?.mcp_connected_count;
  return count !== undefined && count !== null ? String(count) : '—';
});

const themeAriaLabel = computed(() =>
  systemStore.theme === 'dark' ? t('topbar.theme.toLight') : t('topbar.theme.toDark'),
);

const langButtonLabel = computed(() =>
  systemStore.locale === 'zh-CN' ? t('topbar.lang.shortZh') : t('topbar.lang.shortEn'),
);

const langAriaLabel = computed(() =>
  systemStore.locale === 'zh-CN' ? t('topbar.lang.switchToEn') : t('topbar.lang.switchToZh'),
);

function toggleHealthPopover(): void {
  healthPopoverOpen.value = !healthPopoverOpen.value;
  if (healthPopoverOpen.value) {
    quickSwitchOpen.value = false;
  }
}

function toggleQuickSwitchPopover(): void {
  quickSwitchOpen.value = !quickSwitchOpen.value;
  if (quickSwitchOpen.value) {
    healthPopoverOpen.value = false;
  }
}

async function handleRefreshHealth(): Promise<void> {
  refreshingHealth.value = true;
  try {
    await systemStore.refreshHealth();
  } finally {
    refreshingHealth.value = false;
  }
}

function handleDocumentPointerDown(event: PointerEvent): void {
  const target = event.target;
  if (healthPopoverOpen.value) {
    if (!(target instanceof Node && healthAnchorRef.value?.contains(target))) {
      healthPopoverOpen.value = false;
    }
  }
  if (quickSwitchOpen.value) {
    if (!(target instanceof Node && quickSwitchAnchorRef.value?.contains(target))) {
      quickSwitchOpen.value = false;
    }
  }
}

function handleWindowKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    healthPopoverOpen.value = false;
    quickSwitchOpen.value = false;
  }
}

onMounted(() => {
  if (typeof document !== 'undefined') {
    document.addEventListener('pointerdown', handleDocumentPointerDown);
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleWindowKeydown);
  }
});

onBeforeUnmount(() => {
  if (typeof document !== 'undefined') {
    document.removeEventListener('pointerdown', handleDocumentPointerDown);
  }
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleWindowKeydown);
  }
});
</script>

<template>
  <header class="app-topbar" data-testid="app-topbar">
    <div class="app-topbar-left">
      <button
        v-if="showMobileMenu"
        type="button"
        class="topbar-icon-btn"
        data-testid="topbar-mobile-menu-btn"
        :aria-expanded="Boolean(mobileRailOpen)"
        :aria-label="t('nav.toggleMenu')"
        @click="emit('toggle-mobile-rail')"
      >
        <AhIcon name="menu" :size="18" />
      </button>

      <h1 class="app-topbar-title">{{ pageTitle }}</h1>

      <RouterLink
        v-if="sessionChipText"
        to="/context"
        class="topbar-session-chip font-mono tabular-nums"
        data-testid="topbar-session-chip"
      >
        {{ sessionChipText }}
      </RouterLink>
    </div>

    <div class="app-topbar-right">
      <div class="app-topbar-pills">
        <RouterLink
          to="/settings#llm"
          class="topbar-pill"
          data-testid="topbar-pill-llm"
          :title="llmPillLabel"
        >
          <span class="topbar-pill-text">{{ llmPillLabel }}</span>
        </RouterLink>

        <RouterLink
          to="/settings#embedding"
          class="topbar-pill"
          data-testid="topbar-pill-embedding"
          :title="embeddingPillLabel"
        >
          <span class="topbar-pill-text">{{ embeddingPillLabel }}</span>
        </RouterLink>

        <RouterLink
          to="/settings#ocr"
          class="topbar-pill"
          data-testid="topbar-pill-ocr"
          :title="ocrPillLabel"
        >
          <span class="topbar-pill-text">{{ ocrPillLabel }}</span>
        </RouterLink>

        <RouterLink
          to="/settings#rerank"
          class="topbar-pill"
          data-testid="topbar-pill-rerank"
          :title="rerankPillLabel"
        >
          <span class="topbar-pill-text">{{ rerankPillLabel }}</span>
        </RouterLink>

        <RouterLink
          to="/settings#langsmith"
          class="topbar-pill"
          data-testid="topbar-pill-langsmith"
          :title="langsmithPillText"
        >
          <AhStatusDot :status="systemStore.langsmithBadgeStatus" size="sm" />
          <span class="topbar-pill-text">{{ langsmithPillText }}</span>
        </RouterLink>
      </div>

      <div ref="quickSwitchAnchorRef" class="quick-switch-anchor">
        <button
          type="button"
          class="topbar-quick-switch-btn"
          data-testid="topbar-quick-switch-btn"
          :aria-expanded="quickSwitchOpen"
          aria-haspopup="dialog"
          :aria-label="t('topbar.quickSwitchAria')"
          :title="t('topbar.quickSwitch')"
          @click="toggleQuickSwitchPopover"
        >
          <AhIcon name="sliders" :size="14" />
          <span class="topbar-quick-switch-label">{{ t('topbar.quickSwitch') }}</span>
        </button>

        <div
          v-if="quickSwitchOpen"
          class="topbar-quick-switch-popover"
          data-testid="topbar-quick-switch-popover"
          role="dialog"
          :aria-label="t('topbar.quickSwitchTitle')"
        >
          <div class="health-popover-header">
            <span class="health-popover-title">{{ t('topbar.quickSwitchTitle') }}</span>
            <span v-if="switchingProfile" class="health-popover-version">
              {{ t('topbar.quickSwitchUpdating') }}
            </span>
          </div>

          <div class="quick-switch-fields">
            <AhSelect
              :model-value="activeLlmId"
              :label="t('topbar.quickSwitchLlm')"
              :options="llmQuickOptions"
              :disabled="switchingProfile || llmQuickOptions.length === 0"
              data-testid="topbar-quick-select-llm"
              @update:model-value="handleQuickSwitch('llm', $event)"
            />
            <AhSelect
              :model-value="activeEmbeddingId"
              :label="t('topbar.quickSwitchEmbedding')"
              :options="embeddingQuickOptions"
              :disabled="switchingProfile || embeddingQuickOptions.length === 0"
              data-testid="topbar-quick-select-embedding"
              @update:model-value="handleQuickSwitch('embedding', $event)"
            />
            <AhSelect
              :model-value="activeOcrId"
              :label="t('topbar.quickSwitchOcr')"
              :options="ocrQuickOptions"
              :disabled="switchingProfile || ocrQuickOptions.length === 0"
              data-testid="topbar-quick-select-ocr"
              @update:model-value="handleQuickSwitch('ocr', $event)"
            />
            <AhSelect
              :model-value="activeRerankId"
              :label="t('topbar.quickSwitchRerank')"
              :options="rerankQuickOptions"
              :disabled="switchingProfile || rerankQuickOptions.length === 0"
              data-testid="topbar-quick-select-rerank"
              @update:model-value="handleQuickSwitch('rerank', $event)"
            />
          </div>
        </div>
      </div>

      <div ref="healthAnchorRef" class="health-popover-anchor">
        <button
          type="button"
          class="topbar-health-btn"
          data-testid="topbar-health-indicator"
          :aria-expanded="healthPopoverOpen"
          aria-haspopup="dialog"
          @click="toggleHealthPopover"
        >
          <AhStatusDot :status="systemStore.healthStatus" size="sm" />
          <span class="topbar-health-label">{{ healthLabel }}</span>
        </button>

        <div
          v-if="healthPopoverOpen"
          class="topbar-health-popover"
          data-testid="topbar-health-popover"
          role="dialog"
          :aria-label="t('topbar.health.detailsAria')"
        >
          <div class="health-popover-header">
            <span class="health-popover-title">{{ t('topbar.health.title') }}</span>
            <span class="font-mono tabular-nums health-popover-version">
              {{
                systemStore.health?.version
                  ? `v${systemStore.health.version}`
                  : t('topbar.health.offlineVersion')
              }}
            </span>
          </div>

          <dl class="health-popover-rows">
            <div class="health-popover-row">
              <dt>{{ t('topbar.health.sqliteWal') }}</dt>
              <dd class="font-mono tabular-nums">{{ sqliteWalLabel }}</dd>
            </div>
            <div class="health-popover-row">
              <dt>{{ t('topbar.health.fts5') }}</dt>
              <dd class="font-mono tabular-nums">{{ fts5Label }}</dd>
            </div>
            <div class="health-popover-row">
              <dt>{{ t('topbar.health.vectorEngine') }}</dt>
              <dd class="font-mono tabular-nums">{{ vectorEngineLabel }}</dd>
            </div>
            <div class="health-popover-row">
              <dt>{{ t('topbar.health.mcpConnected') }}</dt>
              <dd class="font-mono tabular-nums">{{ mcpConnectedLabel }}</dd>
            </div>
          </dl>

          <div class="health-popover-footer">
            <AhButton
              size="sm"
              variant="secondary"
              :loading="refreshingHealth"
              data-testid="topbar-health-refresh-btn"
              block
              @click="handleRefreshHealth"
            >
              <template #icon-left>
                <AhIcon name="refresh" :size="13" />
              </template>
              {{ t('common.refresh') }}
            </AhButton>
          </div>
        </div>
      </div>

      <button
        type="button"
        class="topbar-lang-btn"
        data-testid="topbar-lang-toggle"
        :aria-label="langAriaLabel"
        :title="langAriaLabel"
        @click="systemStore.toggleLocale()"
      >
        <AhIcon name="globe" :size="14" />
        <span class="topbar-lang-text">{{ langButtonLabel }}</span>
      </button>

      <button
        type="button"
        class="topbar-icon-btn"
        data-testid="topbar-theme-toggle"
        :aria-label="themeAriaLabel"
        :title="themeAriaLabel"
        @click="systemStore.toggleTheme()"
      >
        <AhIcon :name="systemStore.theme === 'dark' ? 'sun' : 'moon'" :size="16" />
        <span class="sr-only">{{ themeAriaLabel }}</span>
      </button>
    </div>
  </header>
</template>

<style scoped>
.app-topbar-title {
  margin: 0;
  font-size: var(--text-md);
  font-weight: 600;
  letter-spacing: -0.015em;
  color: var(--text-primary);
}

.topbar-session-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 11px;
  white-space: nowrap;
  flex-shrink: 0;
}

.topbar-session-chip:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.topbar-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-subtle);
  background-color: transparent;
  color: var(--text-secondary);
  font-size: 11px;
  white-space: nowrap;
  flex-shrink: 0;
  transition: border-color 0.15s ease, color 0.15s ease, background-color 0.15s ease;
}

.topbar-pill:hover {
  border-color: var(--border-default);
  color: var(--text-primary);
  background-color: var(--bg-elevated);
}

.topbar-pill-text {
  max-width: 168px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.quick-switch-anchor,
.health-popover-anchor {
  position: relative;
  flex-shrink: 0;
}

.topbar-quick-switch-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-default);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  white-space: nowrap;
}

.topbar-quick-switch-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

.topbar-quick-switch-popover {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: min(320px, calc(100vw - 24px));
  padding: var(--space-3);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  z-index: 65;
}

.quick-switch-fields {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.topbar-lang-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 30px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.topbar-lang-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

.topbar-health-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 28px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-default);
  background-color: var(--bg-elevated);
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-weight: 500;
  white-space: nowrap;
}

.topbar-health-btn:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-hover);
}

.topbar-health-popover {
  position: absolute;
  top: calc(100% + 8px);
  right: 0;
  width: 260px;
  padding: var(--space-3);
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  z-index: 60;
}

.health-popover-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: var(--space-2);
  margin-bottom: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}

.health-popover-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.health-popover-version {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.health-popover-rows {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.health-popover-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--text-xs);
}

.health-popover-row dt {
  color: var(--text-secondary);
}

.health-popover-row dd {
  margin: 0;
  color: var(--text-primary);
}

.health-popover-footer {
  margin-top: var(--space-3);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}

.topbar-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  flex-shrink: 0;
}

.topbar-icon-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

@media (max-width: 767px) {
  .topbar-quick-switch-popover,
  .topbar-health-popover {
    position: fixed;
    top: calc(var(--topbar-height, 52px) + 6px);
    left: 12px;
    right: 12px;
    width: auto;
    max-width: calc(100vw - 24px);
    max-height: calc(100dvh - var(--topbar-height, 52px) - 24px);
    overflow-y: auto;
  }
}

@media (max-width: 639px) {
  .topbar-session-chip {
    display: inline-block;
    max-width: 84px;
    flex-shrink: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .topbar-quick-switch-label {
    display: none;
  }
}

@media (max-width: 479px) {
  .topbar-health-label {
    display: none;
  }
}
</style>
