import type { WorkflowEdge, WorkflowNode } from '@/api/types';

export interface NodePosition {
  x: number;
  y: number;
}

const ORIGIN_X = 60;
const ORIGIN_Y = 72;
const LAYER_X_GAP = 340;
const NODE_Y_GAP = 186;
const MIN_NON_OVERLAP_X = 276;
const MIN_NON_OVERLAP_Y = 128;

function edgeSource(edge: WorkflowEdge): string {
  return edge.source ?? edge.from ?? '';
}

function edgeTarget(edge: WorkflowEdge): string {
  return edge.target ?? edge.to ?? '';
}

export function hasValidPosition(
  pos: WorkflowNode['position'],
): pos is NodePosition {
  return (
    Boolean(pos) &&
    typeof pos?.x === 'number' &&
    Number.isFinite(pos.x) &&
    typeof pos?.y === 'number' &&
    Number.isFinite(pos.y)
  );
}

/**
 * Deterministic left-to-right layered DAG layout (Dify / Coze style).
 * Handles disconnected subgraphs, condition true/false branch ordering, and cycles safely.
 */
export function computeAutoLayout(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
): Record<string, NodePosition> {
  if (nodes.length === 0) return {};

  const nodeIds = nodes.map((n) => n.id);
  const nodeIndex = new Map<string, number>(nodeIds.map((id, idx) => [id, idx]));
  const nodeSet = new Set(nodeIds);

  const outgoing = new Map<string, Array<{ target: string; condition?: string | null }>>();
  const incoming = new Map<string, string[]>();
  const indegree = new Map<string, number>();

  for (const id of nodeIds) {
    outgoing.set(id, []);
    incoming.set(id, []);
    indegree.set(id, 0);
  }

  for (const edge of edges) {
    const src = edgeSource(edge);
    const tgt = edgeTarget(edge);
    if (!nodeSet.has(src) || !nodeSet.has(tgt) || src === tgt) continue;
    const outs = outgoing.get(src)!;
    if (!outs.some((o) => o.target === tgt && (o.condition ?? null) === (edge.condition ?? null))) {
      outs.push({ target: tgt, condition: edge.condition ?? null });
      incoming.get(tgt)!.push(src);
      indegree.set(tgt, (indegree.get(tgt) ?? 0) + 1);
    }
  }

  // Kahn's topological layering (longest path from roots)
  const layer = new Map<string, number>();
  const queue: string[] = [];
  for (const id of nodeIds) {
    if ((indegree.get(id) ?? 0) === 0) {
      layer.set(id, 0);
      queue.push(id);
    }
  }

  const visited = new Set<string>();
  while (queue.length > 0) {
    const cur = queue.shift()!;
    visited.add(cur);
    const curLayer = layer.get(cur) ?? 0;

    // Sort outgoing so `true` branch comes above `false` branch
    const outs = [...(outgoing.get(cur) ?? [])].sort((a, b) => {
      const rank = (c?: string | null) => (c === 'true' ? 0 : c === 'false' ? 2 : 1);
      const diff = rank(a.condition) - rank(b.condition);
      if (diff !== 0) return diff;
      return (nodeIndex.get(a.target) ?? 0) - (nodeIndex.get(b.target) ?? 0);
    });

    for (const out of outs) {
      const nextLayer = Math.max(layer.get(out.target) ?? 0, curLayer + 1);
      layer.set(out.target, nextLayer);
      const nextDeg = (indegree.get(out.target) ?? 1) - 1;
      indegree.set(out.target, nextDeg);
      if (nextDeg === 0) {
        queue.push(out.target);
      }
    }
  }

  // Cyclic / unvisited nodes fall back to subsequent layers deterministically
  let maxLayer = 0;
  for (const lv of layer.values()) {
    if (lv > maxLayer) maxLayer = lv;
  }
  for (const id of nodeIds) {
    if (!visited.has(id)) {
      const parentLayers = (incoming.get(id) ?? [])
        .map((p) => layer.get(p))
        .filter((v): v is number => v !== undefined);
      const fallbackLayer = parentLayers.length > 0 ? Math.max(...parentLayers) + 1 : maxLayer + 1;
      layer.set(id, fallbackLayer);
      maxLayer = Math.max(maxLayer, fallbackLayer);
    }
  }

  // Group nodes by layer
  const columns = new Map<number, string[]>();
  for (const id of nodeIds) {
    const lv = layer.get(id) ?? 0;
    const col = columns.get(lv) ?? [];
    col.push(id);
    columns.set(lv, col);
  }

  // Order each column by parent average y-order (and true/false branch preference)
  const sortedLayers = [...columns.keys()].sort((a, b) => a - b);
  const rowOrder = new Map<string, number>();

  for (const lv of sortedLayers) {
    const col = columns.get(lv)!;
    if (lv > 0) {
      col.sort((a, b) => {
        const score = (nodeId: string) => {
          const parents = incoming.get(nodeId) ?? [];
          if (parents.length === 0) return (nodeIndex.get(nodeId) ?? 0) + 1000;
          let sum = 0;
          let count = 0;
          for (const p of parents) {
            const base = rowOrder.get(p) ?? 0;
            const edge = (outgoing.get(p) ?? []).find((o) => o.target === nodeId);
            const bias = edge?.condition === 'true' ? -0.3 : edge?.condition === 'false' ? 0.3 : 0;
            sum += base + bias;
            count += 1;
          }
          return count > 0 ? sum / count : 0;
        };
        const diff = score(a) - score(b);
        if (Math.abs(diff) > 1e-4) return diff;
        return (nodeIndex.get(a) ?? 0) - (nodeIndex.get(b) ?? 0);
      });
    }
    col.forEach((id, idx) => rowOrder.set(id, idx));
  }

  const maxColHeight = Math.max(1, ...[...columns.values()].map((c) => c.length));
  const totalHeight = (maxColHeight - 1) * NODE_Y_GAP;

  const positions: Record<string, NodePosition> = {};
  for (const lv of sortedLayers) {
    const col = columns.get(lv)!;
    const colHeight = (col.length - 1) * NODE_Y_GAP;
    const yStart = ORIGIN_Y + Math.round((totalHeight - colHeight) / 2);
    col.forEach((id, rowIdx) => {
      positions[id] = {
        x: Math.round(ORIGIN_X + lv * LAYER_X_GAP),
        y: Math.round(yStart + rowIdx * NODE_Y_GAP),
      };
    });
  }

  return positions;
}

