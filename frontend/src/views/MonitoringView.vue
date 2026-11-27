<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { monitoringApi } from '@/api/endpoints';
import type {
  LangSmithStatusResponse,
  MonitoringRange,
  MonitoringSummaryResponse,
  TraceDetailResponse,
  TraceSpan,
  TraceSummary,
} from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhCard from '@/components/ui/AhCard.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhJsonViewer from '@/components/ui/AhJsonViewer.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import { t } from '@/i18n';

interface WaterfallRow {
  span: TraceSpan;
  depth: number;
  leftPct: number;
  widthPct: number;
}

const route = useRoute();
const router = useRouter();

const rangeFilter = ref<MonitoringRange>('24h');
const runTypeFilter = ref<string>('');
const modelFilter = ref<string>('');
const statusFilter = ref<string>('');
const autoRefresh = ref<boolean>(false);
let refreshTimer: ReturnType<typeof setInterval> | null = null;

const loading = ref(false);
const loadingDetail = ref(false);
const errorBanner = ref<string | null>(null);

const summary = ref<MonitoringSummaryResponse | null>(null);
const traces = ref<TraceSummary[]>([]);
const langsmithStatus = ref<LangSmithStatusResponse | null>(null);
const selectedTraceId = ref<string>('');
const traceDetail = ref<TraceDetailResponse | null>(null);
const selectedSpanId = ref<string>('');

const rangeOptions = computed<SelectOption[]>(() => [
  { value: '1h', label: t('monitoring.range.1h') },
  { value: '24h', label: t('monitoring.range.24h') },
  { value: '7d', label: t('monitoring.range.7d') },
  { value: 'all', label: t('monitoring.range.all') },
]);

const runTypeOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('monitoring.type.all') },
  { value: 'workflow', label: 'workflow' },
  { value: 'intent', label: 'intent' },
  { value: 'wiki', label: 'wiki' },
  { value: 'query_rewrite', label: 'query_rewrite' },
  { value: 'rerank', label: 'rerank' },
  { value: 'llm', label: 'llm' },
  { value: 'embedding', label: 'embedding' },
  { value: 'ocr', label: 'ocr' },
  { value: 'tool', label: 'tool' },
  { value: 'mcp', label: 'mcp' },
]);

const statusOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('monitoring.status.all') },
  { value: 'ok', label: t('common.ok') },
  { value: 'error', label: t('common.error') },
]);

function isSafeHttpUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  return /^https?:\/\/.+/i.test(url.trim());
}

const langsmithLabel = computed(() => {
  const st = langsmithStatus.value?.status ?? 'local_only';
  const project = langsmithStatus.value?.project || 'agent-hub';
  if (st === 'synced') return t('monitoring.lsSynced', { project });
  if (st === 'degraded') return t('monitoring.lsDegraded');
  return t('monitoring.lsLocal');
});

const langsmithDotState = computed<'synced' | 'degraded' | 'local_only'>(() => {
  return langsmithStatus.value?.status ?? 'local_only';
});

const safeLangsmithExternalUrl = computed<string | null>(() => {
  const syncUrl = traceDetail.value?.langsmith_sync?.url;
  if (isSafeHttpUrl(syncUrl)) return syncUrl;
  const rootUrl = traceDetail.value?.root_run?.langsmith_url;
  if (isSafeHttpUrl(rootUrl)) return rootUrl;
  if (
    langsmithStatus.value?.status === 'synced' &&
    isSafeHttpUrl(langsmithStatus.value.endpoint)
  ) {
    return langsmithStatus.value.endpoint;
  }
  return null;
});

const maxBreakdownTokens = computed(() => {
  const rows = summary.value?.by_model ?? [];
  return Math.max(1, ...rows.map((r) => r.total_tokens || 0));
});

function tokenSharePct(tokens: number): number {
  return Math.min(100, Math.max(0, (tokens / maxBreakdownTokens.value) * 100));
}

function formatErrorRate(rate: number | undefined): string {
  const val = Number(rate ?? 0);
  if (!Number.isFinite(val) || val <= 0) return '0.0%';
  const pct = val <= 1 ? val * 100 : val;
  return `${pct.toFixed(1)}%`;
}

