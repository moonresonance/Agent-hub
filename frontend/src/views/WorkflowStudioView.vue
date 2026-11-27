<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { isAbortError } from '@/api/client';
import { mcpApi, sessionsApi, toolsApi, workflowsApi } from '@/api/endpoints';
import type {
  McpServer,
  NativeToolDefinition,
  SessionSummary,
  Workflow,
  WorkflowDefinition,
  WorkflowEdge,
  WorkflowNode,
  WorkflowNodeType,
  WorkflowRunResponse,
  WorkflowStepLog,
} from '@/api/types';
import AhBadge from '@/components/ui/AhBadge.vue';
import AhButton from '@/components/ui/AhButton.vue';
import AhEmptyState from '@/components/ui/AhEmptyState.vue';
import AhIcon from '@/components/ui/AhIcon.vue';
import AhInput from '@/components/ui/AhInput.vue';
import AhJsonViewer from '@/components/ui/AhJsonViewer.vue';
import AhSelect, { type SelectOption } from '@/components/ui/AhSelect.vue';
import AhStatusDot from '@/components/ui/AhStatusDot.vue';
import AhSwitch from '@/components/ui/AhSwitch.vue';
import AhTextarea from '@/components/ui/AhTextarea.vue';
import WorkflowFlowCanvas, {
  type EdgeConnectionPayload,
} from '@/components/workflow/WorkflowFlowCanvas.vue';
import {
  suggestNextNodePosition,
  type NodePosition,
} from '@/components/workflow/layout';
import {
  buildUpstreamVariables,
  getNodeOutputSchema,
  isValidOutputKey,
  resolveNodeOutputKey,
  type UpstreamVariableChip,
} from '@/components/workflow/nodeOutputs';
import { useNotificationStore } from '@/stores/notifications';
import { useSystemStore } from '@/stores/system';
import { t } from '@/i18n';

const notify = useNotificationStore();
const systemStore = useSystemStore();

const VALID_NODE_TYPES: WorkflowNodeType[] = [
  'intent',
  'llm',
  'wiki',
  'ocr',
  'tool',
  'mcp',
  'condition',
  'output',
];

const NODE_TYPE_OPTIONS = computed<SelectOption[]>(() => [
  { value: 'intent', label: t('workflow.addIntent') },
  { value: 'llm', label: t('workflow.addLlm') },
  { value: 'wiki', label: t('workflow.addWiki') },
  { value: 'ocr', label: t('workflow.addOcr') },
  { value: 'tool', label: t('workflow.addTool') },
  { value: 'mcp', label: t('workflow.addMcp') },
  { value: 'condition', label: t('workflow.addCondition') },
  { value: 'output', label: t('workflow.addOutput') },
]);

const workflows = ref<Workflow[]>([]);
const nativeTools = ref<NativeToolDefinition[]>([]);
const mcpServers = ref<McpServer[]>([]);
const sessions = ref<SessionSummary[]>([]);

const loadingList = ref(false);
const saving = ref(false);
const errorBanner = ref<string | null>(null);

const activeWorkflowId = ref<string | null>(null);
const canvasWorkflowSeq = ref(0);
const draftName = ref('');
const draftDescription = ref('');
const draftDefinition = ref<WorkflowDefinition>({ nodes: [], edges: [] });
const selectedNodeId = ref<string | null>(null);
const inspectorOpen = ref(false);
const listSidebarOpen = ref(true);
const runOutputExpanded = ref(true);
const editorMode = ref<'visual' | 'json'>('visual');
const addNodeType = ref<string>('');

const jsonText = ref('');
const jsonParseError = ref<string | null>(null);
const toolArgsText = ref('{}');
const toolArgsError = ref<string | null>(null);
const nodeIdDraft = ref('');
const nodeIdError = ref<string | null>(null);
const outputKeyDraft = ref('');
const outputKeyError = ref<string | null>(null);

let prevJsonEdgesBySource: Record<string, string> = {};
let prevJsonNodeLinksBySource: Record<string, string> = {};
let lastJsonSourceModeByNode: Record<string, JsonEdgeHydrationMode> = {};

const runInputText = ref('');
const runSessionId = ref('');
const activeRun = ref<WorkflowRunResponse | null>(null);
const expandedStepIds = ref<Record<string, boolean>>({});
let runStreamAbort: AbortController | null = null;

function edgeSource(edge: WorkflowEdge): string {
  return edge.source ?? edge.from ?? '';
}

function edgeTarget(edge: WorkflowEdge): string {
  return edge.target ?? edge.to ?? '';
}

function defaultConfigForType(type: WorkflowNodeType): Record<string, unknown> {
  switch (type) {
    case 'intent':
      return { text: '{{input}}' };
    case 'llm':
      return { system_prompt: 'You are a helpful assistant.', prompt: '{{input}}' };
    case 'wiki':
      return { query: '{{input}}', mode: 'hybrid', top_k: 5 };
    case 'ocr':
      return { job_id: '' };
    case 'tool':
      return { tool_name: nativeTools.value[0]?.name ?? 'calculator', arguments: {} };
    case 'mcp':
      return {
        server_id: mcpServers.value[0]?.id ?? 'mcp-demo-stdio',
        tool_name: 'project_status',
        arguments: {},
        auto_connect: true,
        optional: false,
      };
    case 'condition':
      return { contains: '' };
    case 'output':
      return { template: '{{last_output}}' };
  }
}

type JsonEdgeHydrationMode = 'both' | 'edges' | 'nodes';

const EMPTY_NODE_LINKS_SIG = JSON.stringify({
  next: [],
  branches: { true: [], false: [] },
});

function normalizeEdgeSignature(edges: WorkflowEdge[] | undefined): string {
  if (!Array.isArray(edges)) return '[]';
  const list = edges
    .map((e) => ({
      source: edgeSource(e),
      target: edgeTarget(e),
      condition: e.condition ?? null,
    }))
    .sort((a, b) =>
      `${a.source}->${a.target}:${a.condition ?? ''}`.localeCompare(
        `${b.source}->${b.target}:${b.condition ?? ''}`,
      ),
    );
  return JSON.stringify(list);
}

function buildEdgeSignaturesBySource(
  edges: WorkflowEdge[] | undefined,
): Record<string, string> {
  if (!Array.isArray(edges)) return {};
  const grouped: Record<string, WorkflowEdge[]> = {};
  for (const edge of edges) {
    const src = edgeSource(edge);
    if (!grouped[src]) grouped[src] = [];
    grouped[src].push(edge);
  }
  const out: Record<string, string> = {};
  for (const [src, list] of Object.entries(grouped)) {
    out[src] = normalizeEdgeSignature(list);
  }
  return out;
}

function normalizeNodeLinksForNode(n: WorkflowNode): string {
  return JSON.stringify({
    next: Array.isArray(n.next) ? [...n.next] : [],
    branches: {
      true: Array.isArray(n.branches?.true) ? [...n.branches.true] : [],
      false: Array.isArray(n.branches?.false) ? [...n.branches.false] : [],
    },
  });
}

function buildNodeLinkSignaturesBySource(
  nodes: WorkflowNode[] | undefined,
): Record<string, string> {
  if (!Array.isArray(nodes)) return {};
  const out: Record<string, string> = {};
  for (const n of nodes) {
    out[String(n.id)] = normalizeNodeLinksForNode(n);
  }
  return out;
}

function hydrateDefinition(
  raw: WorkflowDefinition | undefined,
  edgeModes: JsonEdgeHydrationMode | Record<string, JsonEdgeHydrationMode> = 'both',
): WorkflowDefinition {
  const rawNodes = Array.isArray(raw?.nodes) ? raw.nodes : [];
  const rawEdges = Array.isArray(raw?.edges) ? raw.edges : [];
  const hasRawEdgesArray = Array.isArray(raw?.edges);

  const resolveNodeMode = (nodeId: string): JsonEdgeHydrationMode => {
    if (typeof edgeModes === 'string') return edgeModes;
    return edgeModes[nodeId] ?? (hasRawEdgesArray ? 'both' : 'nodes');
  };

  const nodes: WorkflowNode[] = rawNodes.map((n) => {
    const id = String(n.id);
    const isCondition = n.type === 'condition';
    const nodeMode = resolveNodeMode(id);
    return {
      id,
      name: n.name || id,
      type: n.type,
      config: n.config && typeof n.config === 'object' ? { ...n.config } : {},
      ...(n.output_key ? { output_key: String(n.output_key).trim() } : {}),
      next:
        nodeMode === 'edges' || isCondition
          ? []
          : Array.isArray(n.next)
            ? [...n.next]
            : [],
      branches: isCondition
        ? nodeMode === 'edges'
          ? { true: [], false: [] }
          : {
              true: Array.isArray(n.branches?.true) ? [...n.branches.true] : [],
              false: Array.isArray(n.branches?.false) ? [...n.branches.false] : [],
            }
        : undefined,
      position: n.position ? { ...n.position } : undefined,
    };
  });

  const byId = new Map(nodes.map((n) => [n.id, n]));

  for (const edge of rawEdges) {
    const src = edgeSource(edge);
    const tgt = edgeTarget(edge);
    const node = byId.get(src);
    if (!node || !tgt) continue;
    if (resolveNodeMode(src) === 'nodes') continue;
    if (node.type === 'condition') {
      if (edge.condition === 'true' || edge.condition === 'false') {
        const branches = node.branches ?? { true: [], false: [] };
        const list = branches[edge.condition] ?? [];
        if (!list.includes(tgt)) {
          branches[edge.condition] = [...list, tgt];
        }
        node.branches = branches;
      }
    } else if (edge.condition !== 'true' && edge.condition !== 'false') {
      const next = node.next ?? [];
      if (!next.includes(tgt)) {
        node.next = [...next, tgt];
      }
    }
  }

  const extraEdges = rawEdges.filter((e) => {
    const src = edgeSource(e);
    if (!byId.has(src)) return true;
    return resolveNodeMode(src) !== 'nodes';
  });

  return {
    entry_node_id: raw?.entry_node_id,
    nodes,
    edges: computeCanonicalEdges(nodes, extraEdges),
  };
}

