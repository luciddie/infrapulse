import type {TopologyLink, TopologyNode} from './types';

export const NODE_WIDTH = 184;
export const NODE_HEIGHT = 64;
const X_STEP = 232;
const Y_STEP = 104;
const PAD = 32;

export interface LayoutNode {
  key: string;
  device: TopologyNode | null;
  label: string;
  x: number;
  y: number;
}

export interface LayoutEdge {
  link: TopologyLink;
  source: string;
  target: string;
  lane: number;
}

export interface GraphLayout {
  nodes: LayoutNode[];
  edges: LayoutEdge[];
  width: number;
  height: number;
}

const deviceKey = (id: number) => 'device:' + id;

export function layoutGraph(devices: TopologyNode[], links: TopologyLink[]): GraphLayout {
  const vertices = new Map<string, LayoutNode>();
  const adjacency = new Map<string, Set<string>>();
  const edges: LayoutEdge[] = [];
  function add(key: string, device: TopologyNode | null, label: string) {
    if (vertices.has(key)) return;
    vertices.set(key, {key, device, label, x: 0, y: 0});
    adjacency.set(key, new Set());
  }
  for (const device of devices) {
    add(deviceKey(device.id), device, device.display_name || device.hostname || device.ip_address);
  }
  const seen = new Set<string>();
  for (const link of [...links].sort((a,b) => a.id.localeCompare(b.id))) {
    if (seen.has(link.id)) continue;
    seen.add(link.id);
    const source = deviceKey(link.source_device_id);
    add(source, null, 'Device #' + link.source_device_id);
    // Keep unidentified observations separate: shared advertised chassis
    // identifiers do not establish that unknown neighbors are the same device.
    const target = link.target_device_id === null || link.target_device_id === link.source_device_id
      ? 'unknown:' + link.id : deviceKey(link.target_device_id);
    add(target, null, target.startsWith('unknown:') ? link.remote_chassis_id : 'Device #' + link.target_device_id);
    adjacency.get(source)!.add(target);
    adjacency.get(target)!.add(source);
    edges.push({link, source, target, lane: 0});
  }

  // Group parallel edges without dropping evidence. Use centered lane offsets.
  const groups = new Map<string, LayoutEdge[]>();
  for (const edge of edges) {
    const pair = JSON.stringify([edge.source, edge.target].sort());
    const group = groups.get(pair) || [];
    group.push(edge);
    groups.set(pair, group);
  }
  for (const group of groups.values()) {
    group.forEach((edge, index) => {
      const offset = index - (group.length - 1) / 2;
      edge.lane = edge.source < edge.target ? offset : -offset;
    });
  }

  const remaining = new Set(vertices.keys());
  const ordered = [...remaining].sort((a,b) =>
    Number(vertices.get(b)!.device !== null) - Number(vertices.get(a)!.device !== null)
    || adjacency.get(b)!.size - adjacency.get(a)!.size || a.localeCompare(b));
  let top = PAD;
  let right = PAD;
  for (const root of ordered) {
    if (!remaining.delete(root)) continue;
    // Breadth-first component layout; root selection is visual only, not a
    // claim that the highest-degree device is a router or spanning-tree root.
    const queue: {key:string; depth:number}[] = [{key:root,depth:0}];
    const layers: string[][] = [];
    for (let cursor = 0; cursor < queue.length; cursor++) {
      const {key, depth} = queue[cursor];
      (layers[depth] ||= []).push(key);
      for (const neighbor of [...adjacency.get(key)!].sort()) {
        if (remaining.delete(neighbor)) queue.push({key:neighbor,depth:depth+1});
      }
    }
    const rows = Math.max(...layers.map(layer => layer.length));
    layers.forEach((layer, depth) => {
      layer.forEach((key, index) => {
        const node = vertices.get(key)!;
        node.x = PAD + depth * X_STEP;
        node.y = top + (index + (rows-layer.length)/2) * Y_STEP;
        right = Math.max(right, node.x + NODE_WIDTH + PAD);
      });
    });
    top += rows * Y_STEP + PAD;
  }
  return {nodes:[...vertices.values()], edges, width:Math.max(480,right), height:Math.max(320,top)};
}