function statusBadgeVariant(status: string): 'success' | 'error' | 'info' {
  if (status === 'ok') return 'success';
  if (status === 'error') return 'error';
  return 'info';
}

function parseMs(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

const waterfallRows = computed<WaterfallRow[]>(() => {
  const detail = traceDetail.value;
  if (!detail) return [];
  const rawSpans = detail.spans?.length ? detail.spans : detail.root_run ? [detail.root_run] : [];
  if (rawSpans.length === 0) return [];

  const byId = new Map<string, TraceSpan>();
  for (const s of rawSpans) {
    byId.set(s.id, s);
  }

  const children = new Map<string, TraceSpan[]>();
  const roots: TraceSpan[] = [];
  for (const s of rawSpans) {
    if (s.parent_run_id && byId.has(s.parent_run_id) && s.parent_run_id !== s.id) {
      const list = children.get(s.parent_run_id) ?? [];
      list.push(s);
      children.set(s.parent_run_id, list);
    } else {
      roots.push(s);
    }
  }

  const ordered: Array<{ span: TraceSpan; depth: number }> = [];
  const visited = new Set<string>();

  function dfs(span: TraceSpan, depth: number): void {
    if (visited.has(span.id)) return;
    visited.add(span.id);
    ordered.push({ span, depth });
    const kids = children.get(span.id) ?? [];
    for (const child of kids) {
      dfs(child, depth + 1);
    }
  }

  for (const root of roots) {
    dfs(root, 0);
  }
  // Orphan/cycle safety fallback
  for (const s of rawSpans) {
    if (!visited.has(s.id)) {
      dfs(s, 0);
    }
  }

  const startTimes = rawSpans
    .map((s) => parseMs(s.started_at))
    .filter((v): v is number => v !== null);
  const minStart = startTimes.length > 0 ? Math.min(...startTimes) : 0;

  const endTimes = rawSpans.map((s) => {
    const st = parseMs(s.started_at) ?? minStart;
    const en = parseMs(s.ended_at);
    if (en !== null && en >= st) return en;
    return st + Math.max(0, s.latency_ms || 0);
  });
  const maxEnd = endTimes.length > 0 ? Math.max(...endTimes) : minStart;
  const totalDuration = Math.max(1, maxEnd - minStart, detail.root_run?.latency_ms || 1);

  return ordered.map(({ span, depth }) => {
    const st = parseMs(span.started_at) ?? minStart;
    const dur = Math.max(0, span.latency_ms || 0);
    const leftPct = Math.min(96, Math.max(0, ((st - minStart) / totalDuration) * 100));
    const rawWidth = (dur / totalDuration) * 100;
    const widthPct = Math.min(100 - leftPct, Math.max(4, rawWidth));
    return { span, depth, leftPct, widthPct };
  });
});

const selectedSpan = computed<TraceSpan | null>(() => {
  if (!traceDetail.value) return null;
  const spans = traceDetail.value.spans ?? [];
  return (
    spans.find((s) => s.id === selectedSpanId.value) ??
    traceDetail.value.root_run ??
    spans[0] ??
    null
  );
});

let traceDetailSeq = 0;

async function loadTraceDetail(traceId: string): Promise<void> {
  const seq = ++traceDetailSeq;
  if (!traceId) {
    traceDetail.value = null;
    selectedSpanId.value = '';
    loadingDetail.value = false;
    return;
  }
  selectedTraceId.value = traceId;
  loadingDetail.value = true;
  try {
    const detail = await monitoringApi.getTraceDetail(traceId);
    if (seq !== traceDetailSeq || selectedTraceId.value !== traceId) {
      return;
    }
    traceDetail.value = detail;
    selectedSpanId.value = detail.root_run?.id ?? detail.spans?.[0]?.id ?? '';
  } catch (err) {
    if (seq === traceDetailSeq && selectedTraceId.value === traceId) {
      errorBanner.value =
        err instanceof Error ? err.message : t('monitoring.err.loadTrace', { id: traceId });
    }
  } finally {
    if (seq === traceDetailSeq) {
      loadingDetail.value = false;
    }
  }
}

async function fetchDashboard(): Promise<void> {
  loading.value = true;
  errorBanner.value = null;
  const params = {
    range: rangeFilter.value,
    run_type: runTypeFilter.value || undefined,
    model: modelFilter.value.trim() || undefined,
    status: statusFilter.value || undefined,
  };

  try {
    const [sumRes, tracesRes, lsRes] = await Promise.all([
      monitoringApi.getSummary(params),
      monitoringApi.listTraces({ ...params, limit: 50 }),
      monitoringApi.getLangSmithStatus(),
    ]);
    summary.value = sumRes;
    traces.value = tracesRes.traces;
    langsmithStatus.value = lsRes;

    const queryTrace = typeof route.query.trace === 'string' ? route.query.trace.trim() : '';
    if (queryTrace) {
      await loadTraceDetail(queryTrace);
    } else if (selectedTraceId.value) {
      await loadTraceDetail(selectedTraceId.value);
    } else if (tracesRes.traces[0]) {
      const firstId = tracesRes.traces[0].trace_id || tracesRes.traces[0].id;
      await loadTraceDetail(firstId);
    } else {
      traceDetailSeq += 1;
      loadingDetail.value = false;
      traceDetail.value = null;
      selectedSpanId.value = '';
    }
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('monitoring.err.loadDashboard');
  } finally {
    loading.value = false;
  }
}

function handleSelectTraceRow(trace: TraceSummary): void {
  const traceId = trace.trace_id || trace.id;
  if (!traceId) return;
  if (route.query.trace !== traceId) {
    void router.replace({ query: { ...route.query, trace: traceId } });
  }
  void loadTraceDetail(traceId);
}

function stopAutoRefresh(): void {
  if (refreshTimer !== null) {
    clearInterval(refreshTimer);
    refreshTimer = null;
  }
}

watch(autoRefresh, (enabled) => {
  stopAutoRefresh();
  if (enabled) {
    refreshTimer = setInterval(() => {
      void fetchDashboard();
    }, 10000);
  }
});

watch(
  () => route.query.trace,
  (nextTrace) => {
    const id = typeof nextTrace === 'string' ? nextTrace.trim() : '';
    if (id && id !== selectedTraceId.value) {
      void loadTraceDetail(id);
    }
  },
);

onMounted(() => {
  void fetchDashboard();
});

onBeforeUnmount(() => {
  stopAutoRefresh();
});
</script>

<template>
  <div class="monitoring-view">
    <div v-if="errorBanner" class="mon-error-banner" role="alert">
      <div class="mon-error-copy">
        <AhIcon name="warning" :size="16" />
        <span class="wrap-anywhere">{{ errorBanner }}</span>
      </div>
      <div class="mon-error-actions">
        <AhButton size="sm" variant="secondary" @click="fetchDashboard">{{ t('common.retry') }}</AhButton>
        <AhButton size="sm" variant="ghost" :aria-label="t('common.dismissError')" @click="errorBanner = null">
          <AhIcon name="close" :size="14" />
        </AhButton>
      </div>
    </div>

    <!-- Top Control & LangSmith Status Banner -->
    <AhCard padding="sm">
      <div class="mon-top-toolbar">
        <div class="mon-filters-grid">
          <AhSelect
            v-model="rangeFilter"
            data-testid="mon-filter-range"
            :label="t('monitoring.timeRange')"
            :options="rangeOptions"
            @update:model-value="fetchDashboard"
          />
          <AhSelect
            v-model="runTypeFilter"
            data-testid="mon-filter-type"
            :label="t('monitoring.runType')"
            :options="runTypeOptions"
            @update:model-value="fetchDashboard"
          />
          <AhInput
            v-model="modelFilter"
            data-testid="mon-filter-model"
            :label="t('monitoring.model')"
            :placeholder="t('monitoring.modelPlaceholder')"
            @keydown.enter="fetchDashboard"
          />
          <AhSelect
            v-model="statusFilter"
            data-testid="mon-filter-status"
            :label="t('monitoring.status')"
            :options="statusOptions"
            @update:model-value="fetchDashboard"
          />
        </div>

        <div class="mon-toolbar-right">
          <AhSwitch
            v-model="autoRefresh"
            data-testid="mon-auto-refresh-toggle"
            :label="t('monitoring.autoRefresh')"
          />
          <AhButton
            data-testid="mon-refresh-btn"
            variant="secondary"
            :loading="loading"
            @click="fetchDashboard"
          >
            <template #icon-left>
              <AhIcon name="refresh" :size="14" />
            </template>
            {{ t('common.refresh') }}
          </AhButton>
        </div>
      </div>

      <div class="mon-langsmith-banner">
        <div class="mon-langsmith-left">
          <span data-testid="mon-langsmith-badge" class="mon-ls-badge">
            <AhStatusDot :status="langsmithDotState" />
            <strong>{{ langsmithLabel }}</strong>
          </span>
          <span
            v-if="langsmithStatus?.last_error"
            class="mon-ls-error wrap-anywhere"
            :title="langsmithStatus.last_error"
          >
            {{ langsmithStatus.last_error }}
          </span>
          <span v-else class="mon-ls-note">
            {{ t('monitoring.lsLocalNote') }}
          </span>
        </div>

        <div class="mon-langsmith-links">
          <a
            v-if="safeLangsmithExternalUrl"
            data-testid="mon-langsmith-external-link"
            :href="safeLangsmithExternalUrl"
            target="_blank"
            rel="noopener noreferrer"
            class="mon-ext-link"
          >
            <span>{{ t('monitoring.openLangSmith') }}</span>
            <AhIcon name="external-link" :size="13" />
          </a>
          <RouterLink to="/settings#langsmith" class="mon-settings-link">
            {{ t('monitoring.langsmithSettings') }}
          </RouterLink>
        </div>
      </div>
    </AhCard>

    <!-- KPI Summary Row (5 Cards) -->
    <div class="mon-kpi-grid">
      <AhCard padding="sm">
        <div class="mon-kpi-card" data-testid="mon-kpi-tokens">
          <span class="mon-kpi-label">{{ t('monitoring.kpi.totalTokens') }}</span>
          <strong class="mon-kpi-value font-mono tabular-nums">
            {{ (summary?.total_tokens ?? 0).toLocaleString() }}
          </strong>
          <span class="mon-kpi-sub font-mono tabular-nums">
            {{
              t('monitoring.kpi.tokensInOut', {
                inCount: (summary?.prompt_tokens ?? 0).toLocaleString(),
                outCount: (summary?.completion_tokens ?? 0).toLocaleString(),
              })
            }}
          </span>
        </div>
      </AhCard>

      <AhCard padding="sm">
        <div class="mon-kpi-card" data-testid="mon-kpi-calls">
          <span class="mon-kpi-label">{{ t('monitoring.kpi.totalCalls') }}</span>
          <strong class="mon-kpi-value font-mono tabular-nums">
            {{ (summary?.total_calls ?? 0).toLocaleString() }}
          </strong>
          <span class="mon-kpi-sub">{{ t('monitoring.kpi.totalCallsSub') }}</span>
        </div>
      </AhCard>

      <AhCard padding="sm">
        <div class="mon-kpi-card" data-testid="mon-kpi-avg-latency">
          <span class="mon-kpi-label">{{ t('monitoring.kpi.avgLatency') }}</span>
          <strong class="mon-kpi-value font-mono tabular-nums">
            {{ Math.round(summary?.avg_latency_ms ?? 0) }} ms
          </strong>
          <span class="mon-kpi-sub">{{ t('monitoring.kpi.avgLatencySub') }}</span>
        </div>
      </AhCard>

      <AhCard padding="sm">
        <div class="mon-kpi-card" data-testid="mon-kpi-p95-latency">
          <span class="mon-kpi-label">{{ t('monitoring.kpi.p95Latency') }}</span>
          <strong class="mon-kpi-value font-mono tabular-nums">
            {{ Math.round(summary?.p95_latency_ms ?? 0) }} ms
          </strong>
          <span class="mon-kpi-sub">{{ t('monitoring.kpi.p95LatencySub') }}</span>
        </div>
      </AhCard>

      <AhCard padding="sm">
        <div class="mon-kpi-card" data-testid="mon-kpi-error-rate">
          <span class="mon-kpi-label">{{ t('monitoring.kpi.errorRate') }}</span>
          <strong class="mon-kpi-value font-mono tabular-nums">
            {{ formatErrorRate(summary?.error_rate) }}
          </strong>
          <span class="mon-kpi-sub">{{ t('monitoring.kpi.errorRateSub') }}</span>
        </div>
      </AhCard>
    </div>

    <!-- Provider / Model Breakdown Table -->
    <AhCard :title="t('monitoring.breakdownTitle')">
      <div class="table-scroll">
        <table data-testid="mon-model-breakdown-table" class="mon-table">
          <thead>
            <tr>
              <th>{{ t('monitoring.col.provider') }}</th>
              <th>{{ t('monitoring.col.model') }}</th>
              <th>{{ t('monitoring.col.type') }}</th>
              <th>{{ t('monitoring.col.calls') }}</th>
              <th>{{ t('monitoring.col.tokens') }}</th>
              <th>{{ t('monitoring.col.avgLatency') }}</th>
              <th>{{ t('monitoring.col.errors') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-if="!summary?.by_model?.length">
              <td colspan="7" class="mon-empty-cell">{{ t('monitoring.noModelUsage') }}</td>
            </tr>
            <tr
              v-for="(row, idx) in summary?.by_model ?? []"
              :key="`${row.provider}-${row.model}-${row.run_type}-${idx}`"
            >
              <td class="font-mono">{{ row.provider || t('monitoring.localProvider') }}</td>
              <td class="font-mono wrap-anywhere">{{ row.model || t('monitoring.defaultModel') }}</td>
              <td>
                <AhBadge variant="neutral">{{ row.run_type }}</AhBadge>
              </td>
              <td class="font-mono tabular-nums">{{ row.calls }}</td>
              <td>
                <div class="mon-token-bar-cell">
                  <span class="font-mono tabular-nums">
                    {{ row.prompt_tokens }} / {{ row.completion_tokens }} /
                    <strong>{{ row.total_tokens }}</strong>
                  </span>
                  <div class="mon-share-track">
                    <div
                      class="mon-share-fill"
                      :style="{ width: `${tokenSharePct(row.total_tokens)}%` }"
                    />
                  </div>
                </div>
              </td>
              <td class="font-mono tabular-nums">{{ Math.round(row.avg_latency_ms) }} ms</td>
              <td class="font-mono tabular-nums">
                <AhBadge :variant="row.error_count > 0 ? 'error' : 'success'" mono>
                  {{ row.error_count }}
                </AhBadge>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </AhCard>

    <!-- Trace Explorer & Span Waterfall -->
    <div class="pane-split mon-trace-split">
      <AhCard :title="t('monitoring.traceExplorer')" :subtitle="t('monitoring.tracesCount', { count: traces.length })">
        <div data-testid="mon-trace-list" class="mon-trace-list">
          <button
            v-for="tr in traces"
            :key="tr.trace_id || tr.id"
            type="button"
            :data-testid="`mon-trace-row-${tr.trace_id || tr.id}`"
            class="mon-trace-row"
            :class="{ 'is-active': selectedTraceId === (tr.trace_id || tr.id) }"
            @click="handleSelectTraceRow(tr)"
          >
            <div class="mon-trace-row-head">
              <strong class="wrap-anywhere">{{ tr.name }}</strong>
              <AhBadge :variant="statusBadgeVariant(tr.status)">{{ tr.status }}</AhBadge>
            </div>
            <div class="mon-trace-row-meta font-mono tabular-nums">
              <span class="id-chip">{{ (tr.trace_id || tr.id).slice(0, 12) }}</span>
              <span>{{ tr.total_tokens }} {{ t('common.tok') }}</span>
              <span>{{ Math.round(tr.latency_ms) }} ms</span>
              <span>{{ t('monitoring.spansCount', { count: tr.span_count }) }}</span>
              <AhBadge
                v-if="tr.langsmith_sync_status === 'synced'"
                variant="langsmith"
              >
                {{ t('monitoring.lsBadgeSynced') }}
              </AhBadge>
              <AhBadge
                v-else-if="tr.langsmith_sync_status === 'degraded'"
                variant="warning"
              >
                {{ t('monitoring.lsBadgeDegraded') }}
              </AhBadge>
            </div>
          </button>

          <AhEmptyState
            v-if="!loading && traces.length === 0"
            icon="monitoring"
            :title="t('monitoring.noTracesTitle')"
            :description="t('monitoring.noTracesDesc')"
          />
        </div>
      </AhCard>

      <AhCard
        :title="
          traceDetail
            ? t('monitoring.waterfallTitleSelected', { id: traceDetail.trace_id })
            : t('monitoring.waterfallTitle')
        "
        :subtitle="loadingDetail ? t('monitoring.loadingSpans') : undefined"
      >
        <div v-if="traceDetail" class="mon-inspector-stack">
          <div data-testid="mon-waterfall" class="mon-waterfall">
            <button
              v-for="row in waterfallRows"
              :key="row.span.id"
              type="button"
              :data-testid="`mon-waterfall-span-${row.span.id}`"
              class="mon-waterfall-row"
              :class="{ 'is-active': selectedSpan?.id === row.span.id }"
              @click="selectedSpanId = row.span.id"
            >
              <div
                class="mon-waterfall-label"
                :style="{ paddingLeft: `${row.depth * 16}px` }"
              >
                <AhStatusDot
                  :status="row.span.status === 'ok' ? 'ok' : row.span.status === 'error' ? 'error' : 'running'"
                />
                <span class="mon-span-name wrap-anywhere">{{ row.span.name }}</span>
                <AhBadge variant="neutral">{{ row.span.run_type }}</AhBadge>
              </div>
              <div class="mon-waterfall-bar-wrap">
                <div class="mon-waterfall-track">
                  <div
                    class="mon-waterfall-bar"
                    :class="`is-${row.span.status}`"
                    :style="{ left: `${row.leftPct}%`, width: `${row.widthPct}%` }"
                  />
                </div>
                <span class="mon-waterfall-ms font-mono tabular-nums">
                  {{ Math.round(row.span.latency_ms) }} ms
                </span>
              </div>
            </button>
          </div>

          <div v-if="selectedSpan" data-testid="mon-span-detail" class="mon-span-detail">
            <div class="mon-span-detail-head">
              <div>
                <h4 class="mon-span-detail-title">{{ selectedSpan.name }}</h4>
                <div class="mon-span-detail-meta font-mono tabular-nums">
                  <span>{{ t('monitoring.spanId', { id: selectedSpan.id }) }}</span>
                  <span>{{ t('monitoring.spanType', { type: selectedSpan.run_type }) }}</span>
                  <span v-if="selectedSpan.model">
                    {{ t('monitoring.spanModel', { model: selectedSpan.model }) }}
                  </span>
                  <span>{{ t('monitoring.spanTokens', { tokens: selectedSpan.total_tokens }) }}</span>
                  <span>
                    {{ t('monitoring.spanLatency', { latency: Math.round(selectedSpan.latency_ms) }) }}
                  </span>
                </div>
              </div>
              <a
                v-if="isSafeHttpUrl(selectedSpan.langsmith_url)"
                :href="selectedSpan.langsmith_url"
                target="_blank"
                rel="noopener noreferrer"
                class="mon-ext-link"
              >
                {{ t('monitoring.langsmithSpan') }}
                <AhIcon name="external-link" :size="12" />
              </a>
            </div>

            <div v-if="selectedSpan.error_message" class="mon-span-error wrap-anywhere">
              {{ selectedSpan.error_message }}
            </div>

            <div class="mon-span-json-grid">
              <AhJsonViewer :label="t('monitoring.inputsLabel')" :value="selectedSpan.inputs" />
              <AhJsonViewer :label="t('monitoring.outputsLabel')" :value="selectedSpan.outputs" />
            </div>
          </div>
        </div>

        <AhEmptyState
          v-else
          icon="monitoring"
          :title="t('monitoring.selectTraceTitle')"
          :description="t('monitoring.selectTraceDesc')"
        />
      </AhCard>
    </div>
  </div>
</template>

<style scoped>
.monitoring-view {
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
  max-width: 100%;
}

.mon-error-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
}

.mon-error-copy,
.mon-error-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.mon-error-copy {
  color: var(--status-error);
}

.mon-top-toolbar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.mon-filters-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(140px, 1fr));
  gap: var(--space-3);
  flex: 1;
  min-width: 0;
}

