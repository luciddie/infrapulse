import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Download, Expand, Layers, Maximize2, Minimize2, RefreshCw, Search, ZoomIn, ZoomOut } from 'lucide-react';

type TopologyLayer = 'sites' | 'physical' | 'l2' | 'l3' | 'dependencies';
type GroupByMode = 'site' | 'subnet' | 'vlan' | 'switch' | 'device_group' | 'none';

type LayeredNode = {
  id: string;
  kind: 'device' | 'group' | 'site';
  device_id?: number;
  group_key?: string;
  label: string;
  subtitle: string;
  category?: string | null;
  status: string;
  member_count?: number;
  offline_count?: number;
  is_rca_root?: boolean;
  in_blast_radius?: boolean;
  has_topology_change?: boolean;
  in_active_chain?: boolean;
};

type LayeredEdge = {
  id: string;
  source: string;
  target: string;
  label: string;
  protocol: string;
  confirmed: boolean;
  stale: boolean;
  in_active_chain?: boolean;
};

type GroupSummary = {
  group_key: string;
  label: string;
  member_count: number;
  offline_count: number;
  rca_root_count: number;
  blast_radius_count: number;
  expanded: boolean;
};

type LayeredResponse = {
  generated_at: string;
  layer: TopologyLayer;
  group_by: GroupByMode;
  site_id: number | null;
  total_devices: number;
  visible_nodes: number;
  hidden_nodes: number;
  visible_edges: number;
  hidden_edges: number;
  nodes: LayeredNode[];
  edges: LayeredEdge[];
  groups: GroupSummary[];
  active_chain_node_ids: string[];
  active_chain_edge_ids: string[];
  limitations: string[];
};

const NODE_W = 204;
const NODE_H = 62;