export function hasOverlappingPositions(nodes: WorkflowNode[]): boolean {
  const positioned = nodes.filter((n) => hasValidPosition(n.position));
  for (let i = 0; i < positioned.length; i += 1) {
    const a = positioned[i].position!;
    for (let j = i + 1; j < positioned.length; j += 1) {
      const b = positioned[j].position!;
      if (
        Math.abs(a.x - b.x) < MIN_NON_OVERLAP_X &&
        Math.abs(a.y - b.y) < MIN_NON_OVERLAP_Y
      ) {
        return true;
      }
    }
  }
  return false;
}

/**
 * Returns a resolved position map for rendering: keeps existing persisted coordinates
 * when non-overlapping, and automatically de-overlaps legacy tightly packed templates
 * or fills missing nodes via DAG auto-layout without mutating the source array.
 */
export function resolveDisplayPositions(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
): Record<string, NodePosition> {
  const auto = computeAutoLayout(nodes, edges);
  if (hasOverlappingPositions(nodes)) {
    return auto;
  }
  const result: Record<string, NodePosition> = {};

  for (const node of nodes) {
    if (hasValidPosition(node.position)) {
      result[node.id] = {
        x: Math.round(node.position.x),
        y: Math.round(node.position.y),
      };
    } else {
      result[node.id] = auto[node.id] ?? { x: ORIGIN_X, y: ORIGIN_Y };
    }
  }
  return result;
}

/**
 * Suggests a clean canvas coordinate for a node added via toolbar/dropdown (not dropped).
 */
export function suggestNextNodePosition(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
  selectedNodeId: string | null,
): NodePosition {
  if (nodes.length === 0) {
    return { x: ORIGIN_X, y: ORIGIN_Y };
  }
  const positions = resolveDisplayPositions(nodes, edges);
  if (selectedNodeId && positions[selectedNodeId]) {
    const base = positions[selectedNodeId];
    const candidate = { x: base.x + LAYER_X_GAP, y: base.y };
    const collides = (pt: NodePosition) =>
      Object.values(positions).some(
        (existing) => Math.abs(existing.x - pt.x) < 120 && Math.abs(existing.y - pt.y) < 90,
      );
    let yOffset = 0;
    while (collides({ x: candidate.x, y: candidate.y + yOffset }) && yOffset < 900) {
      yOffset += NODE_Y_GAP;
    }
    return { x: Math.round(candidate.x), y: Math.round(candidate.y + yOffset) };
  }

  let maxX = ORIGIN_X;
  let avgY = ORIGIN_Y;
  const all = Object.values(positions);
  for (const p of all) {
    if (p.x > maxX) maxX = p.x;
  }
  avgY = Math.round(all.reduce((acc, p) => acc + p.y, 0) / all.length);
  return { x: Math.round(maxX + LAYER_X_GAP), y: avgY };
}

/**
 * Checks whether adding directed edge (source -> target) would create a cycle in the DAG.
 */
export function wouldCreateCycle(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
  source: string,
  target: string,
): boolean {
  if (!source || !target) return false;
  if (source === target) return true;

  const adj = new Map<string, string[]>();
  for (const n of nodes) adj.set(n.id, []);
  for (const e of edges) {
    const s = edgeSource(e);
    const t = edgeTarget(e);
    if (!adj.has(s)) adj.set(s, []);
    adj.get(s)!.push(t);
  }

  // If `source` is already reachable from `target`, adding `source -> target` closes a cycle.
  const visited = new Set<string>();
  const stack = [target];
  while (stack.length > 0) {
    const cur = stack.pop()!;
    if (cur === source) return true;
    if (visited.has(cur)) continue;
    visited.add(cur);
    for (const nxt of adj.get(cur) ?? []) {
      if (!visited.has(nxt)) stack.push(nxt);
    }
  }
  return false;
}
