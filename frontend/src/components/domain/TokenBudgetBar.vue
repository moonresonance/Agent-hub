<script setup lang="ts">
import { computed } from 'vue';
import type { TokenBudget } from '@/api/types';
import { t } from '@/i18n';
import AhBadge from '@/components/ui/AhBadge.vue';

const props = withDefaults(
  defineProps<{
    budget: TokenBudget;
    compact?: boolean;
    showLegend?: boolean;
  }>(),
  {
    compact: false,
    showLegend: true,
  },
);

function nonNeg(value: unknown): number {
  const num = Number(value);
  return Number.isFinite(num) && num > 0 ? num : 0;
}

const maxTokens = computed(() => nonNeg(props.budget.max_tokens));
const systemTokens = computed(() => nonNeg(props.budget.system_tokens));
const summaryTokens = computed(() => nonNeg(props.budget.summary_tokens));
const pinnedTokens = computed(() => nonNeg(props.budget.pinned_tokens));
const historyTokens = computed(() => nonNeg(props.budget.history_tokens));

const usedSum = computed(
  () => systemTokens.value + summaryTokens.value + pinnedTokens.value + historyTokens.value,
);

const displayUsed = computed(() => {
  const raw = props.budget.total_used;
  if (raw === undefined || raw === null) return usedSum.value;
  return nonNeg(raw);
});

const isOverBudget = computed(() =>
  maxTokens.value > 0 ? displayUsed.value > maxTokens.value : displayUsed.value > 0,
);

const overflowTokens = computed(() => Math.max(0, displayUsed.value - maxTokens.value));
const freeHeadroom = computed(() => Math.max(0, maxTokens.value - usedSum.value));

const barDenom = computed(() => Math.max(1, maxTokens.value, usedSum.value));

function segmentPct(value: number): number {
  const pct = (value / barDenom.value) * 100;
  return Math.min(100, Math.max(0, pct));
}

const usagePct = computed(() => {
  if (maxTokens.value <= 0) {
    return displayUsed.value > 0 ? 100 : 0;
  }
  return Math.round((displayUsed.value / maxTokens.value) * 100);
});

interface BudgetSegment {
  key: 'system' | 'summary' | 'pinned' | 'history' | 'free';
  label: string;
  tokens: number;
  pct: number;
  color: string;
  testId: string;
}

const segments = computed<BudgetSegment[]>(() => [
  {
    key: 'system',
    label: t('budget.system'),
    tokens: systemTokens.value,
    pct: segmentPct(systemTokens.value),
    color: 'var(--accent-primary)',
    testId: 'token-segment-system',
  },
  {
    key: 'summary',
    label: t('budget.summary'),
    tokens: summaryTokens.value,
    pct: segmentPct(summaryTokens.value),
    color: 'var(--domain-intent)',
    testId: 'token-segment-summary',
  },
  {
    key: 'pinned',
    label: t('budget.pinned'),
    tokens: pinnedTokens.value,
    pct: segmentPct(pinnedTokens.value),
    color: 'var(--domain-wiki)',
    testId: 'token-segment-pinned',
  },
  {
    key: 'history',
    label: t('budget.history'),
    tokens: historyTokens.value,
    pct: segmentPct(historyTokens.value),
    color: 'var(--status-running)',
    testId: 'token-segment-history',
  },
  {
    key: 'free',
    label: t('budget.free'),
    tokens: freeHeadroom.value,
    pct: segmentPct(freeHeadroom.value),
    color: 'var(--bg-inset)',
    testId: 'token-segment-free',
  },
]);
</script>

<template>
  <div
    class="token-budget-bar"
    :class="{ 'is-compact': compact, 'is-over-budget': isOverBudget }"
    data-testid="token-budget-bar"
  >
    <div class="token-budget-header">
      <span v-if="!compact" class="token-budget-title">{{ t('budget.title') }}</span>
      <div class="token-budget-metrics">
        <span class="font-mono tabular-nums token-budget-used" data-testid="token-budget-used">
          {{
            t('budget.usageSummary', {
              used: displayUsed.toLocaleString(),
              max: maxTokens.toLocaleString(),
              pct: usagePct,
            })
          }}
        </span>
        <AhBadge
          v-if="isOverBudget"
          variant="error"
          size="sm"
          mono
          data-testid="token-budget-overflow"
        >
          {{ t('budget.overflow', { count: overflowTokens.toLocaleString() }) }}
        </AhBadge>
      </div>
    </div>

    <div class="token-budget-track" role="img" :aria-label="t('budget.ariaLabel', { pct: usagePct })">
      <div
        v-for="seg in segments"
        :key="seg.key"
        class="token-budget-segment"
        :data-testid="seg.testId"
        :style="{ width: `${seg.pct}%`, backgroundColor: seg.color }"
        :title="t('budget.segmentTitle', { label: seg.label, tokens: seg.tokens.toLocaleString() })"
      />
    </div>

    <div
      v-if="!compact && showLegend"
      class="token-budget-legend"
      data-testid="token-budget-legend"
    >
      <div v-for="seg in segments" :key="seg.key" class="token-legend-item">
        <span class="token-legend-dot" :style="{ backgroundColor: seg.color }" aria-hidden="true" />
        <span class="token-legend-label">{{ seg.label }}</span>
        <span class="token-legend-val font-mono tabular-nums">{{ seg.tokens.toLocaleString() }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.token-budget-bar {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-width: 0;
}

.token-budget-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.token-budget-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.token-budget-metrics {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.token-budget-used {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.token-budget-bar.is-over-budget .token-budget-used {
  color: var(--status-error);
}

.token-budget-track {
  display: flex;
  width: 100%;
  height: 12px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  overflow: hidden;
}

.token-budget-bar.is-compact .token-budget-track {
  height: 8px;
}

.token-budget-segment {
  height: 100%;
  transition: width 0.2s ease;
  min-width: 0;
}

.token-budget-legend {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-4);
}

.token-legend-item {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.token-legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  border: 1px solid var(--border-default);
  flex-shrink: 0;
}

.token-legend-val {
  color: var(--text-primary);
}
</style>