export function LayeredTopologyPanel({
  apiKey,
  revision,
  siteId,
}: {
  apiKey: string;
  revision: number;
  siteId?: number | null;
}) {
  const [layer, setLayer] = useState<TopologyLayer>('physical');
  const [groupBy, setGroupBy] = useState<GroupByMode>('subnet');
  const [search, setSearch] = useState('');
  const [focusDeviceId, setFocusDeviceId] = useState<number | null>(null);
  const [expandedGroups, setExpandedGroups] = useState<string[]>([]);
  const [data, setData] = useState<LayeredResponse | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [tick, setTick] = useState(0);

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 24, y: 24 });
  const dragRef = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const controller = new AbortController();
    setState('loading');
    const qs = new URLSearchParams({
      layer,
      group_by: groupBy,
      max_nodes: '120',
    });
    if (siteId != null) qs.set('site_id', String(siteId));
    if (search.trim()) qs.set('search', search.trim());
    if (focusDeviceId != null) qs.set('focus_device_id', String(focusDeviceId));
    if (expandedGroups.length > 0) qs.set('expanded_groups', expandedGroups.join(','));

    fetch(`/api/topology/layers?${qs.toString()}`, {
      signal: controller.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (controller.signal.aborted) return;
        if (res && Array.isArray(res.nodes)) {
          setData(res as LayeredResponse);
          setState('ready');
        } else {
          setState('error');
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setState('error');
      });
    return () => controller.abort();
  }, [apiKey, revision, siteId, layer, groupBy, search, focusDeviceId, expandedGroups, tick]);

  const positioned = useMemo(() => {
    if (!data) return { nodes: [] as Array<LayeredNode & { x: number; y: number }>, width: 920, height: 420 };
    const cols = Math.max(2, Math.min(5, Math.ceil(Math.sqrt(Math.max(1, data.nodes.length)))));
    const gapX = 246;
    const gapY = 104;
    const nodes = data.nodes.map((n, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      return {
        ...n,
        x: 32 + col * gapX,
        y: 32 + row * gapY,
      };
    });
    const rows = Math.max(1, Math.ceil(data.nodes.length / cols));
    return {
      nodes,
      width: Math.max(820, 64 + cols * gapX),
      height: Math.max(360, 64 + rows * gapY),
    };
  }, [data]);

  const posById = useMemo(() => new Map(positioned.nodes.map((n) => [n.id, n])), [positioned.nodes]);

  function toggleGroup(gk: string) {
    setExpandedGroups((prev) => (prev.includes(gk) ? prev.filter((x) => x !== gk) : [...prev, gk]));
  }

  function exportSvg() {
    if (!svgRef.current) return;
    const serializer = new XMLSerializer();
    const svgText = serializer.serializeToString(svgRef.current);
    const blob = new Blob([svgText], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `infrapulse-topology-${layer}-${groupBy}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function exportJson() {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `infrapulse-topology-${layer}-${groupBy}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="panel workspace-table" aria-label="Advanced Layered Topology">
      <div className="panel-head">
        <div>
          <h2>Advanced Network Topology</h2>
          <p>Multi-layer views, interactive grouping, RCA blast-radius overlay &amp; 10k-scale rendering</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" onClick={exportSvg} disabled={!data}>
            <Download size={14} /> Export SVG
          </button>
          <button type="button" onClick={exportJson} disabled={!data}>
            <Download size={14} /> Export JSON
          </button>
          <button type="button" onClick={() => setTick((n) => n + 1)}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      <div className="monitoring-fields-grid intelligence-filter-grid" style={{ marginBottom: 12 }}>
        <label>
          Topology Layer
          <select aria-label="Topology Layer" value={layer} onChange={(e) => setLayer(e.target.value as TopologyLayer)}>
            <option value="sites">Sites</option>
            <option value="physical">Physical Infrastructure</option>
            <option value="l2">L2 Network (LLDP/VLAN)</option>
            <option value="l3">L3 Network (Subnets)</option>
            <option value="dependencies">Device Dependencies</option>
          </select>
        </label>
        <label>
          Group By
          <select aria-label="Group By" value={groupBy} onChange={(e) => setGroupBy(e.target.value as GroupByMode)}>
            <option value="subnet">Subnets</option>
            <option value="site">Sites</option>
            <option value="vlan">VLAN</option>
            <option value="switch">Switches</option>
            <option value="device_group">Device Groups</option>
            <option value="none">No Grouping (Flat)</option>
          </select>
        </label>
        <label>
          Search / Focus
          <div style={{ display: 'flex', gap: 6 }}>
            <input
              aria-label="Search layered topology"
              placeholder="Hostname, IP, vendor…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {focusDeviceId !== null && (
              <button type="button" onClick={() => setFocusDeviceId(null)}>
                Clear focus
              </button>
            )}
          </div>
        </label>
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 6 }}>
          <button type="button" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.4, Number((z - 0.15).toFixed(2))))}>
            <ZoomOut size={14} />
          </button>
          <button type="button" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(2.2, Number((z + 0.15).toFixed(2))))}>
            <ZoomIn size={14} />
          </button>
          <button
            type="button"
            onClick={() => {
              setZoom(1);
              setPan({ x: 24, y: 24 });
            }}
          >
            Reset view
          </button>
        </div>
      </div>

      {data && (
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10, marginBottom: 10, fontSize: '0.86rem' }}>
          <span className="muted">
            Total devices: <strong>{data.total_devices}</strong> · Visible nodes: <strong>{data.visible_nodes}</strong> · Hidden/collapsed:{' '}
            <strong>{data.hidden_nodes}</strong> · Visible edges: <strong>{data.visible_edges}</strong>
          </span>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            <span className="pill danger">RCA Root</span>
            <span className="pill warning">Blast Radius</span>
            <span className="pill">Active Chain</span>
            <span className="pill">Topo Change</span>
          </div>
        </div>
      )}

      {data && data.groups.length > 0 && groupBy !== 'none' && (
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
          {data.groups.slice(0, 16).map((grp) => (
            <button
              key={grp.group_key}
              type="button"
              className={`pill ${grp.expanded ? 'active' : ''}`}
              onClick={() => toggleGroup(grp.group_key)}
            >
              {grp.expanded ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
              {grp.label} ({grp.member_count})
              {grp.offline_count > 0 ? ` · ${grp.offline_count} down` : ''}
            </button>
          ))}
        </div>
      )}

      {state === 'loading' && <p className="muted">Loading layered topology…</p>}
      {state === 'error' && <p role="alert" className="notice">Advanced topology data unavailable.</p>}

      {state === 'ready' && data && (
        <div
          style={{
            border: '1px solid rgba(255,255,255,0.12)',
            borderRadius: 12,
            background: '#09090b',
            overflow: 'hidden',
            height: 460,
            cursor: 'grab',
          }}
          onPointerDown={(e) => {
            dragRef.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
          }}
          onPointerMove={(e) => {
            if (!dragRef.current) return;
            setPan({
              x: dragRef.current.px + (e.clientX - dragRef.current.x),
              y: dragRef.current.py + (e.clientY - dragRef.current.y),
            });
          }}
          onPointerUp={() => {
            dragRef.current = null;
          }}
          onWheel={(e) => {
            e.preventDefault();
            const delta = e.deltaY < 0 ? 0.1 : -0.1;
            setZoom((z) => Math.max(0.4, Math.min(2.2, Number((z + delta).toFixed(2)))));
          }}
        >
          <svg
            ref={svgRef}
            width="100%"
            height="100%"
            viewBox={`0 0 ${positioned.width} ${positioned.height}`}
            role="img"
            aria-label="Layered Network Topology Graph"
          >
            <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
              {data.edges.map((edge) => {
                const s = posById.get(edge.source);
                const t = posById.get(edge.target);
                if (!s || !t) return null;
                const x1 = s.x + NODE_W / 2;
                const y1 = s.y + NODE_H / 2;
                const x2 = t.x + NODE_W / 2;
                const y2 = t.y + NODE_H / 2;
                const stroke = edge.in_active_chain
                  ? '#38bdf8'
                  : edge.stale
                    ? '#71717a'
                    : edge.confirmed
                      ? '#34d399'
                      : '#a1a1aa';
                return (
                  <g key={edge.id}>
                    <line
                      x1={x1}
                      y1={y1}
                      x2={x2}
                      y2={y2}
                      stroke={stroke}
                      strokeWidth={edge.in_active_chain ? 3 : 1.5}
                      strokeDasharray={edge.confirmed ? undefined : '5 4'}
                      opacity={0.8}
                    />
                  </g>
                );
              })}

              {positioned.nodes.map((n) => {
                const border = n.is_rca_root
                  ? '#ef4444'
                  : n.in_blast_radius
                    ? '#f59e0b'
                    : n.in_active_chain
                      ? '#38bdf8'
                      : n.status === 'offline'
                        ? '#f87171'
                        : 'rgba(255,255,255,0.2)';
                return (
                  <g
                    key={n.id}
                    transform={`translate(${n.x}, ${n.y})`}
                    style={{ cursor: 'pointer' }}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (n.kind === 'group' && n.group_key) {
                        toggleGroup(n.group_key);
                      } else if (n.kind === 'device' && n.device_id != null) {
                        setFocusDeviceId((prev) => (prev === n.device_id ? null : n.device_id ?? null));
                      }
                    }}
                  >
                    <rect
                      width={NODE_W}
                      height={NODE_H}
                      rx={10}
                      fill={n.kind === 'group' ? '#18181b' : '#111114'}
                      stroke={border}
                      strokeWidth={n.is_rca_root || n.in_active_chain ? 2.5 : 1.2}
                    />
                    <circle
                      cx={16}
                      cy={22}
                      r={5}
                      fill={n.status === 'offline' ? '#ef4444' : n.status === 'degraded' ? '#f59e0b' : '#22c55e'}
                    />
                    <text x={28} y={26} fill="#fafafa" fontSize="13" fontWeight="600">
                      {n.label.slice(0, 22)}
                    </text>
                    <text x={16} y={46} fill="#a1a1aa" fontSize="11">
                      {n.subtitle.slice(0, 28)}
                    </text>
                    {n.is_rca_root && (
                      <text x={NODE_W - 64} y={16} fill="#fca5a5" fontSize="10" fontWeight="700">
                        RCA ROOT
                      </text>
                    )}
                    {!n.is_rca_root && n.has_topology_change && (
                      <text x={NODE_W - 22} y={16} fill="#38bdf8" fontSize="11" fontWeight="700">
                        Δ
                      </text>
                    )}
                  </g>
                );
              })}
            </g>
          </svg>
        </div>
      )}

      {data && data.limitations.length > 0 && (
        <p className="muted" style={{ marginTop: 8, fontSize: '0.85rem' }}>
          {data.limitations.join(' · ')}
        </p>
      )}
    </section>
  );
}
