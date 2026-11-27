<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import type { WorkflowNode, WorkflowNodeType, WorkflowStepLog } from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhIcon, { type IconName } from '@/components/ui/AhIcon.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import { getNodeOutputSchema, resolveNodeOutputKey } from './nodeOutputs';
import { t } from '@/i18n';

export interface FlowNodeData {
  node: WorkflowNode;
  isSelected: boolean;
  isEntry: boolean;
  hasValidationError: boolean;
  stepLog?: WorkflowStepLog;
  statusText?: string;
}

const props = defineProps<{
  id: string;
  data: FlowNodeData;
}>();

const emit = defineEmits<{
  (e: 'select', nodeId: string): void;
  (e: 'remove', nodeId: string): void;
}>();

const node = computed(() => props.data.node);

const iconName = computed<IconName>(() => {
  const map: Record<WorkflowNodeType, IconName> = {
    intent: 'sparkles',
    llm: 'chat',
    wiki: 'wiki',
    ocr: 'ocr',
    tool: 'tools',
    mcp: 'server',
    condition: 'sliders',
    output: 'check',
  };
  return map[node.value.type] ?? 'workflow';
});

const outputKey = computed(() => resolveNodeOutputKey(node.value));
const outputFields = computed(() => getNodeOutputSchema(node.value.type).slice(0, 2));

const summaryLine = computed<string>(() => {
  const cfg = node.value.config ?? {};
  switch (node.value.type) {
    case 'llm': {
      const prompt = String(cfg.prompt ?? '').trim();
      const profile = cfg.llm_profile_id ? `[${String(cfg.llm_profile_id)}] ` : '';
      return `${profile}${prompt}`.trim() || '{{input}}';
    }
    case 'intent':
      return String(cfg.text ?? '{{input}}');
    case 'wiki': {
      const mode = String(cfg.mode ?? 'hybrid');
      const topK = cfg.top_k ?? 5;
      const extras: string[] = [];
      if (cfg.use_query_rewrite) extras.push('rewrite');
      if (cfg.use_rerank) extras.push('rerank');
      const suffix = extras.length ? ` · ${extras.join('+')}` : '';
      return `${mode} · top ${topK}${suffix}`;
    }
    case 'ocr':
      return String(cfg.job_id || 'job_id');
    case 'tool':
      return String(cfg.tool_name || 'tool');
    case 'mcp':
      return `${String(cfg.server_id || 'mcp')} / ${String(cfg.tool_name || 'tool')}`;
    case 'condition': {
      const lhs = cfg.value ? `${String(cfg.value)} ` : '';
      if ('equals' in cfg) return `${lhs}== "${String(cfg.equals ?? '')}"`;
      if ('regex' in cfg) return `${lhs}~= /${String(cfg.regex ?? '')}/`;
      if ('truthy' in cfg) return `${lhs}truthy`;
      return `${lhs}contains "${String(cfg.contains ?? '')}"`;
    }
    case 'output':
      return String(cfg.template ?? '{{last_output}}');
    default:
      return '';
  }
});

const stepStatus = computed(() => props.data.stepLog?.status ?? null);

const statusDotKind = computed<'idle' | 'running' | 'success' | 'warning' | 'error'>(() => {
  switch (stepStatus.value) {
    case 'completed':
      return 'success';
    case 'running':
      return 'running';
    case 'failed':
      return 'error';
    case 'skipped':
      return 'warning';
    default:
      return 'idle';
  }
});

const statusBadgeVariant = computed<'neutral' | 'info' | 'success' | 'warning' | 'error'>(() => {
  switch (stepStatus.value) {
    case 'completed':
      return 'success';
    case 'running':
      return 'info';
    case 'failed':
      return 'error';
    case 'skipped':
      return 'warning';
    default:
      return 'neutral';
  }
});
</script>