function computeCanonicalEdges(
  nodes: WorkflowNode[],
  extraEdges: WorkflowEdge[] = [],
): WorkflowEdge[] {
  const seen = new Set<string>();
  const out: WorkflowEdge[] = [];
  const nodeIds = new Set(nodes.map((n) => n.id));

  const pushEdge = (source: string, target: string, condition?: string | null) => {
    if (!source || !target) return;
    const cond = condition ?? null;
    const key = `${source}->${target}:${cond ?? ''}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(cond ? { source, target, condition: cond } : { source, target });
  };

  for (const node of nodes) {
    if (node.type === 'condition') {
      if (node.branches) {
        for (const [branchKey, targets] of Object.entries(node.branches)) {
          for (const tgt of targets ?? []) {
            pushEdge(node.id, tgt, branchKey);
          }
        }
      }
    } else {
      for (const tgt of node.next ?? []) {
        pushEdge(node.id, tgt, null);
      }
    }
  }

  if (extraEdges.length > 0) {
    const hadNodeEdges = out.length > 0;
    for (const edge of extraEdges) {
      const src = edgeSource(edge);
      if (!hadNodeEdges || !nodeIds.has(src)) {
        pushEdge(src, edgeTarget(edge), edge.condition ?? null);
      }
    }
  }

  return out;
}

function canonicalizeDraft(def: WorkflowDefinition): WorkflowDefinition {
  const nodes = def.nodes.map((n) => ({
    id: n.id,
    name: n.name,
    type: n.type,
    config: n.config ?? {},
    ...(n.output_key && n.output_key.trim() ? { output_key: n.output_key.trim() } : {}),
    ...(n.type !== 'condition' && n.next?.length ? { next: [...n.next] } : {}),
    ...(n.type === 'condition' &&
    n.branches &&
    (n.branches.true?.length || n.branches.false?.length)
      ? {
          branches: {
            ...(n.branches.true?.length ? { true: [...n.branches.true] } : {}),
            ...(n.branches.false?.length ? { false: [...n.branches.false] } : {}),
          },
        }
      : {}),
    ...(n.position ? { position: { ...n.position } } : {}),
  }));

  return {
    ...(def.entry_node_id ? { entry_node_id: def.entry_node_id } : {}),
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
}

function syncJsonFromDraft(): void {
  const canonical = canonicalizeDraft(draftDefinition.value);
  jsonText.value = JSON.stringify(canonical, null, 2);
  jsonParseError.value = null;
  prevJsonEdgesBySource = buildEdgeSignaturesBySource(canonical.edges);
  prevJsonNodeLinksBySource = buildNodeLinkSignaturesBySource(canonical.nodes);
  lastJsonSourceModeByNode = {};
}

interface ValidationResult {
  issues: string[];
  nodeIssues: Record<string, string[]>;
}

const validation = computed<ValidationResult>(() => {
  const issues: string[] = [];
  const nodeIssues: Record<string, string[]> = {};

  const addNodeIssue = (nodeId: string, msg: string) => {
    issues.push(msg);
    if (!nodeIssues[nodeId]) nodeIssues[nodeId] = [];
    nodeIssues[nodeId].push(msg);
  };

  if (jsonParseError.value) {
    issues.push(jsonParseError.value);
  }

  const nodes = draftDefinition.value.nodes;
  if (nodes.length === 0) {
    issues.push(t('workflow.err.minNodes'));
    return { issues, nodeIssues };
  }

  const seenIds = new Set<string>();
  for (const node of nodes) {
    if (!node.id.trim()) {
      issues.push(t('workflow.err.emptyNodeId'));
      continue;
    }
    if (seenIds.has(node.id)) {
      addNodeIssue(node.id, t('workflow.err.duplicateNodeId', { id: node.id }));
    }
    seenIds.add(node.id);
    if (!VALID_NODE_TYPES.includes(node.type)) {
      addNodeIssue(
        node.id,
        t('workflow.err.invalidNodeType', { id: node.id, type: String(node.type) }),
      );
    }
  }

  if (
    draftDefinition.value.entry_node_id &&
    !seenIds.has(draftDefinition.value.entry_node_id)
  ) {
    issues.push(
      t('workflow.err.missingEntryNode', { id: draftDefinition.value.entry_node_id }),
    );
  }

  const edges = computeCanonicalEdges(nodes, draftDefinition.value.edges ?? []);
  const adj = new Map<string, string[]>();
  const indegree = new Map<string, number>();
  for (const nid of seenIds) {
    adj.set(nid, []);
    indegree.set(nid, 0);
  }

  for (const edge of edges) {
    const src = edgeSource(edge);
    const tgt = edgeTarget(edge);
    if (!seenIds.has(src)) {
      issues.push(t('workflow.err.unknownEdgeSource', { id: src }));
      continue;
    }
    if (!seenIds.has(tgt)) {
      addNodeIssue(src, t('workflow.err.unknownEdgeTarget', { src, tgt }));
      continue;
    }
    adj.get(src)?.push(tgt);
    indegree.set(tgt, (indegree.get(tgt) ?? 0) + 1);
  }

  // Kahn's cycle check
  const queue: string[] = [];
  for (const [nid, deg] of indegree.entries()) {
    if (deg === 0) queue.push(nid);
  }
  let visited = 0;
  while (queue.length > 0) {
    const cur = queue.shift()!;
    visited += 1;
    for (const nxt of adj.get(cur) ?? []) {
      const nextDeg = (indegree.get(nxt) ?? 1) - 1;
      indegree.set(nxt, nextDeg);
      if (nextDeg === 0) queue.push(nxt);
    }
  }
  if (seenIds.size > 0 && visited < seenIds.size) {
    issues.push(t('workflow.err.cycleDetected'));
  }

  return { issues, nodeIssues };
});

const selectedNode = computed<WorkflowNode | null>(() => {
  if (!selectedNodeId.value) return null;
  return draftDefinition.value.nodes.find((n) => n.id === selectedNodeId.value) ?? null;
});

const otherNodes = computed<WorkflowNode[]>(() => {
  if (!selectedNode.value) return [];
  return draftDefinition.value.nodes.filter((n) => n.id !== selectedNode.value?.id);
});

const upstreamVariables = computed<UpstreamVariableChip[]>(() =>
  buildUpstreamVariables(
    draftDefinition.value.nodes,
    computeCanonicalEdges(draftDefinition.value.nodes, draftDefinition.value.edges ?? []),
    selectedNodeId.value,
  ),
);

const selectedNodeOutputSchema = computed(() =>
  selectedNode.value ? getNodeOutputSchema(selectedNode.value.type) : [],
);

const stepLogByNodeId = computed<Record<string, WorkflowStepLog>>(() => {
  const map: Record<string, WorkflowStepLog> = {};
  for (const step of activeRun.value?.step_logs ?? []) {
    map[step.node_id] = step;
  }
  return map;
});

const displayRunSteps = computed<WorkflowStepLog[]>(() => {
  if (!activeRun.value) return [];
  if (activeRun.value.step_logs.length > 0) {
    return activeRun.value.step_logs;
  }
  return draftDefinition.value.nodes.map((node, idx) => ({
    step_index: idx,
    node_id: node.id,
    node_name: node.name || node.id,
    node_type: node.type,
    status: 'pending',
  }));
});

const isRunning = computed(
  () => activeRun.value?.status === 'pending' || activeRun.value?.status === 'running',
);

const sessionOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('workflow.noSessionEphemeral') },
  ...sessions.value.map((s) => ({
    value: s.id,
    label: s.title || s.id.slice(0, 8),
  })),
]);

const llmProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('workflow.activeDefault') },
  ...(systemStore.providers?.llm_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

const rerankProfileOptions = computed<SelectOption[]>(() => [
  { value: '', label: t('workflow.activeDefault') },
  ...(systemStore.providers?.rerank_profiles ?? []).map((p) => ({
    value: p.id,
    label: p.model ? `${p.name} (${p.model})` : p.name,
  })),
]);

function stringListToCsv(val: unknown): string {
  if (!Array.isArray(val)) return '';
  return val.map((item) => String(item)).filter(Boolean).join(', ');
}

function updateCsvListConfig(key: string, raw: string): void {
  const items = raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  updateSelectedConfig(key, items.length > 0 ? items : undefined);
}

function statusLabel(status?: string | null): string {
  switch (status) {
    case 'pending':
      return t('workflow.status.pending');
    case 'running':
      return t('workflow.status.running');
    case 'completed':
      return t('workflow.status.completed');
    case 'failed':
      return t('workflow.status.failed');
    case 'cancelled':
      return t('workflow.status.cancelled');
    case 'skipped':
      return t('workflow.status.skipped');
    default:
      return t('workflow.status.idle');
  }
}

const nativeToolOptions = computed<SelectOption[]>(() =>
  nativeTools.value.map((t) => ({ value: t.name, label: t.name })),
);

const mcpServerOptions = computed<SelectOption[]>(() =>
  mcpServers.value.map((s) => ({ value: s.id, label: `${s.name} (${s.transport})` })),
);

function syncToolArgsBuffer(): void {
  const node = selectedNode.value;
  if (!node) {
    toolArgsText.value = '{}';
    toolArgsError.value = null;
    return;
  }
  const rawArgs = node.config?.arguments;
  if (rawArgs && typeof rawArgs === 'object') {
    toolArgsText.value = JSON.stringify(rawArgs, null, 2);
  } else {
    toolArgsText.value = '{}';
  }
  toolArgsError.value = null;
}

watch(
  () => selectedNode.value?.id,
  (id) => {
    nodeIdDraft.value = id ?? '';
    nodeIdError.value = null;
    outputKeyDraft.value = selectedNode.value ? resolveNodeOutputKey(selectedNode.value) : '';
    outputKeyError.value = null;
  },
  { immediate: true },
);

watch(
  () => selectedNode.value?.output_key,
  (val) => {
    const normalized = typeof val === 'string' ? val : '';
    if (normalized !== outputKeyDraft.value && !outputKeyError.value) {
      outputKeyDraft.value = normalized;
    }
  },
);

function onOutputKeyInput(raw: string): void {
  outputKeyDraft.value = raw;
  const trimmed = raw.trim();
  if (!isValidOutputKey(trimmed)) {
    outputKeyError.value = t('workflow.err.invalidOutputKey');
    return;
  }
  outputKeyError.value = null;
  updateSelectedNode({ output_key: trimmed || undefined });
}

function selectWorkflow(wf: Workflow): void {
  activeWorkflowId.value = wf.id;
  canvasWorkflowSeq.value += 1;
  draftName.value = wf.name;
  draftDescription.value = wf.description ?? '';
  draftDefinition.value = hydrateDefinition(wf.definition);
  selectedNodeId.value = draftDefinition.value.nodes[0]?.id ?? null;
  inspectorOpen.value = false;
  syncJsonFromDraft();
  syncToolArgsBuffer();
  activeRun.value = null;
}

function startBlankWorkflow(): void {
  activeWorkflowId.value = null;
  canvasWorkflowSeq.value += 1;
  draftName.value = t('workflow.untitledWorkflow');
  draftDescription.value = '';
  const initialNode: WorkflowNode = {
    id: 'n_llm_1',
    name: t('workflow.blankNodeLlmName'),
    type: 'llm',
    config: { system_prompt: 'You are a helpful assistant.', prompt: '{{input}}' },
    next: ['n_output_1'],
    branches: {},
  };
  const outNode: WorkflowNode = {
    id: 'n_output_1',
    name: t('workflow.blankNodeOutputName'),
    type: 'output',
    config: { template: '{{steps.n_llm_1.output}}' },
    next: [],
    branches: {},
  };
  draftDefinition.value = hydrateDefinition({
    entry_node_id: 'n_llm_1',
    nodes: [initialNode, outNode],
    edges: [{ source: 'n_llm_1', target: 'n_output_1' }],
  });
  selectedNodeId.value = 'n_llm_1';
  inspectorOpen.value = true;
  syncJsonFromDraft();
  syncToolArgsBuffer();
  activeRun.value = null;
}

function loadSampleWorkflow(): void {
  activeWorkflowId.value = null;
  canvasWorkflowSeq.value += 1;
  draftName.value = t('workflow.sampleName');
  draftDescription.value = t('workflow.sampleDescription');
  draftDefinition.value = hydrateDefinition({
    entry_node_id: 'n_intent',
    nodes: [
      { id: 'n_intent', name: t('workflow.sampleNodeIntentName'), type: 'intent', config: { text: '{{input}}' } },
      {
        id: 'n_wiki',
        name: t('workflow.sampleNodeWikiName'),
        type: 'wiki',
        config: { query: '{{input}}', mode: 'hybrid', top_k: 4 },
      },
      {
        id: 'n_tool',
        name: t('workflow.sampleNodeToolName'),
        type: 'tool',
        config: { tool_name: 'wiki_search_tool', arguments: { query: '{{input}}' } },
      },
      {
        id: 'n_llm',
        name: t('workflow.sampleNodeLlmName'),
        type: 'llm',
        config: {
          system_prompt: 'Summarize findings clearly.',
          prompt: 'Input: {{input}}\nWiki: {{steps.n_wiki.output}}\nTool: {{steps.n_tool.output}}',
        },
      },
    ],
    edges: [
      { source: 'n_intent', target: 'n_wiki' },
      { source: 'n_wiki', target: 'n_tool' },
      { source: 'n_tool', target: 'n_llm' },
    ],
  });
  selectedNodeId.value = 'n_intent';
  inspectorOpen.value = false;
  syncJsonFromDraft();
  syncToolArgsBuffer();
  activeRun.value = null;
}

async function loadInitial(): Promise<void> {
  loadingList.value = true;
  errorBanner.value = null;
  try {
    const [wfRes, toolsRes, mcpRes, sessRes] = await Promise.allSettled([
      workflowsApi.list(),
      toolsApi.list(),
      mcpApi.listServers(),
      sessionsApi.list(),
      systemStore.providers
        ? Promise.resolve(systemStore.providers)
        : systemStore.fetchProviders().catch(() => null),
    ]);
    if (toolsRes.status === 'fulfilled') nativeTools.value = toolsRes.value;
    if (mcpRes.status === 'fulfilled') mcpServers.value = mcpRes.value;
    if (sessRes.status === 'fulfilled') sessions.value = sessRes.value;

    if (wfRes.status === 'fulfilled') {
      workflows.value = wfRes.value;
      if (wfRes.value.length > 0 && !activeWorkflowId.value) {
        selectWorkflow(wfRes.value[0]);
      }
    } else {
      errorBanner.value = t('workflow.err.loadFailed');
    }
  } finally {
    loadingList.value = false;
  }
}

function handleAddNode(typeStr: string, explicitPosition?: NodePosition): void {
  if (!typeStr) return;
  const type = typeStr as WorkflowNodeType;
  const existing = new Set(draftDefinition.value.nodes.map((n) => n.id));
  let seq = 1;
  while (existing.has(`n_${type}_${seq}`)) {
    seq += 1;
  }
  const newId = `n_${type}_${seq}`;
  const currentEdges = computeCanonicalEdges(draftDefinition.value.nodes);
  const position =
    explicitPosition && Number.isFinite(explicitPosition.x) && Number.isFinite(explicitPosition.y)
      ? { x: Math.round(explicitPosition.x), y: Math.round(explicitPosition.y) }
      : suggestNextNodePosition(draftDefinition.value.nodes, currentEdges, selectedNodeId.value);

  const newNode: WorkflowNode = {
    id: newId,
    name: t('workflow.addedNodeName', { type: type.toUpperCase(), seq }),
    type,
    config: defaultConfigForType(type),
    next: [],
    branches: {},
    position,
  };

  const nodes = [...draftDefinition.value.nodes];
  if (
    !explicitPosition &&
    selectedNode.value &&
    selectedNode.value.type !== 'condition' &&
    (selectedNode.value.next?.length ?? 0) === 0
  ) {
    const selIdx = nodes.findIndex((n) => n.id === selectedNode.value?.id);
    if (selIdx !== -1) {
      nodes[selIdx] = {
        ...nodes[selIdx],
        next: [...(nodes[selIdx].next ?? []), newId],
      };
    }
  }
  nodes.push(newNode);

  draftDefinition.value = {
    ...draftDefinition.value,
    entry_node_id: draftDefinition.value.entry_node_id ?? newId,
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
  selectedNodeId.value = newId;
  inspectorOpen.value = true;
  addNodeType.value = '';
  syncJsonFromDraft();
  syncToolArgsBuffer();
}

function handleNodePositionChange(payload: { nodeId: string; position: NodePosition }): void {
  const nodes = draftDefinition.value.nodes.map((n) =>
    n.id === payload.nodeId
      ? { ...n, position: { x: Math.round(payload.position.x), y: Math.round(payload.position.y) } }
      : n,
  );
  draftDefinition.value = { ...draftDefinition.value, nodes };
  syncJsonFromDraft();
}

function handleBatchPositionChange(positions: Record<string, NodePosition>): void {
  const nodes = draftDefinition.value.nodes.map((n) =>
    positions[n.id]
      ? { ...n, position: { x: Math.round(positions[n.id].x), y: Math.round(positions[n.id].y) } }
      : n,
  );
  draftDefinition.value = { ...draftDefinition.value, nodes };
  syncJsonFromDraft();
}

function handleConnectEdge(payload: EdgeConnectionPayload): void {
  const { source, target, condition } = payload;
  const nodes = draftDefinition.value.nodes.map((n) => {
    if (n.id !== source) return n;
    if (n.type === 'condition') {
      const branchKey = condition === 'false' ? 'false' : 'true';
      const branches = {
        true: [...(n.branches?.true ?? [])],
        false: [...(n.branches?.false ?? [])],
      };
      if (!branches[branchKey].includes(target)) {
        branches[branchKey].push(target);
      }
      return { ...n, branches };
    }
    const next = [...(n.next ?? [])];
    if (!next.includes(target)) {
      next.push(target);
    }
    return { ...n, next };
  });

  draftDefinition.value = {
    ...draftDefinition.value,
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
  syncJsonFromDraft();
}

function handleRemoveEdge(payload: EdgeConnectionPayload): void {
  const { source, target, condition } = payload;
  const nodes = draftDefinition.value.nodes.map((n) => {
    if (n.id !== source) return n;
    if (n.type === 'condition') {
      const branches = {
        true: [...(n.branches?.true ?? [])],
        false: [...(n.branches?.false ?? [])],
      };
      if (condition === 'true' || condition === 'false') {
        branches[condition] = branches[condition].filter((id) => id !== target);
      } else {
        branches.true = branches.true.filter((id) => id !== target);
        branches.false = branches.false.filter((id) => id !== target);
      }
      return { ...n, branches };
    }
    return { ...n, next: (n.next ?? []).filter((id) => id !== target) };
  });

  draftDefinition.value = {
    ...draftDefinition.value,
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
  syncJsonFromDraft();
}

function handleConnectError(message: string): void {
  notify.warning(message);
}

function handleDropNode(payload: { type: WorkflowNodeType; position?: NodePosition }): void {
  handleAddNode(payload.type, payload.position);
}

function handleSelectNode(nodeId: string): void {
  selectedNodeId.value = nodeId;
  inspectorOpen.value = true;
  syncToolArgsBuffer();
}

function handleCloseInspector(): void {
  inspectorOpen.value = false;
}

function handleStudioKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && inspectorOpen.value) {
    inspectorOpen.value = false;
  }
}

function handleRemoveNode(nodeId: string): void {
  const nodes = draftDefinition.value.nodes
    .filter((n) => n.id !== nodeId)
    .map((n) => ({
      ...n,
      next: (n.next ?? []).filter((t) => t !== nodeId),
      branches: n.branches
        ? {
            true: (n.branches.true ?? []).filter((t) => t !== nodeId),
            false: (n.branches.false ?? []).filter((t) => t !== nodeId),
          }
        : {},
    }));

  const nextEntry =
    draftDefinition.value.entry_node_id === nodeId
      ? nodes[0]?.id
      : draftDefinition.value.entry_node_id;

  draftDefinition.value = {
    entry_node_id: nextEntry,
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
  if (selectedNodeId.value === nodeId) {
    selectedNodeId.value = nodes[0]?.id ?? null;
    if (!selectedNodeId.value) {
      inspectorOpen.value = false;
    }
    syncToolArgsBuffer();
  }
  syncJsonFromDraft();
}

function handleRenameSelectedNodeId(nextIdRaw: string): boolean {
  const node = selectedNode.value;
  if (!node) return false;
  const nextId = nextIdRaw.trim();
  const oldId = node.id;
  if (!nextId) {
    nodeIdError.value = t('workflow.err.nodeIdEmpty');
    return false;
  }
  if (nextId === oldId) {
    nodeIdError.value = null;
    return true;
  }
  if (draftDefinition.value.nodes.some((n) => n.id === nextId && n.id !== oldId)) {
    nodeIdError.value = t('workflow.err.nodeIdExists', { id: nextId });
    return false;
  }
  nodeIdError.value = null;

  const nodes = draftDefinition.value.nodes.map((n) => {
    const renamed = n.id === oldId ? nextId : n.id;
    return {
      ...n,
      id: renamed,
      next: (n.next ?? []).map((t) => (t === oldId ? nextId : t)),
      branches: n.branches
        ? {
            true: (n.branches.true ?? []).map((t) => (t === oldId ? nextId : t)),
            false: (n.branches.false ?? []).map((t) => (t === oldId ? nextId : t)),
          }
        : undefined,
    };
  });

  draftDefinition.value = {
    entry_node_id:
      draftDefinition.value.entry_node_id === oldId
        ? nextId
        : draftDefinition.value.entry_node_id,
    nodes,
    edges: computeCanonicalEdges(nodes),
  };
  selectedNodeId.value = nextId;
  nodeIdDraft.value = nextId;
  syncJsonFromDraft();
  return true;
}

function onNodeIdDraftInput(val: string): void {
  nodeIdDraft.value = val;
  handleRenameSelectedNodeId(val);
}

function commitNodeIdDraft(): void {
  handleRenameSelectedNodeId(nodeIdDraft.value);
}

function handleChangeSelectedNodeType(nextType: WorkflowNodeType): void {
  const node = selectedNode.value;
  if (!node || node.type === nextType) return;

  const patch: Partial<WorkflowNode> = { type: nextType };
  if (nextType === 'condition') {
    patch.next = [];
    patch.branches = {
      true: [...(node.branches?.true ?? [])],
      false: [...(node.branches?.false ?? [])],
    };
  } else {
    patch.branches = undefined;
    patch.next = [...(node.next ?? [])];
  }

  updateSelectedNode(patch);
  if (nextType === 'tool' || nextType === 'mcp') {
    syncToolArgsBuffer();
  }
}

function updateSelectedNode(patch: Partial<WorkflowNode>): void {
  const node = selectedNode.value;
  if (!node) return;
  const nodes = draftDefinition.value.nodes.map((n) =>
    n.id === node.id ? { ...n, ...patch } : n,
  );
  draftDefinition.value = { ...draftDefinition.value, nodes };
  syncJsonFromDraft();
}

function updateSelectedConfig(key: string, value: unknown): void {
  const node = selectedNode.value;
  if (!node) return;
  const nextCfg = { ...(node.config ?? {}) };
  if (value === undefined || value === '') {
    delete nextCfg[key];
  } else {
    nextCfg[key] = value;
  }
  updateSelectedNode({ config: nextCfg });
}

function toggleNextTarget(targetId: string): void {
  const node = selectedNode.value;
  if (!node) return;
  const cur = node.next ?? [];
  const next = cur.includes(targetId)
    ? cur.filter((id) => id !== targetId)
    : [...cur, targetId];
  updateSelectedNode({ next });
}

function toggleBranchTarget(branch: 'true' | 'false', targetId: string): void {
  const node = selectedNode.value;
  if (!node) return;
  const branches = {
    true: [...(node.branches?.true ?? [])],
    false: [...(node.branches?.false ?? [])],
  };
  const cur = branches[branch];
  branches[branch] = cur.includes(targetId)
    ? cur.filter((id) => id !== targetId)
    : [...cur, targetId];
  updateSelectedNode({ branches });
}

function insertTemplateChip(fieldKey: string, chip: string): void {
  const node = selectedNode.value;
  if (!node) return;
  const current = String(node.config?.[fieldKey] ?? '');
  const nextVal = current ? `${current} ${chip}` : chip;
  updateSelectedConfig(fieldKey, nextVal);
}

function onToolArgsInput(val: string): void {
  toolArgsText.value = val;
  try {
    const parsed = JSON.parse(val || '{}');
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      toolArgsError.value = t('workflow.err.argsObject');
      return;
    }
    toolArgsError.value = null;
    updateSelectedConfig('arguments', parsed);
  } catch (err) {
    toolArgsError.value = err instanceof Error ? err.message : t('workflow.err.invalidJson');
  }
}

function setConditionMode(mode: string): void {
  const node = selectedNode.value;
  if (!node) return;
  const nextCfg: Record<string, unknown> = {};
  if (node.config?.value !== undefined) nextCfg.value = node.config.value;
  if (mode === 'truthy') {
    nextCfg.truthy = true;
  } else {
    nextCfg[mode] = String(
      node.config?.contains ?? node.config?.equals ?? node.config?.regex ?? '',
    );
  }
  updateSelectedNode({ config: nextCfg });
}

function getConditionMode(node: WorkflowNode): string {
  const cfg = node.config ?? {};
  if ('equals' in cfg) return 'equals';
  if ('regex' in cfg) return 'regex';
  if ('truthy' in cfg) return 'truthy';
  return 'contains';
}

function getConditionPattern(node: WorkflowNode): string {
  const cfg = node.config ?? {};
  const mode = getConditionMode(node);
  if (mode === 'truthy') return '';
  return String(cfg[mode] ?? '');
}

function onJsonEditorInput(val: string): void {
  jsonText.value = val;
  try {
    const parsed = JSON.parse(val) as unknown;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      jsonParseError.value = t('workflow.err.jsonObject');
      return;
    }
    const obj = parsed as Partial<WorkflowDefinition>;
    if (!Array.isArray(obj.nodes)) {
      jsonParseError.value = t('workflow.err.jsonNodesArray');
      return;
    }
    jsonParseError.value = null;

    const hasRawEdgesArray = Array.isArray(obj.edges);
    const incomingEdgesBySource = buildEdgeSignaturesBySource(obj.edges);
    const incomingNodeLinksBySource = buildNodeLinkSignaturesBySource(obj.nodes);

    const nextEdgesBySource: Record<string, string> = {};
    const nextNodeLinksBySource: Record<string, string> = {};
    const nextSourceModeByNode: Record<string, JsonEdgeHydrationMode> = {};

    for (const node of obj.nodes) {
      const src = String(node.id);
      const curEdgesSig = incomingEdgesBySource[src] ?? '[]';
      const prevEdgesSig = prevJsonEdgesBySource[src] ?? '[]';
      const curNodeLinksSig = incomingNodeLinksBySource[src] ?? EMPTY_NODE_LINKS_SIG;
      const prevNodeLinksSig = prevJsonNodeLinksBySource[src] ?? EMPTY_NODE_LINKS_SIG;

      const edgesChangedForSrc = curEdgesSig !== prevEdgesSig;
      const nodesChangedForSrc = curNodeLinksSig !== prevNodeLinksSig;

      let modeForSrc: JsonEdgeHydrationMode;
      if (!hasRawEdgesArray) {
        modeForSrc = 'nodes';
      } else if (edgesChangedForSrc && !nodesChangedForSrc) {
        modeForSrc = 'edges';
      } else if (nodesChangedForSrc && !edgesChangedForSrc) {
        modeForSrc = 'nodes';
      } else if (edgesChangedForSrc && nodesChangedForSrc) {
        modeForSrc = 'both';
      } else {
        modeForSrc = lastJsonSourceModeByNode[src] ?? 'both';
      }

      nextEdgesBySource[src] = curEdgesSig;
      nextNodeLinksBySource[src] = curNodeLinksSig;
      nextSourceModeByNode[src] = modeForSrc;
    }

    prevJsonEdgesBySource = nextEdgesBySource;
    prevJsonNodeLinksBySource = nextNodeLinksBySource;
    lastJsonSourceModeByNode = nextSourceModeByNode;

    draftDefinition.value = hydrateDefinition(
      obj as WorkflowDefinition,
      nextSourceModeByNode,
    );
    if (
      selectedNodeId.value &&
      !draftDefinition.value.nodes.some((n) => n.id === selectedNodeId.value)
    ) {
      selectedNodeId.value = draftDefinition.value.nodes[0]?.id ?? null;
    }
    syncToolArgsBuffer();
  } catch (err) {
    jsonParseError.value = err instanceof Error ? err.message : t('workflow.err.invalidJson');
  }
}

function handleFormatJson(): void {
  try {
    const parsed = JSON.parse(jsonText.value);
    jsonText.value = JSON.stringify(parsed, null, 2);
    jsonParseError.value = null;
  } catch (err) {
    jsonParseError.value =
      err instanceof Error ? err.message : t('workflow.err.formatInvalidJson');
  }
}

async function handleSaveWorkflow(): Promise<Workflow | null> {
  if (!draftName.value.trim()) {
    errorBanner.value = t('workflow.err.nameRequired');
    return null;
  }
  if (validation.value.issues.length > 0) {
    errorBanner.value = validation.value.issues[0];
    return null;
  }
  saving.value = true;
  errorBanner.value = null;
  try {
    const payload = {
      name: draftName.value.trim(),
      description: draftDescription.value,
      definition: canonicalizeDraft(draftDefinition.value),
    };
    const saved = activeWorkflowId.value
      ? await workflowsApi.update(activeWorkflowId.value, payload)
      : await workflowsApi.create(payload);

    const idx = workflows.value.findIndex((w) => w.id === saved.id);
    if (idx === -1) {
      workflows.value = [saved, ...workflows.value];
    } else {
      const updated = [...workflows.value];
      updated[idx] = saved;
      workflows.value = updated;
    }
    activeWorkflowId.value = saved.id;
    draftDefinition.value = hydrateDefinition(saved.definition);
    syncJsonFromDraft();
    notify.success(t('workflow.notify.saved', { name: saved.name }));
    return saved;
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('workflow.err.saveFailed');
    return null;
  } finally {
    saving.value = false;
  }
}

async function handleDeleteWorkflow(id: string): Promise<void> {
  errorBanner.value = null;
  try {
    await workflowsApi.remove(id);
    workflows.value = workflows.value.filter((w) => w.id !== id);
    if (activeWorkflowId.value === id) {
      if (workflows.value[0]) {
        selectWorkflow(workflows.value[0]);
      } else {
        activeWorkflowId.value = null;
        draftName.value = '';
        draftDefinition.value = { nodes: [], edges: [] };
        selectedNodeId.value = null;
        syncJsonFromDraft();
      }
    }
    notify.info(t('workflow.notify.deleted'));
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('workflow.err.deleteFailed');
  }
}

function upsertStepLog(log: WorkflowStepLog): void {
  if (!activeRun.value) return;
  const logs = [...activeRun.value.step_logs];
  const idx = logs.findIndex((s) => s.node_id === log.node_id);
  if (idx === -1) {
    logs.push(log);
  } else {
    logs[idx] = { ...logs[idx], ...log };
  }
  logs.sort((a, b) => a.step_index - b.step_index);
  activeRun.value = {
    ...activeRun.value,
    step_logs: logs,
  };
}

function parseRunInput(raw: string): unknown {
  const trimmed = raw.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      return JSON.parse(trimmed);
    } catch {
      return raw;
    }
  }
  return raw;
}

async function handleRunWorkflow(): Promise<void> {
  errorBanner.value = null;
  let wfId = activeWorkflowId.value;
  if (!wfId) {
    const saved = await handleSaveWorkflow();
    if (!saved) return;
    wfId = saved.id;
  }

  runStreamAbort?.abort();
  const controller = new AbortController();
  runStreamAbort = controller;

  try {
    const run = await workflowsApi.run(wfId, {
      input: parseRunInput(runInputText.value),
      session_id: runSessionId.value || undefined,
      async_run: true,
    });
    activeRun.value = run;
    runOutputExpanded.value = true;

    if (run.status === 'pending' || run.status === 'running') {
      try {
        await workflowsApi.streamRun(run.run_id, {
          signal: controller.signal,
          handlers: {
            status: (payload) => {
              if (!activeRun.value) return;
              activeRun.value = {
                ...activeRun.value,
                status: payload.status,
                trace_id: payload.trace_id ?? activeRun.value.trace_id,
              };
            },
            step_start: (payload) => {
              upsertStepLog({
                step_index: payload.step_index ?? 0,
                node_id: payload.node_id,
                node_name: payload.node_name ?? payload.node_id,
                node_type: payload.node_type ?? 'llm',
                status: 'running',
                input: payload.input,
              });
            },
            step_end: (payload) => {
              upsertStepLog(payload);
            },
            step_update: (payload) => {
              upsertStepLog(payload);
            },
            done: (payload) => {
              activeRun.value = payload;
            },
            error: (payload) => {
              if (activeRun.value) {
                activeRun.value = {
                  ...activeRun.value,
                  status: 'failed',
                  error_message: payload.message,
                };
              }
            },
          },
        });
      } catch (streamErr) {
        if (!isAbortError(streamErr, controller.signal)) {
          try {
            activeRun.value = await workflowsApi.getRun(run.run_id);
          } catch (fallbackErr) {
            const errMsg =
              fallbackErr instanceof Error
                ? fallbackErr.message
                : streamErr instanceof Error
                  ? streamErr.message
                  : t('workflow.err.streamFailed');
            errorBanner.value = errMsg;
            if (activeRun.value) {
              activeRun.value = {
                ...activeRun.value,
                status: 'failed',
                error_message: errMsg,
              };
            }
          }
        }
      }
    }
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('workflow.err.runFailed');
  } finally {
    if (runStreamAbort === controller) {
      runStreamAbort = null;
    }
  }
}

async function handleCancelRun(): Promise<void> {
  if (!activeRun.value) return;
  try {
    const updated = await workflowsApi.cancelRun(activeRun.value.run_id);
    activeRun.value = updated;
    runStreamAbort?.abort();
  } catch (err) {
    errorBanner.value = err instanceof Error ? err.message : t('workflow.err.cancelFailed');
  }
}

function toggleStepExpand(nodeId: string): void {
  expandedStepIds.value = {
    ...expandedStepIds.value,
    [nodeId]: !expandedStepIds.value[nodeId],
  };
}

function badgeVariantForStatus(status?: string | null): 'neutral' | 'info' | 'success' | 'error' | 'warning' {
  switch (status) {
    case 'completed':
      return 'success';
    case 'running':
      return 'info';
    case 'failed':
      return 'error';
    case 'cancelled':
    case 'skipped':
      return 'warning';
    default:
      return 'neutral';
  }
}

function dotForStatus(status?: string | null) {
  switch (status) {
    case 'completed':
      return 'success';
    case 'running':
      return 'running';
    case 'failed':
      return 'error';
    case 'cancelled':
      return 'warning';
    default:
      return 'idle';
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleStudioKeydown);
  }
  void loadInitial();
});

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleStudioKeydown);
  }
  runStreamAbort?.abort();
});
</script>

<template>
  <div class="workflow-studio">
    <div v-if="errorBanner" class="wf-error-banner" role="alert">
      <span>{{ errorBanner }}</span>
      <AhButton size="sm" variant="ghost" @click="errorBanner = null">{{ t('common.dismiss') }}</AhButton>
    </div>

    <div class="wf-studio-shell">
      <!-- Collapsible Left Workflow Rail -->
      <aside v-if="listSidebarOpen" class="wf-sidebar">
        <div class="wf-sidebar-head">
          <span class="wf-sidebar-title">{{ t('workflow.title') }}</span>
          <AhButton
            size="sm"
            variant="primary"
            data-testid="wf-new-btn"
            @click="startBlankWorkflow"
          >
            <template #icon-left>
              <AhIcon name="plus" :size="13" />
            </template>
            {{ t('workflow.newWorkflow') }}
          </AhButton>
        </div>

        <div class="wf-list" data-testid="wf-list">
          <div v-if="loadingList" class="wf-skeleton-stack">
            <div v-for="n in 3" :key="n" class="wf-skeleton-row" />
          </div>

          <AhEmptyState
            v-else-if="workflows.length === 0"
            icon="workflow"
            :title="t('workflow.noWorkflows')"
            :description="t('workflow.noWorkflowsDesc')"
            compact
          >
            <template #actions>
              <div class="wf-empty-actions">
                <AhButton size="sm" variant="primary" @click="startBlankWorkflow">
                  {{ t('common.create') }}
                </AhButton>
                <AhButton size="sm" variant="secondary" @click="loadSampleWorkflow">
                  {{ t('workflow.loadSample') }}
                </AhButton>
              </div>
            </template>
          </AhEmptyState>

          <div
            v-for="wf in workflows"
            v-else
            :key="wf.id"
            class="wf-item"
            :class="{ 'is-active': wf.id === activeWorkflowId }"
            :data-testid="`wf-item-${wf.id}`"
            role="button"
            tabindex="0"
            @click="selectWorkflow(wf)"
            @keydown.enter="selectWorkflow(wf)"
          >
            <div class="wf-item-main">
              <div class="wf-item-title">{{ wf.name }}</div>
              <div class="wf-item-meta font-mono tabular-nums">
                <span>{{ t('workflow.nodesCount', { count: wf.definition?.nodes?.length ?? 0 }) }}</span>
                <AhBadge
                  v-if="wf.last_run_status"
                  :variant="badgeVariantForStatus(wf.last_run_status)"
                  size="sm"
                >
                  {{ statusLabel(wf.last_run_status) }}
                </AhBadge>
              </div>
            </div>

            <button
              type="button"
              class="wf-delete-btn"
              :data-testid="`wf-delete-${wf.id}`"
              :aria-label="t('workflow.deleteWorkflowAria')"
              @click.stop="handleDeleteWorkflow(wf.id)"
            >
              <AhIcon name="trash" :size="13" />
            </button>
          </div>
        </div>
      </aside>

      <!-- Main Full-Bleed Canvas Workspace -->
      <div class="wf-workspace">
        <!-- Sleek Studio Top Toolbar -->
        <header class="wf-studio-bar">
          <div class="wf-toolbar-left">
            <button
              type="button"
              class="wf-sidebar-toggle"
              data-testid="wf-sidebar-toggle-btn"
              :title="t('workflow.toggleList')"
              :aria-label="t('workflow.toggleList')"
              @click="listSidebarOpen = !listSidebarOpen"
            >
              <AhIcon :name="listSidebarOpen ? 'chevron-left' : 'chevron-right'" :size="14" />
            </button>

            <div class="wf-toolbar-name">
              <AhInput
                v-model="draftName"
                :placeholder="t('workflow.namePlaceholder')"
                data-testid="wf-name-input"
              />
            </div>

            <AhBadge
              :variant="validation.issues.length === 0 ? 'success' : 'error'"
              size="sm"
            >
              {{
                validation.issues.length === 0
                  ? t('workflow.validDag')
                  : t('workflow.issuesCount', { count: validation.issues.length })
              }}
            </AhBadge>
          </div>

          <div class="wf-toolbar-actions">
            <div class="wf-mode-toggle">
              <AhButton
                size="sm"
                :variant="editorMode === 'visual' ? 'primary' : 'secondary'"
                data-testid="wf-mode-visual-btn"
                @click="editorMode = 'visual'"
              >
                {{ t('workflow.visualPipeline') }}
              </AhButton>
              <AhButton
                size="sm"
                :variant="editorMode === 'json' ? 'primary' : 'secondary'"
                data-testid="wf-mode-json-btn"
                @click="editorMode = 'json'"
              >
                {{ t('workflow.jsonEditor') }}
              </AhButton>
            </div>

            <div class="wf-add-node-wrap">
              <AhSelect
                :model-value="addNodeType"
                :options="NODE_TYPE_OPTIONS"
                :placeholder="t('workflow.addNodePlaceholder')"
                data-testid="wf-add-node-select"
                :aria-label="t('workflow.addNodeAria')"
                @update:model-value="handleAddNode"
              />
            </div>

            <AhButton
              size="sm"
              variant="primary"
              data-testid="wf-save-btn"
              :loading="saving"
              @click="handleSaveWorkflow"
            >
              {{ t('common.save') }}
            </AhButton>
          </div>
        </header>

        <div v-if="validation.issues.length > 0" class="wf-validation-alert" role="alert">
          {{ validation.issues[0] }}
        </div>

        <!-- Expansive Stage + Floating Slide-Over Node Inspector Drawer -->
        <div class="wf-stage-shell">
          <!-- Visual Pipeline Mode (Full-Bleed Dify / Coze Draggable Vue Flow Canvas) -->
          <div v-if="editorMode === 'visual'" class="wf-canvas" data-testid="wf-canvas">
            <AhEmptyState
              v-if="draftDefinition.nodes.length === 0"
              icon="workflow"
              :title="t('workflow.pipelineEmpty')"
              :description="t('workflow.pipelineEmptyDesc')"
              compact
            >
              <template #actions>
                <AhButton size="sm" variant="secondary" @click="loadSampleWorkflow">
                  {{ t('workflow.loadSample') }}
                </AhButton>
              </template>
            </AhEmptyState>

            <WorkflowFlowCanvas
              v-else
              :workflow-key="`${activeWorkflowId ?? 'draft'}-${canvasWorkflowSeq}`"
              :definition="draftDefinition"
              :selected-node-id="inspectorOpen ? selectedNodeId : null"
              :node-issues="validation.nodeIssues"
              :step-log-by-node-id="stepLogByNodeId"
              :status-label-fn="statusLabel"
              @select-node="handleSelectNode"
              @remove-node="handleRemoveNode"
              @pane-click="handleCloseInspector"
              @node-position-change="handleNodePositionChange"
              @batch-position-change="handleBatchPositionChange"
              @connect-edge="handleConnectEdge"
              @remove-edge="handleRemoveEdge"
              @connect-error="handleConnectError"
              @drop-node="handleDropNode"
            />
          </div>

          <!-- JSON Editor Mode -->
          <div v-else class="wf-json-pane">
            <div class="wf-json-toolbar">
              <span class="wf-json-hint">{{ t('workflow.bidirectionalHint') }}</span>
              <AhButton size="sm" variant="secondary" @click="handleFormatJson">
                {{ t('workflow.formatJson') }}
              </AhButton>
            </div>
            <AhTextarea
              :model-value="jsonText"
              data-testid="wf-json-editor"
              mono
              :rows="20"
              :error="jsonParseError ?? undefined"
              @update:model-value="onJsonEditorInput"
            />
          </div>

          <!-- Floating Right Node Inspector Drawer (Opens on Node Click / Add) -->
          <Transition name="wf-drawer-slide">
            <aside
              v-if="inspectorOpen && selectedNode"
              class="wf-inspector-drawer"
              data-testid="wf-inspector-panel"
            >
              <div class="wf-drawer-header">
                <div class="wf-drawer-title-group">
                  <span class="wf-drawer-title">{{ t('workflow.inspectorTitle') }}</span>
                  <AhBadge size="sm" mono>{{ selectedNode.type }}</AhBadge>
                </div>
                <button
                  type="button"
                  class="wf-drawer-close"
                  data-testid="wf-inspector-close-btn"
                  :title="t('workflow.closeInspector')"
                  :aria-label="t('workflow.closeInspector')"
                  @click="handleCloseInspector"
                >
                  <AhIcon name="close" :size="15" />
                </button>
              </div>

              <div class="wf-drawer-body">
                <div class="wf-inspector-form">
          <AhInput
            :model-value="nodeIdDraft"
            :label="t('workflow.nodeId')"
            mono
            :error="nodeIdError ?? undefined"
            data-testid="wf-inspector-node-id"
            @update:model-value="onNodeIdDraftInput"
            @blur="commitNodeIdDraft"
            @keydown.enter="commitNodeIdDraft"
          />

          <AhInput
            :model-value="selectedNode.name"
            :label="t('workflow.nodeName')"
            @update:model-value="updateSelectedNode({ name: $event })"
          />

          <AhSelect
            :model-value="selectedNode.type"
            :label="t('workflow.nodeType')"
            :options="
              VALID_NODE_TYPES.map((t) => ({
                value: t,
                label: t.toUpperCase(),
              }))
            "
            @update:model-value="handleChangeSelectedNodeType($event as WorkflowNodeType)"
          />

          <AhSwitch
            :model-value="draftDefinition.entry_node_id === selectedNode.id"
            :label="t('workflow.entryNode')"
            :description="t('workflow.entryNodeDesc')"
            @update:model-value="
              draftDefinition = {
                ...draftDefinition,
                entry_node_id: $event ? selectedNode.id : undefined,
              };
              syncJsonFromDraft();
            "
          />

          <!-- Type-Specific Fields -->
          <template v-if="selectedNode.type === 'intent'">
            <AhTextarea
              :model-value="String(selectedNode.config?.text ?? '{{input}}')"
              :label="t('workflow.inputTextTemplate')"
              :rows="3"
              @update:model-value="updateSelectedConfig('text', $event)"
            />
            <div class="wf-chip-bar">
              <button
                v-for="chip in upstreamVariables"
                :key="chip.token"
                type="button"
                class="wf-tpl-chip font-mono"
                :class="{ 'is-var': chip.kind === 'var' }"
                :title="chip.token"
                @click="insertTemplateChip('text', chip.token)"
              >
                {{ chip.label }}
              </button>
            </div>
            <AhSelect
              :model-value="String(selectedNode.config?.llm_profile_id ?? '')"
              :label="t('workflow.llmProfile')"
              :options="llmProfileOptions"
              data-testid="wf-node-intent-llm-profile-select"
              @update:model-value="updateSelectedConfig('llm_profile_id', $event || undefined)"
            />
          </template>

          <template v-else-if="selectedNode.type === 'llm'">
            <AhSelect
              :model-value="String(selectedNode.config?.llm_profile_id ?? '')"
              :label="t('workflow.llmProfile')"
              :options="llmProfileOptions"
              data-testid="wf-node-llm-profile-select"
              @update:model-value="updateSelectedConfig('llm_profile_id', $event || undefined)"
            />
            <AhTextarea
              :model-value="String(selectedNode.config?.system_prompt ?? '')"
              :label="t('workflow.systemPrompt')"
              :rows="2"
              @update:model-value="updateSelectedConfig('system_prompt', $event)"
            />
            <AhTextarea
              :model-value="String(selectedNode.config?.prompt ?? '')"
              :label="t('workflow.promptTemplate')"
              :rows="4"
              @update:model-value="updateSelectedConfig('prompt', $event)"
            />
            <div class="wf-chip-bar">
              <button
                v-for="chip in upstreamVariables"
                :key="chip.token"
                type="button"
                class="wf-tpl-chip font-mono"
                :class="{ 'is-var': chip.kind === 'var' }"
                :title="chip.token"
                @click="insertTemplateChip('prompt', chip.token)"
              >
                {{ chip.label }}
              </button>
            </div>
            <div class="wf-two-col">
              <AhInput
                :model-value="
                  selectedNode.config?.temperature !== undefined
                    ? String(selectedNode.config.temperature)
                    : ''
                "
                :label="t('workflow.temperature')"
                type="number"
                mono
                placeholder="0.2"
                @update:model-value="
                  updateSelectedConfig('temperature', $event === '' ? undefined : Number($event))
                "
              />
              <AhInput
                :model-value="
                  selectedNode.config?.max_tokens !== undefined
                    ? String(selectedNode.config.max_tokens)
                    : ''
                "
                :label="t('workflow.maxTokens')"
                type="number"
                mono
                placeholder="2048"
                @update:model-value="
                  updateSelectedConfig('max_tokens', $event === '' ? undefined : Number($event))
                "
              />
            </div>
          </template>

          <template v-else-if="selectedNode.type === 'wiki'">
            <AhInput
              :model-value="String(selectedNode.config?.query ?? '{{input}}')"
              :label="t('workflow.searchQuery')"
              @update:model-value="updateSelectedConfig('query', $event)"
            />
            <div class="wf-chip-bar">
              <button
                v-for="chip in upstreamVariables"
                :key="chip.token"
                type="button"
                class="wf-tpl-chip font-mono"
                :class="{ 'is-var': chip.kind === 'var' }"
                :title="chip.token"
                @click="insertTemplateChip('query', chip.token)"
              >
                {{ chip.label }}
              </button>
            </div>
            <div class="wf-two-col">
              <AhSelect
                :model-value="String(selectedNode.config?.mode ?? 'hybrid')"
                :label="t('workflow.mode')"
                :options="[
                  { value: 'hybrid', label: t('workflow.modeHybrid') },
                  { value: 'fts', label: t('workflow.modeFts') },
                  { value: 'vector', label: t('workflow.modeVector') },
                ]"
                @update:model-value="updateSelectedConfig('mode', $event)"
              />
              <AhInput
                :model-value="String(selectedNode.config?.top_k ?? 5)"
                :label="t('workflow.topK')"
                type="number"
                mono
                @update:model-value="updateSelectedConfig('top_k', Number($event) || 5)"
              />
            </div>

            <AhInput
              :model-value="stringListToCsv(selectedNode.config?.tags)"
              :label="t('workflow.wikiFilterTags')"
              placeholder="rag, architecture"
              data-testid="wf-node-wiki-tags-input"
              @update:model-value="updateCsvListConfig('tags', $event)"
            />
            <AhInput
              :model-value="stringListToCsv(selectedNode.config?.source_types)"
              :label="t('workflow.wikiSourceTypes')"
              placeholder="markdown, ocr"
              data-testid="wf-node-wiki-source-types-input"
              @update:model-value="updateCsvListConfig('source_types', $event)"
            />
            <div class="wf-two-col">
              <AhInput
                :model-value="
                  selectedNode.config?.fts_weight !== undefined
                    ? String(selectedNode.config.fts_weight)
                    : ''
                "
                :label="t('workflow.wikiFtsWeight')"
                type="number"
                step="0.05"
                min="0"
                mono
                placeholder="0.5"
                data-testid="wf-node-wiki-fts-weight-input"
                @update:model-value="
                  updateSelectedConfig('fts_weight', $event === '' ? undefined : Number($event))
                "
              />
              <AhInput
                :model-value="
                  selectedNode.config?.vector_weight !== undefined
                    ? String(selectedNode.config.vector_weight)
                    : ''
                "
                :label="t('workflow.wikiVectorWeight')"
                type="number"
                step="0.05"
                min="0"
                mono
                placeholder="0.5"
                data-testid="wf-node-wiki-vector-weight-input"
                @update:model-value="
                  updateSelectedConfig('vector_weight', $event === '' ? undefined : Number($event))
                "
              />
            </div>

            <AhSwitch
              :model-value="Boolean(selectedNode.config?.use_query_rewrite)"
              :label="t('workflow.wikiRewriteToggle')"
              data-testid="wf-node-wiki-rewrite-toggle"
              @update:model-value="
                updateSelectedConfig('use_query_rewrite', $event ? true : undefined)
              "
            />
            <AhSelect
              :model-value="String(selectedNode.config?.rewrite_profile_id ?? '')"
              :label="t('workflow.wikiRewriteProfile')"
              :options="llmProfileOptions"
              data-testid="wf-node-wiki-rewrite-profile-select"
              @update:model-value="updateSelectedConfig('rewrite_profile_id', $event || undefined)"
            />

            <AhSwitch
              :model-value="Boolean(selectedNode.config?.use_rerank)"
              :label="t('workflow.wikiRerankToggle')"
              data-testid="wf-node-wiki-rerank-toggle"
              @update:model-value="updateSelectedConfig('use_rerank', $event ? true : undefined)"
            />
            <AhSelect
              :model-value="String(selectedNode.config?.rerank_profile_id ?? '')"
              :label="t('workflow.wikiRerankProfile')"
              :options="rerankProfileOptions"
              data-testid="wf-node-wiki-rerank-profile-select"
              @update:model-value="updateSelectedConfig('rerank_profile_id', $event || undefined)"
            />
            <AhInput
              :model-value="
                selectedNode.config?.rerank_top_n !== undefined
                  ? String(selectedNode.config.rerank_top_n)
                  : ''
              "
              :label="t('workflow.wikiRerankTopN')"
              type="number"
              min="1"
              mono
              placeholder="5"
              data-testid="wf-node-wiki-rerank-topn-input"
              @update:model-value="
                updateSelectedConfig('rerank_top_n', $event === '' ? undefined : Number($event))
              "
            />
          </template>

          <template v-else-if="selectedNode.type === 'ocr'">
            <AhInput
              :model-value="String(selectedNode.config?.job_id ?? '')"
              :label="t('workflow.ocrJobId')"
              mono
              placeholder="ocr-job-id or {{input.ocr_job_id}}"
              @update:model-value="updateSelectedConfig('job_id', $event)"
            />
          </template>

          <template v-else-if="selectedNode.type === 'tool'">
            <AhSelect
              v-if="nativeToolOptions.length > 0"
              :model-value="String(selectedNode.config?.tool_name ?? '')"
              :label="t('workflow.nativeTool')"
              :options="nativeToolOptions"
              :placeholder="t('workflow.selectTool')"
              @update:model-value="updateSelectedConfig('tool_name', $event)"
            />
            <AhInput
              v-else
              :model-value="String(selectedNode.config?.tool_name ?? '')"
              :label="t('workflow.toolName')"
              mono
              @update:model-value="updateSelectedConfig('tool_name', $event)"
            />
            <AhTextarea
              :model-value="toolArgsText"
              :label="t('workflow.argumentsJson')"
              mono
              :rows="4"
              :error="toolArgsError ?? undefined"
              @update:model-value="onToolArgsInput"
            />
          </template>

          <template v-else-if="selectedNode.type === 'mcp'">
            <AhSelect
              v-if="mcpServerOptions.length > 0"
              :model-value="String(selectedNode.config?.server_id ?? '')"
              :label="t('workflow.mcpServer')"
              :options="mcpServerOptions"
              :placeholder="t('workflow.selectMcpServer')"
              @update:model-value="updateSelectedConfig('server_id', $event)"
            />
            <AhInput
              v-else
              :model-value="String(selectedNode.config?.server_id ?? '')"
              :label="t('workflow.mcpServerId')"
              mono
              @update:model-value="updateSelectedConfig('server_id', $event)"
            />
            <AhInput
              :model-value="String(selectedNode.config?.tool_name ?? '')"
              :label="t('workflow.mcpToolName')"
              mono
              @update:model-value="updateSelectedConfig('tool_name', $event)"
            />
            <AhTextarea
              :model-value="toolArgsText"
              :label="t('workflow.argumentsJson')"
              mono
              :rows="4"
              :error="toolArgsError ?? undefined"
              @update:model-value="onToolArgsInput"
            />
            <AhSwitch
              :model-value="Boolean(selectedNode.config?.auto_connect)"
              :label="t('workflow.autoConnectServer')"
              @update:model-value="updateSelectedConfig('auto_connect', $event)"
            />
            <AhSwitch
              :model-value="Boolean(selectedNode.config?.optional)"
              :label="t('workflow.optionalSkip')"
              @update:model-value="updateSelectedConfig('optional', $event)"
            />
          </template>

          <template v-else-if="selectedNode.type === 'condition'">
            <AhInput
              :model-value="String(selectedNode.config?.value ?? '')"
              :label="t('workflow.conditionValueLabel')"
              mono
              :placeholder="t('workflow.conditionValuePlaceholder')"
              data-testid="wf-node-condition-value-input"
              @update:model-value="updateSelectedConfig('value', $event || undefined)"
            />
            <div class="wf-chip-bar">
              <button
                v-for="chip in upstreamVariables"
                :key="chip.token"
                type="button"
                class="wf-tpl-chip font-mono"
                :class="{ 'is-var': chip.kind === 'var' }"
                :title="chip.token"
                @click="insertTemplateChip('value', chip.token)"
              >
                {{ chip.label }}
              </button>
            </div>
            <AhSelect
              :model-value="getConditionMode(selectedNode)"
              :label="t('workflow.conditionOperator')"
              :options="[
                { value: 'contains', label: 'contains' },
                { value: 'equals', label: 'equals' },
                { value: 'regex', label: 'regex' },
                { value: 'truthy', label: 'truthy' },
              ]"
              @update:model-value="setConditionMode"
            />
            <AhInput
              v-if="getConditionMode(selectedNode) !== 'truthy'"
              :model-value="getConditionPattern(selectedNode)"
              :label="t('workflow.matchPattern')"
              mono
              @update:model-value="
                updateSelectedConfig(getConditionMode(selectedNode), $event)
              "
            />

            <div class="wf-edge-picker">
              <div class="wf-edge-picker-title">{{ t('workflow.trueBranchTargets') }}</div>
              <label v-for="other in otherNodes" :key="`t-${other.id}`" class="wf-edge-check">
                <input
                  type="checkbox"
                  :checked="(selectedNode.branches?.true ?? []).includes(other.id)"
                  @change="toggleBranchTarget('true', other.id)"
                />
                <span>{{ other.name }} ({{ other.id }})</span>
              </label>
            </div>

            <div class="wf-edge-picker">
              <div class="wf-edge-picker-title">{{ t('workflow.falseBranchTargets') }}</div>
              <label v-for="other in otherNodes" :key="`f-${other.id}`" class="wf-edge-check">
                <input
                  type="checkbox"
                  :checked="(selectedNode.branches?.false ?? []).includes(other.id)"
                  @change="toggleBranchTarget('false', other.id)"
                />
                <span>{{ other.name }} ({{ other.id }})</span>
              </label>
            </div>
          </template>

          <template v-else-if="selectedNode.type === 'output'">
            <AhTextarea
              :model-value="String(selectedNode.config?.template ?? '')"
              :label="t('workflow.outputTemplate')"
              :rows="3"
              @update:model-value="updateSelectedConfig('template', $event)"
            />
            <div class="wf-chip-bar">
              <button
                v-for="chip in upstreamVariables"
                :key="chip.token"
                type="button"
                class="wf-tpl-chip font-mono"
                :class="{ 'is-var': chip.kind === 'var' }"
                :title="chip.token"
                @click="insertTemplateChip('template', chip.token)"
              >
                {{ chip.label }}
              </button>
            </div>
          </template>

          <!-- Output Variable Binding & Schema (Dify / Coze style) -->
          <div class="wf-output-section" data-testid="wf-inspector-output-section">
            <div class="wf-output-section-head">
              <span class="wf-edge-picker-title">{{ t('workflow.outputSectionTitle') }}</span>
              <span
                v-if="outputKeyDraft.trim() && !outputKeyError"
                class="wf-output-ref-pill font-mono"
              >
                &#123;&#123;vars.{{ outputKeyDraft.trim() }}&#125;&#125;
              </span>
            </div>
            <AhInput
              :model-value="outputKeyDraft"
              :label="t('workflow.outputKeyLabel')"
              :placeholder="t('workflow.outputKeyPlaceholder')"
              :hint="
                outputKeyDraft.trim() && !outputKeyError
                  ? t('workflow.outputKeyHint', { ref: `{{vars.${outputKeyDraft.trim()}}}` })
                  : undefined
              "
              :error="outputKeyError ?? undefined"
              mono
              data-testid="wf-inspector-output-key"
              @update:model-value="onOutputKeyInput"
            />
            <div v-if="selectedNodeOutputSchema.length > 0" class="wf-output-fields">
              <span class="wf-output-fields-label">{{ t('workflow.outputFieldsLabel') }}</span>
              <div class="wf-output-schema-list font-mono">
                <span
                  v-for="field in selectedNodeOutputSchema"
                  :key="field.key"
                  class="wf-output-schema-chip"
                >
                  <span class="wf-schema-key">{{ field.key }}</span>
                  <span class="wf-schema-type">{{ field.valueType }}</span>
                </span>
              </div>
            </div>
          </div>

          <!-- Next Targets for Non-Condition Nodes -->
          <div v-if="selectedNode.type !== 'condition' && otherNodes.length > 0" class="wf-edge-picker">
            <div class="wf-edge-picker-title">{{ t('workflow.nextNodes') }}</div>
            <label v-for="other in otherNodes" :key="other.id" class="wf-edge-check">
              <input
                type="checkbox"
                :checked="(selectedNode.next ?? []).includes(other.id)"
                @change="toggleNextTarget(other.id)"
              />
              <span>{{ other.name }} ({{ other.id }})</span>
            </label>
          </div>
                </div>
              </div>
            </aside>
          </Transition>
        </div>

        <!-- Docked Compact Test Run Bar -->
        <footer class="wf-run-dock">
          <div class="wf-run-bar">
            <div class="wf-run-input-inline">
              <AhTextarea
                v-model="runInputText"
                :rows="1"
                resize="none"
                :aria-label="t('workflow.runInputLabel')"
                :placeholder="t('workflow.runInputPlaceholder')"
                data-testid="wf-run-input"
              />
            </div>

            <div class="wf-run-bar-controls">
              <div class="wf-run-session-inline">
                <AhSelect
                  v-model="runSessionId"
                  :aria-label="t('workflow.sessionContextOptional')"
                  :options="sessionOptions"
                />
              </div>

              <div class="wf-run-status-group">
                <AhStatusDot
                  v-if="activeRun"
                  :status="dotForStatus(activeRun.status)"
                  size="sm"
                />
                <AhBadge
                  :variant="badgeVariantForStatus(activeRun?.status)"
                  size="sm"
                  data-testid="wf-run-status"
                >
                  {{ statusLabel(activeRun?.status) }}
                </AhBadge>
                <RouterLink
                  v-if="activeRun?.trace_id"
                  :to="{ path: '/monitoring', query: { trace: activeRun.trace_id } }"
                  class="wf-trace-link font-mono"
                >
                  trace:{{ activeRun.trace_id.slice(0, 8) }}
                </RouterLink>
              </div>

              <div class="wf-run-btns">
                <AhButton
                  variant="primary"
                  size="sm"
                  data-testid="wf-run-btn"
                  :disabled="isRunning || draftDefinition.nodes.length === 0"
                  :loading="isRunning"
                  @click="handleRunWorkflow"
                >
                  <template #icon-left>
                    <AhIcon name="play" :size="13" />
                  </template>
                  {{ t('workflow.runWorkflow') }}
                </AhButton>
                <AhButton
                  v-if="isRunning"
                  variant="danger"
                  size="sm"
                  @click="handleCancelRun"
                >
                  {{ t('common.cancel') }}
                </AhButton>
                <button
                  v-if="activeRun"
                  type="button"
                  class="wf-run-toggle-btn"
                  :title="t('workflow.toggleRunOutput')"
                  :aria-label="t('workflow.toggleRunOutput')"
                  @click="runOutputExpanded = !runOutputExpanded"
                >
                  <AhIcon :name="runOutputExpanded ? 'chevron-down' : 'chevron-right'" :size="14" />
                </button>
              </div>
            </div>
          </div>

          <div v-if="activeRun && runOutputExpanded" class="wf-run-results">
            <div v-if="activeRun.error_message" class="wf-step-error">
              {{ activeRun.error_message }}
            </div>
            <div class="wf-step-list">
              <div
                v-for="step in displayRunSteps"
                :key="step.node_id"
                class="wf-run-step-row"
                :data-testid="`wf-run-step-${step.node_id}`"
              >
                <div class="wf-run-step-header">
                  <div class="wf-run-step-left">
                    <AhStatusDot :status="dotForStatus(step.status)" size="sm" />
                    <AhBadge size="sm" mono>{{ step.node_type }}</AhBadge>
                    <span class="wf-run-step-name">{{ step.node_name || step.node_id }}</span>
                    <AhBadge :variant="badgeVariantForStatus(step.status)" size="sm">
                      {{ statusLabel(step.status) }}
                    </AhBadge>
                  </div>
                  <div class="wf-run-step-right">
                    <span v-if="step.latency_ms !== undefined && step.latency_ms !== null" class="font-mono tabular-nums wf-step-ms">
                      {{ Math.round(step.latency_ms) }}ms
                    </span>
                    <AhButton size="sm" variant="ghost" @click="toggleStepExpand(step.node_id)">
                      {{ expandedStepIds[step.node_id] ? t('workflow.hideIo') : t('workflow.inspectIo') }}
                    </AhButton>
                  </div>
                </div>

                <div v-if="step.error_message" class="wf-step-error">
                  {{ step.error_message }}
                </div>

                <div v-if="expandedStepIds[step.node_id]" class="wf-step-io">
                  <AhJsonViewer
                    :value="{ input: step.input, output: step.output }"
                    :label="t('workflow.stepIoLabel')"
                    max-height="180px"
                  />
                </div>
              </div>
            </div>

            <div v-if="activeRun.final_output !== undefined && activeRun.final_output !== null" class="wf-final-output">
              <AhJsonViewer
                :value="activeRun.final_output"
                :label="t('workflow.finalOutputLabel')"
                max-height="180px"
              />
            </div>
          </div>
        </footer>
      </div>
    </div>
  </div>
</template>

<style scoped>
.workflow-studio {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  background-color: var(--bg-canvas);
}

.wf-error-banner,
.wf-validation-alert {
  padding: 7px 14px;
  background-color: var(--status-error-soft);
  border-bottom: 1px solid color-mix(in srgb, var(--status-error) 35%, transparent);
  color: var(--text-primary);
  font-size: var(--text-xs);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-shrink: 0;
}

.wf-studio-shell {
  display: flex;
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}

.wf-sidebar {
  width: 224px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background-color: var(--bg-surface);
  border-right: 1px solid var(--border-subtle);
}

.wf-sidebar-head {
  height: 50px;
  padding: 0 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.wf-sidebar-title {
  font-size: var(--text-sm);
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}

.wf-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.wf-workspace {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wf-studio-bar {
  min-height: 50px;
  padding: 7px 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.wf-toolbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 220px;
}

.wf-sidebar-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  flex-shrink: 0;
}

.wf-sidebar-toggle:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.wf-stage-shell {
  position: relative;
  flex: 1;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wf-canvas {
  flex: 1;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

/* Floating Slide-Over Node Inspector Drawer (Dify / Coze style) */
.wf-inspector-drawer {
  position: absolute;
  top: 12px;
  right: 12px;
  bottom: 12px;
  width: 376px;
  max-width: calc(100% - 24px);
  z-index: 40;
  display: flex;
  flex-direction: column;
  border-radius: 12px;
  background-color: color-mix(in srgb, var(--bg-surface) 96%, transparent);
  backdrop-filter: blur(14px);
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-md);
  overflow: hidden;
}

.wf-drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.wf-drawer-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.wf-drawer-title {
  font-size: var(--text-sm);
  font-weight: 600;
  letter-spacing: -0.01em;
  color: var(--text-primary);
}

.wf-drawer-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.wf-drawer-close:hover {
  background-color: var(--bg-hover);
  color: var(--text-primary);
}

.wf-drawer-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px;
}

.wf-drawer-slide-enter-active,
.wf-drawer-slide-leave-active {
  transition: transform 180ms cubic-bezier(0.22, 1, 0.36, 1), opacity 160ms ease;
}

.wf-drawer-slide-enter-from,
.wf-drawer-slide-leave-to {
  transform: translateX(20px);
  opacity: 0;
}

.wf-run-dock {
  flex-shrink: 0;
  background-color: var(--bg-surface);
  border-top: 1px solid var(--border-subtle);
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.wf-run-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.wf-run-input-inline {
  flex: 1 1 280px;
  min-width: 0;
}

.wf-run-input-inline :deep(.ah-textarea-control) {
  min-height: 34px;
  max-height: 84px;
  padding: 6px 10px;
  line-height: 1.4;
}

.wf-run-bar-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.wf-run-toggle-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
}

.wf-run-toggle-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.wf-empty-actions {
  display: flex;
  gap: var(--space-2);
}

.wf-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  cursor: pointer;
}

.wf-item:hover {
  background-color: var(--bg-hover);
}

.wf-item.is-active {
  background-color: var(--bg-elevated);
  border-color: var(--accent-primary);
}

.wf-item-main {
  min-width: 0;
  flex: 1;
}

.wf-item-title {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.wf-item-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.wf-delete-btn {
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

.wf-delete-btn:hover {
  background-color: var(--status-error-soft);
  color: var(--status-error);
}

.wf-toolbar-name {
  min-width: 160px;
  max-width: 300px;
  flex: 1;
}

.wf-toolbar-name :deep(.ah-input-control),
.wf-add-node-wrap :deep(.ah-select-control) {
  height: 30px;
  font-size: var(--text-xs);
}

.wf-toolbar-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.wf-mode-toggle {
  display: inline-flex;
  gap: var(--space-1);
}

.wf-add-node-wrap {
  min-width: 146px;
}

.wf-node-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wf-node-card {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-default);
  border-left: 4px solid var(--accent-primary);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-node-card.type-intent {
  border-left-color: var(--domain-intent);
}
.wf-node-card.type-wiki {
  border-left-color: var(--domain-wiki);
}
.wf-node-card.type-ocr {
  border-left-color: var(--domain-ocr);
}
.wf-node-card.type-tool {
  border-left-color: var(--domain-tool);
}
.wf-node-card.type-mcp {
  border-left-color: var(--domain-mcp);
}
.wf-node-card.type-condition {
  border-left-color: var(--status-warning);
}
.wf-node-card.type-output {
  border-left-color: var(--status-success);
}

.wf-node-card.is-selected {
  box-shadow: var(--focus-ring);
}

.wf-node-card.has-validation-error,
.wf-node-card.is-failed {
  border-color: var(--status-error);
}

.wf-node-card.is-running {
  border-color: var(--status-running);
}

.wf-node-card.is-completed {
  border-color: var(--status-success);
}

.wf-node-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.wf-node-identity,
.wf-node-controls {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.wf-node-name {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.wf-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  color: var(--text-secondary);
  font-size: var(--text-xs);
}

.wf-icon-btn:disabled {
  opacity: 0.4;
}

.wf-icon-btn.is-danger:hover {
  color: var(--status-error);
  border-color: var(--status-error);
}

.wf-branch-lanes {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}

.wf-branch-lane {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
  font-size: var(--text-xs);
}

.wf-branch-lane.is-true {
  border-color: var(--status-success);
}

.wf-branch-lane.is-false {
  border-color: var(--status-warning);
}

.wf-branch-label {
  font-weight: 600;
  color: var(--text-primary);
}

.wf-branch-empty,
.wf-next-arrow {
  color: var(--text-muted);
  font-size: var(--text-xs);
}

.wf-next-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.wf-json-pane {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-json-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.wf-json-hint {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.wf-inspector-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.wf-two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}

.wf-chip-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.wf-tpl-chip {
  padding: 2px 7px;
  border-radius: 5px;
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 11px;
  transition: border-color 120ms ease, color 120ms ease, background-color 120ms ease;
}

.wf-tpl-chip:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
  background-color: var(--bg-hover);
}

.wf-tpl-chip.is-var {
  background-color: var(--accent-primary-soft);
  border-color: color-mix(in srgb, var(--accent-primary) 26%, transparent);
  color: var(--accent-primary-hover);
}

.wf-output-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
}

.wf-output-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
}

.wf-output-ref-pill {
  font-size: 10.5px;
  padding: 1px 6px;
  border-radius: 5px;
  background-color: var(--accent-primary-soft);
  color: var(--accent-primary-hover);
}

.wf-output-fields {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.wf-output-fields-label {
  font-size: 11px;
  color: var(--text-muted);
}

.wf-output-schema-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.wf-output-schema-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border-radius: 5px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  font-size: 10.5px;
}

.wf-schema-key {
  color: var(--text-primary);
}

.wf-schema-type {
  color: var(--text-muted);
  font-size: 10px;
}

.wf-edge-picker {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  padding: var(--space-2);
  border-radius: var(--radius-md);
  background-color: var(--bg-inset);
  border: 1px solid var(--border-subtle);
}

.wf-edge-picker-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
}

.wf-edge-check {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.wf-run-header-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.wf-run-status-group {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.wf-run-session-inline {
  width: 200px;
  max-width: 100%;
}

.wf-run-session-inline :deep(.ah-select-control) {
  height: 30px;
  font-size: var(--text-xs);
}

.wf-trace-link {
  font-size: var(--text-xs);
  color: var(--accent-primary-hover);
}

.wf-run-input-bar {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-run-btns {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.wf-run-results {
  max-height: 220px;
  overflow-y: auto;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-step-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-run-step-row {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-run-step-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.wf-run-step-left,
.wf-run-step-right {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.wf-run-step-name {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
}

.wf-step-ms {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.wf-step-error {
  font-size: var(--text-xs);
  color: var(--status-error);
}

.wf-skeleton-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.wf-skeleton-row {
  height: 44px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
}

@media (max-width: 900px) {
  .workflow-studio {
    height: auto;
    min-height: 100%;
    overflow: visible;
  }

  .wf-studio-shell {
    flex-direction: column;
    overflow: visible;
  }

  .wf-sidebar {
    width: 100%;
    max-height: 220px;
    border-right: none;
    border-bottom: 1px solid var(--border-subtle);
  }

  .wf-stage-shell {
    min-height: 460px;
  }

  .wf-inspector-drawer {
    top: 8px;
    right: 8px;
    bottom: 8px;
    left: 8px;
    width: auto;
    max-width: none;
  }

  .wf-run-session-inline {
    width: 100%;
  }
}
</style>