.mon-toolbar-right {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.mon-langsmith-banner {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.mon-langsmith-left,
.mon-langsmith-links {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  min-width: 0;
}

.mon-ls-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 4px var(--space-3);
  border-radius: var(--radius-pill);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  font-size: var(--text-xs);
}

.mon-ls-error {
  font-size: var(--text-xs);
  color: var(--status-warning);
}

.mon-ls-note {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.mon-ext-link,
.mon-settings-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--accent-primary-hover);
  text-decoration: underline;
}

.mon-kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--space-3);
}

.mon-kpi-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  min-width: 0;
}

.mon-kpi-label {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.mon-kpi-value {
  font-size: var(--text-xl);
  color: var(--text-primary);
}

.mon-kpi-sub {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.mon-table th,
.mon-table td {
  padding: var(--space-2) var(--space-3);
  text-align: left;
  border-bottom: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
}

.mon-table th {
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-weight: 600;
}

.mon-empty-cell {
  text-align: center;
  color: var(--text-muted);
  padding: var(--space-4);
}

.mon-token-bar-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 140px;
}

.mon-share-track {
  height: 5px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-inset);
  overflow: hidden;
}

.mon-share-fill {
  height: 100%;
  background-color: var(--accent-primary);
  border-radius: var(--radius-pill);
}