<template>
  <div
    class="vf-agent-node"
    :class="[
      `type-${node.type}`,
      {
        'is-selected': data.isSelected,
        'has-validation-error': data.hasValidationError,
        'is-running': stepStatus === 'running',
        'is-completed': stepStatus === 'completed',
        'is-failed': stepStatus === 'failed',
      },
    ]"
    :data-testid="`wf-node-card-${node.id}`"
    @click.stop="emit('select', node.id)"
  >
    <!-- Input Handle -->
    <Handle
      id="in"
      type="target"
      :position="Position.Left"
      class="vf-handle vf-handle-in nodrag nopan"
      :data-testid="`wf-handle-in-${node.id}`"
    />

    <!-- Minimalist Header -->
    <div class="vf-node-header">
      <div class="vf-node-header-left">
        <span class="vf-node-icon-box" :class="`type-${node.type}`">
          <AhIcon :name="iconName" :size="13" />
        </span>
        <div class="vf-node-titles">
          <span class="vf-node-name" :title="node.name || node.id">{{ node.name || node.id }}</span>
          <div class="vf-node-sub">
            <span class="vf-node-type-pill font-mono">{{ node.type }}</span>
            <span class="vf-node-id font-mono">{{ node.id }}</span>
          </div>
        </div>
      </div>

      <div class="vf-node-header-right">
        <AhBadge v-if="data.isEntry" variant="primary" size="sm">
          {{ t('workflow.entryBadge') }}
        </AhBadge>
        <button
          type="button"
          class="vf-node-remove nodrag nopan"
          :title="t('workflow.removeNode')"
          :aria-label="t('workflow.removeNode')"
          :data-testid="`wf-node-remove-${node.id}`"
          @click.stop="emit('remove', node.id)"
        >
          <AhIcon name="trash" :size="12" />
        </button>
      </div>
    </div>

    <!-- Body -->
    <div class="vf-node-body">
      <div class="vf-node-summary font-mono" :title="summaryLine">
        {{ summaryLine }}
      </div>

      <!-- Output Parameter Strip (Dify / Coze style) -->
      <div class="vf-node-output-row" :data-testid="`wf-node-output-${node.id}`">
        <span class="vf-out-label font-mono">{{ t('workflow.nodeOutBadge') }}</span>
        <div class="vf-out-pills font-mono">
          <span v-if="outputKey" class="vf-out-var-pill">vars.{{ outputKey }}</span>
          <template v-else>
            <span
              v-for="field in outputFields"
              :key="field.key"
              class="vf-out-field-pill"
            >
              {{ field.key }}
            </span>
          </template>
        </div>
      </div>

      <!-- Live Execution Status Strip -->
      <div v-if="data.stepLog" class="vf-node-run-strip">
        <div class="vf-node-run-left">
          <AhStatusDot :status="statusDotKind" size="sm" />
          <AhBadge :variant="statusBadgeVariant" size="sm">
            {{ data.statusText || data.stepLog.status }}
          </AhBadge>
        </div>
        <span
          v-if="data.stepLog.latency_ms !== undefined && data.stepLog.latency_ms !== null"
          class="vf-node-latency font-mono tabular-nums"
        >
          {{ Math.round(data.stepLog.latency_ms) }}ms
        </span>
      </div>

      <!-- Condition Branch Lanes + Dedicated Dual Handles -->
      <div v-if="node.type === 'condition'" class="vf-branch-stack">
        <div class="vf-branch-row is-true">
          <span class="vf-branch-tag font-mono">{{ t('workflow.branchTrue') }}</span>
          <div class="vf-branch-targets">
            <span
              v-for="targetId in node.branches?.true ?? []"
              :key="`t-${targetId}`"
              class="vf-target-chip font-mono"
            >
              {{ targetId }}
            </span>
            <span v-if="!(node.branches?.true?.length)" class="vf-branch-empty">
              {{ t('workflow.branchEmpty') }}
            </span>
          </div>
          <Handle
            id="true"
            type="source"
            :position="Position.Right"
            class="vf-handle vf-handle-branch vf-handle-true nodrag nopan"
            :data-testid="`wf-handle-true-${node.id}`"
          />
        </div>

        <div class="vf-branch-row is-false">
          <span class="vf-branch-tag font-mono">{{ t('workflow.branchFalse') }}</span>
          <div class="vf-branch-targets">
            <span
              v-for="targetId in node.branches?.false ?? []"
              :key="`f-${targetId}`"
              class="vf-target-chip font-mono"
            >
              {{ targetId }}
            </span>
            <span v-if="!(node.branches?.false?.length)" class="vf-branch-empty">
              {{ t('workflow.branchEmpty') }}
            </span>
          </div>
          <Handle
            id="false"
            type="source"
            :position="Position.Right"
            class="vf-handle vf-handle-branch vf-handle-false nodrag nopan"
            :data-testid="`wf-handle-false-${node.id}`"
          />
        </div>
      </div>

      <!-- Standard Next Targets Summary -->
      <div v-else-if="node.next?.length" class="vf-next-strip font-mono">
        <span class="vf-next-arrow">{{ t('workflow.nextArrow') }}</span>
        <span v-for="targetId in node.next" :key="targetId" class="vf-target-chip">
          {{ targetId }}
        </span>
      </div>
    </div>

    <!-- Standard Output Handle -->
    <Handle
      v-if="node.type !== 'condition'"
      id="out"
      type="source"
      :position="Position.Right"
      class="vf-handle vf-handle-out nodrag nopan"
      :data-testid="`wf-handle-out-${node.id}`"
    />
  </div>
</template>

<style scoped>
.vf-agent-node {
  position: relative;
  width: 262px;
  border-radius: 12px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-sm);
  color: var(--text-primary);
  cursor: grab;
  transition: border-color 150ms ease, box-shadow 150ms ease;
  user-select: none;
}

.vf-agent-node:active {
  cursor: grabbing;
}

.vf-agent-node:hover {
  border-color: var(--border-strong);
  box-shadow: var(--shadow-md);
}

.vf-agent-node.is-selected {
  border-color: var(--accent-primary);
  box-shadow: var(--focus-ring), var(--shadow-md);
}

