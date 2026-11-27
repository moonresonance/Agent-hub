<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import {
  ConnectionLineType,
  ConnectionMode,
  MarkerType,
  Panel,
  VueFlow,
  useVueFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type EdgeMouseEvent,
  type Node,
  type NodeDragEvent,
} from '@vue-flow/core';
import { Background } from '@vue-flow/background';
import { Controls } from '@vue-flow/controls';
import { MiniMap } from '@vue-flow/minimap';
import '@vue-flow/core/dist/style.css';
import '@vue-flow/core/dist/theme-default.css';
import '@vue-flow/controls/dist/style.css';
import '@vue-flow/minimap/dist/style.css';
import type {
  WorkflowDefinition,
  WorkflowEdge,
  WorkflowNodeType,
  WorkflowStepLog,
} from '@/api/types';
import AhButton from '@/components/ui/AhButton.vue';
import AhIcon, { type IconName } from '@/components/ui/AhIcon.vue';
import WorkflowFlowNode, { type FlowNodeData } from './WorkflowFlowNode.vue';
import {
  computeAutoLayout,
  resolveDisplayPositions,
  wouldCreateCycle,
  type NodePosition,
} from './layout';
import { t } from '@/i18n';

export interface EdgeConnectionPayload {
  source: string;
  target: string;
  condition?: 'true' | 'false' | null;
}

const props = defineProps<{
  workflowKey: string;
  definition: WorkflowDefinition;
  selectedNodeId: string | null;
  nodeIssues: Record<string, string[]>;
  stepLogByNodeId: Record<string, WorkflowStepLog>;
  statusLabelFn: (status?: string | null) => string;
}>();

const emit = defineEmits<{
  (e: 'select-node', nodeId: string): void;
  (e: 'remove-node', nodeId: string): void;
  (e: 'pane-click'): void;
  (e: 'node-position-change', payload: { nodeId: string; position: NodePosition }): void;
  (e: 'batch-position-change', positions: Record<string, NodePosition>): void;
  (e: 'connect-edge', payload: EdgeConnectionPayload): void;
  (e: 'remove-edge', payload: EdgeConnectionPayload): void;
  (e: 'connect-error', message: string): void;
  (e: 'drop-node', payload: { type: WorkflowNodeType; position?: NodePosition }): void;
}>();

interface PaletteItem {
  type: WorkflowNodeType;
  icon: IconName;
  labelKey:
    | 'workflow.palette.intent'
    | 'workflow.palette.llm'
    | 'workflow.palette.wiki'
    | 'workflow.palette.ocr'
    | 'workflow.palette.tool'
    | 'workflow.palette.mcp'
    | 'workflow.palette.condition'
    | 'workflow.palette.output';
}

const PALETTE_ITEMS: PaletteItem[] = [
  { type: 'intent', icon: 'sparkles', labelKey: 'workflow.palette.intent' },
  { type: 'llm', icon: 'chat', labelKey: 'workflow.palette.llm' },
  { type: 'wiki', icon: 'wiki', labelKey: 'workflow.palette.wiki' },
  { type: 'ocr', icon: 'ocr', labelKey: 'workflow.palette.ocr' },
  { type: 'tool', icon: 'tools', labelKey: 'workflow.palette.tool' },
  { type: 'mcp', icon: 'server', labelKey: 'workflow.palette.mcp' },
  { type: 'condition', icon: 'sliders', labelKey: 'workflow.palette.condition' },
  { type: 'output', icon: 'check', labelKey: 'workflow.palette.output' },
];

const flowId = `agent-hub-wf-${Math.random().toString(36).slice(2, 9)}`;
const { fitView, screenToFlowCoordinate, updateNodeInternals } = useVueFlow(flowId);

const isDragOver = ref(false);
const selectedEdge = ref<EdgeConnectionPayload | null>(null);

watch(
  () => props.workflowKey,
  () => {
    selectedEdge.value = null;
    void nextTick(() => {
      try {
        updateNodeInternals(props.definition.nodes.map((n) => n.id));
        void fitView({ padding: 0.24, duration: 180 });
      } catch {
        // Safe fallback in headless/non-layout environments
      }
    });
  },
);

watch(
  () => props.definition.nodes.map((n) => `${n.id}:${n.type}`).join('|'),
  () => {
    void nextTick(() => {
      try {
        updateNodeInternals(props.definition.nodes.map((n) => n.id));
      } catch {
        // Safe fallback in headless/non-layout environments
      }
    });
  },
);