.mon-trace-split {
  grid-template-columns: minmax(0, 42%) minmax(0, 58%);
  align-items: start;
}

.mon-trace-list,
.mon-inspector-stack,
.mon-waterfall {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.mon-trace-row {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  text-align: left;
  min-width: 0;
}

.mon-trace-row:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-hover);
}

.mon-trace-row.is-active {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.mon-trace-row-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: var(--text-sm);
}

.mon-trace-row-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.mon-waterfall-row {
  display: grid;
  grid-template-columns: minmax(0, 55%) minmax(0, 45%);
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  text-align: left;
  min-width: 0;
}

.mon-waterfall-row:hover {
  border-color: var(--border-strong);
}

.mon-waterfall-row.is-active {
  border-color: var(--accent-primary);
  background-color: var(--accent-primary-soft);
}

.mon-waterfall-label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.mon-span-name {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
}

.mon-waterfall-bar-wrap {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.mon-waterfall-track {
  position: relative;
  flex: 1;
  height: 8px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-inset);
  overflow: hidden;
  min-width: 60px;
}

.mon-waterfall-bar {
  position: absolute;
  top: 0;
  bottom: 0;
  border-radius: var(--radius-pill);
  background-color: var(--accent-primary);
}

.mon-waterfall-bar.is-ok {
  background-color: var(--status-success);
}

.mon-waterfall-bar.is-error {
  background-color: var(--status-error);
}

.mon-waterfall-bar.is-running {
  background-color: var(--status-running);
}

.mon-waterfall-ms {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: nowrap;
}

.mon-span-detail {
  margin-top: var(--space-2);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-default);
  background-color: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.mon-span-detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.mon-span-detail-title {
  margin: 0;
  font-size: var(--text-sm);
  font-weight: 600;
}

.mon-span-detail-meta {
  margin-top: var(--space-1);
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.mon-span-error {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background-color: var(--status-error-soft);
  border: 1px solid var(--status-error);
  color: var(--status-error);
  font-size: var(--text-xs);
}

.mon-span-json-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

@media (max-width: 1199px) {
  .mon-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .mon-filters-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 767px) {
  .mon-kpi-grid,
  .mon-filters-grid,
  .mon-waterfall-row,
  .mon-span-json-grid {
    grid-template-columns: 1fr;
  }
}
</style>
