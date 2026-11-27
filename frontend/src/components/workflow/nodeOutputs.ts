import type { WorkflowEdge, WorkflowNode, WorkflowNodeType } from '@/api/types';

export interface NodeOutputField {
  key: string;
  valueType: 'string' | 'number' | 'boolean' | 'array' | 'object' | 'any';
  primary?: boolean;
}

export interface UpstreamVariableChip {
  label: string;
  token: string;
  kind: 'input' | 'var' | 'step';
  nodeId?: string;
}

const NODE_OUTPUT_SCHEMAS: Record<WorkflowNodeType, NodeOutputField[]> = {
  intent: [
    { key: 'intent', valueType: 'string', primary: true },
    { key: 'confidence', valueType: 'number' },
    { key: 'method', valueType: 'string' },
    { key: 'target_tools', valueType: 'array' },
  ],
  wiki: [
    { key: 'hits', valueType: 'array', primary: true },
    { key: 'hits.0.content', valueType: 'string' },
    { key: 'rewritten_queries', valueType: 'array' },
  ],
  ocr: [
    { key: 'text', valueType: 'string', primary: true },
    { key: 'mean_confidence', valueType: 'number' },
    { key: 'blocks', valueType: 'array' },
  ],
  tool: [
    { key: 'result', valueType: 'any', primary: true },
    { key: 'tool', valueType: 'string' },
  ],
  mcp: [
    { key: 'content', valueType: 'any', primary: true },
    { key: 'server_id', valueType: 'string' },
  ],
  llm: [
    { key: 'content', valueType: 'string', primary: true },
    { key: 'model', valueType: 'string' },
    { key: 'usage', valueType: 'object' },
  ],
  condition: [
    { key: 'matched', valueType: 'boolean', primary: true },
    { key: 'branch', valueType: 'string' },
    { key: 'evaluated_text', valueType: 'string' },
  ],
  output: [{ key: 'final_output', valueType: 'any', primary: true }],
};

export function getNodeOutputSchema(type: WorkflowNodeType): NodeOutputField[] {
  return NODE_OUTPUT_SCHEMAS[type] ?? [];
}

export function resolveNodeOutputKey(node: WorkflowNode): string {
  const direct = typeof node.output_key === 'string' ? node.output_key.trim() : '';
  if (direct) return direct;
  const fromCfg =
    node.config && typeof node.config.output_key === 'string'
      ? node.config.output_key.trim()
      : '';
  return fromCfg;
}

export function isValidOutputKey(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) return true;
  return /^[a-zA-Z_][a-zA-Z0-9_-]*$/.test(trimmed);
}

/**
 * Computes upstream variable chips for downstream nodes, combining:
 * - Workflow input (`{{input}}`)
 * - Named upstream `output_key` variables (`{{vars.<key>}}` + primary field)
 * - Standard step output references (`{{steps.<id>.output}}` + primary field)
 */
export function buildUpstreamVariables(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
  selectedNodeId: string | null,
): UpstreamVariableChip[] {
  const chips: UpstreamVariableChip[] = [
    { label: '{{input}}', token: '{{input}}', kind: 'input' },
  ];
  if (!selectedNodeId) return chips;

  const incoming = new Map<string, string[]>();
  for (const e of edges) {
    const src = e.source ?? e.from ?? '';
    const tgt = e.target ?? e.to ?? '';
    if (!src || !tgt) continue;
    const list = incoming.get(tgt) ?? [];
    list.push(src);
    incoming.set(tgt, list);
  }

  // BFS backward to find true graph ancestors first
  const ancestorIds = new Set<string>();
  const queue = [...(incoming.get(selectedNodeId) ?? [])];
  while (queue.length > 0) {
    const cur = queue.shift()!;
    if (cur === selectedNodeId || ancestorIds.has(cur)) continue;
    ancestorIds.add(cur);
    for (const parent of incoming.get(cur) ?? []) {
      if (!ancestorIds.has(parent)) queue.push(parent);
    }
  }

  const selectedIdx = nodes.findIndex((n) => n.id === selectedNodeId);
  const priorNodes =
    ancestorIds.size > 0
      ? nodes.filter((n) => ancestorIds.has(n.id))
      : selectedIdx > 0
        ? nodes.slice(0, selectedIdx)
        : [];

  for (const up of priorNodes) {
    const outKey = resolveNodeOutputKey(up);
    const primaryField = getNodeOutputSchema(up.type).find((f) => f.primary);

    if (outKey) {
      chips.push({
        label: `vars.${outKey}`,
        token: `{{vars.${outKey}}}`,
        kind: 'var',
        nodeId: up.id,
      });
      if (primaryField && up.type !== 'output') {
        chips.push({
          label: `vars.${outKey}.${primaryField.key}`,
          token: `{{vars.${outKey}.${primaryField.key}}}`,
          kind: 'var',
          nodeId: up.id,
        });
      }
    }

    chips.push({
      label: `{{steps.${up.id}.output}}`,
      token: `{{steps.${up.id}.output}}`,
      kind: 'step',
      nodeId: up.id,
    });
  }

  return chips;
}