.vf-agent-node.has-validation-error,
.vf-agent-node.is-failed {
  border-color: var(--status-error);
  box-shadow: 0 0 0 2px var(--status-error-soft), var(--shadow-sm);
}

.vf-agent-node.is-running {
  border-color: var(--status-running);
  box-shadow: 0 0 0 3px var(--status-running-soft), var(--shadow-md);
}

.vf-agent-node.is-completed {
  border-color: color-mix(in srgb, var(--status-success) 60%, var(--border-default));
}

.vf-node-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px 9px;
  border-bottom: 1px solid var(--border-subtle);
}

.vf-node-header-left {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  flex: 1;
}

.vf-node-icon-box {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: 7px;
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
}

.vf-node-icon-box.type-intent {
  background-color: var(--domain-intent-soft);
  color: var(--domain-intent);
}
.vf-node-icon-box.type-wiki {
  background-color: var(--domain-wiki-soft);
  color: var(--domain-wiki);
}
.vf-node-icon-box.type-ocr {
  background-color: var(--domain-ocr-soft);
  color: var(--domain-ocr);
}
.vf-node-icon-box.type-tool {
  background-color: var(--domain-tool-soft);
  color: var(--domain-tool);
}
.vf-node-icon-box.type-mcp {
  background-color: var(--domain-mcp-soft);
  color: var(--domain-mcp);
}
.vf-node-icon-box.type-condition {
  background-color: var(--status-warning-soft);
  color: var(--status-warning);
}
.vf-node-icon-box.type-output {
  background-color: var(--status-success-soft);
  color: var(--status-success);
}

.vf-node-titles {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.vf-node-name {
  font-size: 13px;
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vf-node-sub {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.vf-node-type-pill {
  font-size: 10px;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

.vf-node-id {
  font-size: 10px;
  color: var(--text-muted);
  opacity: 0.85;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vf-node-header-right {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.vf-node-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  opacity: 0.6;
  transition: opacity 120ms ease, background-color 120ms ease, color 120ms ease;
}

.vf-agent-node:hover .vf-node-remove,
.vf-agent-node.is-selected .vf-node-remove {
  opacity: 1;
}

.vf-node-remove:hover {
  background-color: var(--status-error-soft);
  color: var(--status-error);
}

.vf-node-body {
  padding: 9px 12px 11px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.vf-node-summary {
  font-size: 11px;
  color: var(--text-secondary);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  padding: 5px 8px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vf-node-output-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 2px;
}

.vf-out-label {
  font-size: 10px;
  font-weight: 600;
  color: var(--text-muted);
  letter-spacing: 0.04em;
  flex-shrink: 0;
}

.vf-out-pills {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  justify-content: flex-end;
  min-width: 0;
}

.vf-out-var-pill {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 5px;
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
  max-width: 170px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.vf-out-field-pill {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 5px;
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}

.vf-node-run-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 2px;
}

.vf-node-run-left {
  display: flex;
  align-items: center;
  gap: 6px;
}

.vf-node-latency {
  font-size: 11px;
  color: var(--text-muted);
}

.vf-branch-stack {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.vf-branch-row {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 4px 8px;
  border-radius: 6px;
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  font-size: 11px;
}

.vf-branch-row.is-true .vf-branch-tag {
  color: var(--status-success);
}

.vf-branch-row.is-false .vf-branch-tag {
  color: var(--status-warning);
}

.vf-branch-tag {
  font-weight: 600;
  font-size: 10px;
  flex-shrink: 0;
}

.vf-branch-targets {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  min-width: 0;
  justify-content: flex-end;
}

.vf-target-chip {
  font-size: 10px;
  color: var(--text-secondary);
  background-color: var(--bg-elevated);
  padding: 1px 5px;
  border-radius: 4px;
}

.vf-branch-empty,
.vf-next-arrow {
  color: var(--text-muted);
  font-size: 10.5px;
}

.vf-next-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  padding-top: 2px;
  border-top: 1px solid var(--border-subtle);
}

/* Precision Connection Ports */
.vf-handle {
  width: 12px;
  height: 12px;
  border-radius: 9999px;
  border: 2px solid var(--bg-surface);
  background-color: var(--border-strong);
  box-shadow: 0 0 0 1px var(--border-default);
  cursor: crosshair !important;
  z-index: 30;
  transition: transform 120ms ease, background-color 120ms ease, box-shadow 120ms ease;
}

.vf-agent-node:hover .vf-handle,
.vf-agent-node.is-selected .vf-handle {
  background-color: var(--accent-primary);
  box-shadow: 0 0 0 2px var(--accent-primary-soft);
}

.vf-handle:hover {
  transform: scale(1.3);
  background-color: var(--accent-primary-hover) !important;
}

.vf-handle-in {
  left: -6px;
}

.vf-handle-out {
  right: -6px;
}

.vf-handle-branch {
  right: -18px;
  top: 50%;
}

.vf-handle-true {
  background-color: var(--status-success) !important;
}

.vf-handle-false {
  background-color: var(--status-warning) !important;
}
</style>