function normalizeEdgeList(): WorkflowEdge[] {
  const seen = new Set<string>();
  const out: WorkflowEdge[] = [];
  const push = (source: string, target: string, condition?: string | null) => {
    if (!source || !target) return;
    const cond = condition ?? null;
    const key = `${source}->${target}:${cond ?? ''}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(cond ? { source, target, condition: cond } : { source, target });
  };

  for (const node of props.definition.nodes) {
    if (node.type === 'condition') {
      for (const tgt of node.branches?.true ?? []) push(node.id, tgt, 'true');
      for (const tgt of node.branches?.false ?? []) push(node.id, tgt, 'false');
    } else {
      for (const tgt of node.next ?? []) push(node.id, tgt, null);
    }
  }
  for (const edge of props.definition.edges ?? []) {
    push(edge.source ?? edge.from ?? '', edge.target ?? edge.to ?? '', edge.condition ?? null);
  }
  return out;
}

const canonicalEdges = computed<WorkflowEdge[]>(() => normalizeEdgeList());

const displayPositions = computed<Record<string, NodePosition>>(() =>
  resolveDisplayPositions(props.definition.nodes, canonicalEdges.value),
);

const flowNodes = computed<Node<FlowNodeData>[]>(() =>
  props.definition.nodes.map((node) => {
    const stepLog = props.stepLogByNodeId[node.id];
    return {
      id: node.id,
      type: 'agent',
      position: displayPositions.value[node.id] ?? { x: 60, y: 72 },
      selected: node.id === props.selectedNodeId,
      data: {
        node,
        isSelected: node.id === props.selectedNodeId,
        isEntry: props.definition.entry_node_id === node.id,
        hasValidationError: Boolean(props.nodeIssues[node.id]?.length),
        stepLog,
        statusText: stepLog ? props.statusLabelFn(stepLog.status) : undefined,
      },
    };
  }),
);

function makeEdgeId(source: string, target: string, condition?: string | null): string {
  return `e:${source}:${condition ?? 'next'}->${target}`;
}

const flowEdges = computed<Edge[]>(() => {
  const nodeIds = new Set(props.definition.nodes.map((n) => n.id));
  return canonicalEdges.value
    .filter((edge) => {
      const src = edge.source ?? edge.from ?? '';
      const tgt = edge.target ?? edge.to ?? '';
      return nodeIds.has(src) && nodeIds.has(tgt);
    })
    .map((edge) => {
      const src = edge.source ?? edge.from ?? '';
      const tgt = edge.target ?? edge.to ?? '';
      const cond = edge.condition === 'true' || edge.condition === 'false' ? edge.condition : null;
      const srcStatus = props.stepLogByNodeId[src]?.status;
      const tgtStatus = props.stepLogByNodeId[tgt]?.status;
      const isRunningEdge = srcStatus === 'running' || tgtStatus === 'running';
      const isCompletedEdge = srcStatus === 'completed' && tgtStatus === 'completed';

      let strokeColor = 'var(--text-muted)';
      let markerColor = '#71717a';
      if (isRunningEdge) {
        strokeColor = 'var(--status-running)';
        markerColor = '#38bdf8';
      } else if (isCompletedEdge) {
        strokeColor = 'var(--status-success)';
        markerColor = '#34d399';
      } else if (cond === 'true') {
        strokeColor = 'var(--status-success)';
        markerColor = '#34d399';
      } else if (cond === 'false') {
        strokeColor = 'var(--status-warning)';
        markerColor = '#fbbf24';
      }

      const isSelected =
        selectedEdge.value?.source === src &&
        selectedEdge.value?.target === tgt &&
        (selectedEdge.value?.condition ?? null) === cond;

      return {
        id: makeEdgeId(src, tgt, cond),
        source: src,
        target: tgt,
        sourceHandle: cond ?? 'out',
        targetHandle: 'in',
        type: 'default',
        animated: isRunningEdge,
        selected: isSelected,
        label: cond ? cond.toUpperCase() : undefined,
        labelStyle: cond
          ? {
              fill: cond === 'true' ? '#34d399' : '#fbbf24',
              fontWeight: 600,
              fontSize: '10px',
              fontFamily: 'var(--font-mono)',
            }
          : undefined,
        labelBgStyle: cond
          ? {
              fill: 'var(--bg-surface)',
              fillOpacity: 0.96,
              stroke: cond === 'true' ? 'rgba(52, 211, 153, 0.35)' : 'rgba(251, 191, 36, 0.35)',
              strokeWidth: 1,
            }
          : undefined,
        labelBgPadding: [6, 3] as [number, number],
        labelBgBorderRadius: 6,
        style: {
          stroke: isSelected ? 'var(--accent-primary)' : strokeColor,
          strokeWidth: isSelected || isRunningEdge ? 2.4 : 1.75,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isSelected ? '#5e6ad2' : markerColor,
          width: 16,
          height: 16,
        },
        data: { source: src, target: tgt, condition: cond },
      };
    });
});

function miniMapNodeColor(node: Node): string {
  const nodeType = (node.data as FlowNodeData | undefined)?.node?.type;
  switch (nodeType) {
    case 'intent':
      return '#a78bfa';
    case 'wiki':
      return '#2dd4bf';
    case 'ocr':
      return '#fbbf24';
    case 'tool':
      return '#60a5fa';
    case 'mcp':
      return '#22d3ee';
    case 'condition':
      return '#fbbf24';
    case 'output':
      return '#34d399';
    default:
      return '#5e6ad2';
  }
}

function handleNodeDragStop(event: NodeDragEvent): void {
  const dragged = event.node;
  if (!dragged?.id || !dragged.position) return;
  emit('node-position-change', {
    nodeId: dragged.id,
    position: {
      x: Math.round(dragged.position.x),
      y: Math.round(dragged.position.y),
    },
  });
}

function isOutputHandle(handleId?: string | null): boolean {
  return handleId === 'out' || handleId === 'true' || handleId === 'false';
}

function handleConnect(conn: Connection): void {
  let source = conn.source;
  let target = conn.target;
  let srcHandle = conn.sourceHandle;
  const tgtHandle = conn.targetHandle;

  if (!source || !target) return;

  // Support intuitive reverse drag (from input port to upstream output port)
  if (srcHandle === 'in' && isOutputHandle(tgtHandle)) {
    [source, target] = [target, source];
    srcHandle = tgtHandle;
  } else if (srcHandle === 'in' && tgtHandle === 'in') {
    return;
  } else if (isOutputHandle(srcHandle) && isOutputHandle(tgtHandle)) {
    return;
  }

  if (source === target) {
    emit('connect-error', t('workflow.canvas.errSelfLoop'));
    return;
  }

  if (wouldCreateCycle(props.definition.nodes, canonicalEdges.value, source, target)) {
    emit('connect-error', t('workflow.canvas.errCycle'));
    return;
  }

  const sourceNode = props.definition.nodes.find((n) => n.id === source);
  let condition: 'true' | 'false' | null = null;
  if (sourceNode?.type === 'condition') {
    condition = srcHandle === 'false' ? 'false' : 'true';
  }

  selectedEdge.value = null;
  emit('connect-edge', { source, target, condition });
}

function handleEdgeClick(event: EdgeMouseEvent): void {
  const data = event.edge.data as EdgeConnectionPayload | undefined;
  if (!data?.source || !data?.target) return;
  selectedEdge.value = {
    source: data.source,
    target: data.target,
    condition: data.condition ?? null,
  };
}

function handleEdgesChange(changes: EdgeChange[]): void {
  for (const change of changes) {
    if (change.type === 'remove') {
      const targetEdge = flowEdges.value.find((e) => e.id === change.id);
      const data = targetEdge?.data as EdgeConnectionPayload | undefined;
      if (data?.source && data?.target) {
        if (
          selectedEdge.value?.source === data.source &&
          selectedEdge.value?.target === data.target
        ) {
          selectedEdge.value = null;
        }
        emit('remove-edge', {
          source: data.source,
          target: data.target,
          condition: data.condition ?? null,
        });
      }
    }
  }
}

function handlePaneClick(): void {
  selectedEdge.value = null;
  emit('pane-click');
}

function handleDeleteSelectedEdge(): void {
  if (!selectedEdge.value) return;
  const toRemove = { ...selectedEdge.value };
  selectedEdge.value = null;
  emit('remove-edge', toRemove);
}

function handleAutoLayout(): void {
  const positions = computeAutoLayout(props.definition.nodes, canonicalEdges.value);
  emit('batch-position-change', positions);
  void nextTick(() => {
    try {
      updateNodeInternals(props.definition.nodes.map((n) => n.id));
      void fitView({ padding: 0.24, duration: 240 });
    } catch {
      // Safe fallback in headless/non-layout environments
    }
  });
}

function handleFitView(): void {
  try {
    void fitView({ padding: 0.24, duration: 200 });
  } catch {
    // Safe fallback in headless/non-layout environments
  }
}

function onPaletteDragStart(event: DragEvent, type: WorkflowNodeType): void {
  if (event.dataTransfer) {
    event.dataTransfer.setData('application/x-agent-hub-node', type);
    event.dataTransfer.setData('text/plain', type);
    event.dataTransfer.effectAllowed = 'copy';
  }
}

function onCanvasDragOver(event: DragEvent): void {
  event.preventDefault();
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = 'copy';
  }
  isDragOver.value = true;
}

function onCanvasDragLeave(): void {
  isDragOver.value = false;
}

function onCanvasDrop(event: DragEvent): void {
  event.preventDefault();
  isDragOver.value = false;
  const rawType = (
    event.dataTransfer?.getData('application/x-agent-hub-node') ||
    event.dataTransfer?.getData('text/plain') ||
    ''
  ).trim() as WorkflowNodeType;
  if (!PALETTE_ITEMS.some((item) => item.type === rawType)) return;

  let position: NodePosition = { x: 160, y: 120 };
  try {
    const projected = screenToFlowCoordinate({
      x: event.clientX,
      y: event.clientY,
    });
    if (Number.isFinite(projected.x) && Number.isFinite(projected.y)) {
      position = {
        x: Math.round(projected.x - 130),
        y: Math.round(projected.y - 44),
      };
    }
  } catch {
    // Fallback coordinate in synthetic test environments
  }
  emit('drop-node', { type: rawType, position });
}

function onPaletteClickAdd(type: WorkflowNodeType): void {
  emit('drop-node', { type });
}
</script>

<template>
  <div
    class="vf-shell"
    :class="{ 'is-drag-over': isDragOver }"
    data-testid="wf-flow-canvas"
    @dragover="onCanvasDragOver"
    @dragleave="onCanvasDragLeave"
    @drop="onCanvasDrop"
  >
    <!-- Minimalist Draggable Node Palette Bar -->
    <div class="vf-palette-bar" data-testid="wf-node-palette">
      <span class="vf-palette-label">{{ t('workflow.canvas.paletteHint') }}</span>
      <div class="vf-palette-items">
        <button
          v-for="item in PALETTE_ITEMS"
          :key="item.type"
          type="button"
          class="vf-palette-chip"
          :class="`type-${item.type}`"
          draggable="true"
          :data-testid="`wf-palette-${item.type}`"
          :title="t('workflow.canvas.dragOrClickHint')"
          @dragstart="onPaletteDragStart($event, item.type)"
          @click="onPaletteClickAdd(item.type)"
        >
          <span class="vf-palette-dot" :class="`type-${item.type}`" />
          <AhIcon :name="item.icon" :size="12" />
          <span>{{ t(item.labelKey) }}</span>
        </button>
      </div>
    </div>

    <!-- Interactive Vue Flow Stage -->
    <div class="vf-stage">
      <VueFlow
        :id="flowId"
        :nodes="flowNodes"
        :edges="flowEdges"
        :fit-view-on-init="true"
        :min-zoom="0.3"
        :max-zoom="1.8"
        :snap-to-grid="true"
        :snap-grid="[16, 16]"
        :connection-mode="ConnectionMode.Loose"
        :connection-radius="34"
        :connect-on-click="true"
        :connection-line-type="ConnectionLineType.Bezier"
        :delete-key-code="['Backspace', 'Delete']"
        :elevate-edges-on-select="true"
        class="vf-vue-flow"
        @node-drag-stop="handleNodeDragStop"
        @connect="handleConnect"
        @edge-click="handleEdgeClick"
        @edges-change="handleEdgesChange"
        @pane-click="handlePaneClick"
      >
        <Background :gap="22" :size="1" pattern-color="var(--border-default)" />

        <template #node-agent="nodeProps">
          <WorkflowFlowNode
            :id="nodeProps.id"
            :data="nodeProps.data"
            @select="emit('select-node', $event)"
            @remove="emit('remove-node', $event)"
          />
        </template>

        <Panel position="top-left" class="vf-top-actions">
          <AhButton
            v-if="selectedEdge"
            size="sm"
            variant="danger"
            data-testid="wf-canvas-delete-edge-btn"
            @click="handleDeleteSelectedEdge"
          >
            <template #icon-left>
              <AhIcon name="trash" :size="12" />
            </template>
            {{ t('workflow.canvas.disconnectEdge') }}
          </AhButton>
          <AhButton
            size="sm"
            variant="secondary"
            data-testid="wf-canvas-autolayout-btn"
            @click="handleAutoLayout"
          >
            <template #icon-left>
              <AhIcon name="workflow" :size="12" />
            </template>
            {{ t('workflow.canvas.autoLayout') }}
          </AhButton>
          <AhButton
            size="sm"
            variant="secondary"
            data-testid="wf-canvas-fitview-btn"
            @click="handleFitView"
          >
            {{ t('workflow.canvas.fitView') }}
          </AhButton>
        </Panel>

        <Panel position="bottom-center" class="vf-bottom-hint">
          <span>{{ t('workflow.canvas.connectHint') }}</span>
        </Panel>

        <Controls position="bottom-left" :show-interactive="true" />
        <MiniMap
          position="bottom-right"
          class="vf-minimap"
          :pannable="true"
          :zoomable="true"
          :node-color="miniMapNodeColor"
        />
      </VueFlow>
    </div>
  </div>
</template>

<style scoped>
.vf-shell {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  flex: 1;
  min-width: 0;
  min-height: 0;
  background-color: var(--bg-canvas);
  overflow: hidden;
  transition: border-color 140ms ease, box-shadow 140ms ease;
}

.vf-shell.is-drag-over {
  border-color: var(--accent-primary);
  box-shadow: var(--focus-ring);
}

.vf-palette-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-bottom: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  flex-wrap: wrap;
}

.vf-palette-label {
  font-size: 11px;
  font-weight: 500;
  color: var(--text-muted);
  white-space: nowrap;
}

.vf-palette-items {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.vf-palette-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 500;
  cursor: grab;
  transition: border-color 120ms ease, background-color 120ms ease, color 120ms ease, transform 120ms ease;
}

.vf-palette-chip:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-hover);
  color: var(--text-primary);
  transform: translateY(-1px);
}

.vf-palette-chip:active {
  cursor: grabbing;
}

.vf-palette-dot {
  width: 6px;
  height: 6px;
  border-radius: 9999px;
  background-color: var(--accent-primary);
  flex-shrink: 0;
}

.vf-palette-dot.type-intent {
  background-color: var(--domain-intent);
}
.vf-palette-dot.type-wiki {
  background-color: var(--domain-wiki);
}
.vf-palette-dot.type-ocr {
  background-color: var(--domain-ocr);
}
.vf-palette-dot.type-tool {
  background-color: var(--domain-tool);
}
.vf-palette-dot.type-mcp {
  background-color: var(--domain-mcp);
}
.vf-palette-dot.type-condition {
  background-color: var(--status-warning);
}
.vf-palette-dot.type-output {
  background-color: var(--status-success);
}

.vf-stage {
  position: relative;
  width: 100%;
  flex: 1;
  min-height: 360px;
  min-width: 0;
  overflow: hidden;
}

.vf-vue-flow {
  width: 100%;
  height: 100%;
  background-color: var(--bg-canvas);
}

.vf-top-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px;
  border-radius: var(--radius-md);
  background-color: color-mix(in srgb, var(--bg-surface) 84%, transparent);
  backdrop-filter: blur(10px);
  border: 1px solid var(--border-subtle);
  flex-wrap: wrap;
}

.vf-bottom-hint {
  pointer-events: none;
  padding: 4px 12px;
  border-radius: var(--radius-pill);
  background-color: color-mix(in srgb, var(--bg-surface) 88%, transparent);
  backdrop-filter: blur(8px);
  border: 1px solid var(--border-subtle);
  color: var(--text-muted);
  font-size: 11px;
}

/* Minimalist Vue Flow Chrome */
.vf-stage :deep(.vue-flow__controls) {
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.vf-stage :deep(.vue-flow__controls-button) {
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  fill: var(--text-secondary);
  width: 26px;
  height: 26px;
}

.vf-stage :deep(.vue-flow__controls-button:hover) {
  background-color: var(--bg-hover);
  color: var(--text-primary);
  fill: var(--text-primary);
}

.vf-stage :deep(.vue-flow__controls-button svg) {
  fill: currentColor;
}

.vf-stage :deep(.vue-flow__minimap) {
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  box-shadow: var(--shadow-sm);
}

.vf-stage :deep(.vue-flow__minimap-mask) {
  fill: var(--bg-canvas);
  fill-opacity: 0.72;
}

.vf-stage :deep(.vue-flow__connection-path) {
  stroke: var(--accent-primary);
  stroke-width: 2;
  stroke-dasharray: 5 4;
}

.vf-stage :deep(.vue-flow__edge-path) {
  transition: stroke 140ms ease, stroke-width 140ms ease;
}

@media (max-width: 768px) {
  .vf-stage {
    min-height: 340px;
  }

  .vf-stage :deep(.vf-minimap),
  .vf-bottom-hint {
    display: none;
  }
}
</style>
