import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { PointerEvent, WheelEvent } from 'react';
import './topology.css';

export type MapDevice = {
  id: number;
  device_uid?: string;
  ip_address: string;
  hostname?: string | null;
  display_name?: string | null;
  vendor?: string | null;
  category?: string | null;
  mac_address?: string | null;
  status: string;
  last_seen?: string | null;
};

type MapNode = {
  key: string;
  idLabel: string;
  title: string;
  subtitle: string;
  meta: string;
  role: 'infra' | 'endpoint' | 'offline';
  tier: 0 | 1 | 2;
  x: number;
  y: number;
  device?: MapDevice;
};

type MapEdge = {
  id: string;
  from: string;
  to: string;
  label: string;
  confirmed: boolean;
  lane: number;
  source?: string;
  vlan?: string;
  observedAt?: string;
  stale?: boolean;
};

const CARD_W = 216;
const CARD_H = 66;

function formatAge(lastSeen?: string | null): string {
  if (!lastSeen) return 'No timestamp';
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(lastSeen).getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function isInfraDevice(d: MapDevice): boolean {
  const cat = (d.category || '').toLowerCase();
  return (
    cat.includes('switch') ||
    cat.includes('router') ||
    cat.includes('gateway') ||
    cat.includes('server') ||
    d.ip_address.endsWith('.1')
  );
}

function isSwitchDevice(d: MapDevice): boolean {
  return (d.category || '').toLowerCase().includes('switch');
}

function subnet24(ip: string): string {
  const parts = ip.split('.');
  return parts.length === 4 ? `${parts[0]}.${parts[1]}.${parts[2]}.0/24` : 'unknown';
}

function matchesRoleFilter(d: MapDevice, roleFilter: string): boolean {
  if (roleFilter === 'all') return true;
  if (roleFilter === 'offline') return d.status === 'offline';
  const cat = (d.category || '').toLowerCase();
  if (roleFilter === 'infra') return isInfraDevice(d);
  if (roleFilter === 'ap') return cat.includes('access point');
  if (roleFilter === 'phone') return cat.includes('phone');
  if (roleFilter === 'tv') return cat.includes('tv');
  return true;
}

export function ConnectionMap({
  devices,
  apiKey,
  revision,
  compact = false,
  onSelectDevice,
}: {
  devices: MapDevice[];
  apiKey: string;
  revision: number;
  compact?: boolean;
  onSelectDevice?: (d: MapDevice) => void;
}) {
  const [search, setSearch] = useState('');
  const [subnetFilter, setSubnetFilter] = useState('all');
  const [roleFilter, setRoleFilter] = useState('all');
  const [mode, setMode] = useState<'auto' | 'confirmed' | 'logical'>('auto');
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 20, y: 20 });
  const [nodeOffsets, setNodeOffsets] = useState<Record<string, { dx: number; dy: number }>>({});
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [groupSubnets, setGroupSubnets] = useState(false);
  const [expandedSubnets, setExpandedSubnets] = useState<Record<string, boolean>>({});
  const [chains, setChains] = useState<Array<Record<string, unknown>>>([]);
  const [l2Snap, setL2Snap] = useState<Record<string, unknown> | null>(null);
  const [mkSnap, setMkSnap] = useState<Record<string, unknown> | null>(null);

  const svgRef = useRef<SVGSVGElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const panDragRef = useRef<{ id: number; x: number; y: number; px: number; py: number } | null>(null);
  const nodeDragRef = useRef<{
    id: number;
    key: string;
    startX: number;
    startY: number;
    origDx: number;
    origDy: number;
    moved: boolean;
  } | null>(null);

  useEffect(() => {
    const c = new AbortController();
    const h: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/topology/chains', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { chains: [] })).catch(() => ({ chains: [] })),
      fetch('/api/integration-sdk/l2/latest', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { available: false })).catch(() => ({ available: false })),
      fetch('/api/integration-sdk/mikrotik/latest', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { available: false })).catch(() => ({ available: false })),
    ]).then(([chData, l2Data, mkData]) => {
      if (c.signal.aborted) return;
      setChains(chData.chains ?? []);
      setL2Snap(l2Data.available ? l2Data.snapshot : null);
      setMkSnap(mkData.available ? mkData.snapshot : null);
    });
    return () => c.abort();
  }, [apiKey, revision]);

  const availableSubnets = useMemo(() => {
    const set = new Set<string>();
    for (const d of devices) {
      const s = subnet24(d.ip_address);
      if (s !== 'unknown') set.add(s);
    }
    return [...set].sort();
  }, [devices]);

  const { nodes, edges, width, height, usingConfirmed, totalMatched, totalMatchingPool, totalEdgesPool } = useMemo(() => {
    const devByIp = new Map(devices.map((d) => [d.ip_address, d]));
    const devByMac = new Map(
      devices.filter((d) => d.mac_address).map((d) => [d.mac_address!.toLowerCase(), d]),
    );

    const confirmedEdgesRaw: Array<{ from: string; to: string; label: string; source?: string; vlan?: string; observedAt?: string; stale?: boolean }> = [];

    for (const ch of chains) {
      const src = String(ch.source_node ?? '').trim();
      const dst = String(ch.target_node ?? '').trim();
      if (src && dst && src !== dst) {
        confirmedEdgesRaw.push({
          from: src,
          to: dst,
          label: String(ch.switch_port ?? ch.source ?? 'link'),
          source: String(ch.source ?? 'topology'),
          vlan: ch.vlan_id ? String(ch.vlan_id) : undefined,
          observedAt: ch.observed_at ? String(ch.observed_at) : undefined,
          stale: Boolean(ch.stale),
        });
      }
    }

    const bindings = (l2Snap?.access_port_bindings as Array<Record<string, unknown>> | undefined) ?? [];
    for (const b of bindings) {
      const sw = String(b.switch_host ?? l2Snap?.source_host ?? '').trim();
      const target = String(b.ip_address ?? b.mac ?? '').trim();
      if (sw && target && sw !== target) {
        confirmedEdgesRaw.push({
          from: sw,
          to: target,
          label: b.vlan_id ? `${b.port} · VLAN ${b.vlan_id}` : String(b.port ?? 'FDB'),
          source: 'l2_fdb',
          vlan: b.vlan_id ? String(b.vlan_id) : undefined,
          observedAt: l2Snap?.collected_at ? String(l2Snap.collected_at) : undefined,
        });
      }
    }

    const mkHost = String(mkSnap?.source_host ?? '').trim();
    const mkArp = ((mkSnap?.sections as Record<string, unknown> | undefined)?.arp_entry as Array<Record<string, unknown>> | undefined) ?? [];
    if (mkHost) {
      for (const a of mkArp.slice(0, 60)) {
        const ip = String(a.address ?? '').trim();
        if (ip && ip !== mkHost) {
          confirmedEdgesRaw.push({
            from: mkHost,
            to: ip,
            label: String(a.interface ?? 'ARP'),
            source: 'mikrotik_arp',
            observedAt: mkSnap?.collected_at ? String(mkSnap.collected_at) : undefined,
          });
        }
      }
    }

    const hasConfirmed = confirmedEdgesRaw.length > 0;
    const useConfirmed = mode === 'confirmed' || (mode === 'auto' && hasConfirmed);

    const needle = search.trim().toLowerCase();
    const maxEndpoints = compact ? 18 : 48;

    const rawNodesMap = new Map<string, Omit<MapNode, 'x' | 'y'>>();
    const rawEdges: Array<{ from: string; to: string; label: string; confirmed: boolean }> = [];
    let poolCount = 0;

    const ensureNode = (key: string, tierHint: 0 | 1 | 2): void => {
      if (rawNodesMap.has(key)) return;
      const dev = devByIp.get(key) ?? devByMac.get(key.toLowerCase());
      const offline = dev?.status === 'offline';
      const infra = dev ? isInfraDevice(dev) : tierHint < 2;
      const role: MapNode['role'] = offline ? 'offline' : infra ? 'infra' : 'endpoint';
      const tier: 0 | 1 | 2 = dev
        ? isSwitchDevice(dev)
          ? 1
          : isInfraDevice(dev)
            ? 0
            : 2
        : tierHint;
      rawNodesMap.set(key, {
        key,
        idLabel: dev ? `[${dev.id}]` : '[ext]',
        title: dev?.display_name || dev?.hostname || key,
        subtitle: dev ? `${dev.ip_address} · ${dev.category || dev.vendor || 'Device'}` : key,
        meta: dev ? `${dev.status} · ${formatAge(dev.last_seen)}` : 'Observed peer',
        role,
        tier,
        device: dev,
      });
    };

    if (useConfirmed) {
      const filtered = confirmedEdgesRaw.filter((e) => {
        const a = devByIp.get(e.from);
        const b = devByIp.get(e.to);
        if (subnetFilter !== 'all' && subnet24(e.from) !== subnetFilter && subnet24(e.to) !== subnetFilter) {
          return false;
        }
        if (roleFilter !== 'all' && (!a || !matchesRoleFilter(a, roleFilter)) && (!b || !matchesRoleFilter(b, roleFilter))) {
          return false;
        }
        if (!needle) return true;
        return [e.from, e.to, e.label, a?.hostname, a?.display_name, b?.hostname, b?.display_name, b?.vendor, b?.category]
          .some((v) => v?.toLowerCase().includes(needle));
      });
      const seenEdge = new Set<string>();
      const uniqueFiltered = filtered.filter((e) => {
        const eid = `${e.from}->${e.to}`;
        if (seenEdge.has(eid)) return false;
        seenEdge.add(eid);
        return true;
      });
      poolCount = uniqueFiltered.length;
      for (const e of uniqueFiltered.slice(0, compact ? 28 : 80)) {
        ensureNode(e.from, 0);
        ensureNode(e.to, 2);
        rawEdges.push({ ...e, confirmed: true });
      }
    } else {
      const matching = devices.filter((d) => {
        if (subnetFilter !== 'all' && subnet24(d.ip_address) !== subnetFilter) return false;
        if (!matchesRoleFilter(d, roleFilter)) return false;
        if (!needle) return true;
        return [d.ip_address, d.hostname, d.display_name, d.vendor, d.category, d.mac_address]
          .some((v) => v?.toLowerCase().includes(needle));
      });
      poolCount = matching.length;

      const routers = matching.filter((d) => isInfraDevice(d) && !isSwitchDevice(d)).slice(0, 8);
      const switches = matching.filter((d) => isSwitchDevice(d)).slice(0, 14);
      const allEndpoints = matching.filter((d) => !isInfraDevice(d));
      const endpoints = groupSubnets ? allEndpoints : allEndpoints.slice(0, maxEndpoints);

      const coreKey = routers[0]?.ip_address ?? 'gateway-core';
      if (routers.length === 0 && (switches.length > 0 || endpoints.length > 0)) {
        rawNodesMap.set(coreKey, {
          key: coreKey,
          idLabel: '[GW]',
          title: 'Core Gateway / Network',
          subtitle: subnetFilter === 'all' ? 'Logical subnet root' : subnetFilter,
          meta: `${matching.length} matching devices`,
          role: 'infra',
          tier: 0,
        });
      }
      for (const r of routers) ensureNode(r.ip_address, 0);
      for (const sw of switches) {
        ensureNode(sw.ip_address, 1);
        rawEdges.push({ from: coreKey, to: sw.ip_address, label: subnet24(sw.ip_address), confirmed: false });
      }
      if (groupSubnets) {
        const bySub = new Map<string, typeof devices>();
        for (const ep of endpoints) {
          const s = subnet24(ep.ip_address);
          const list = bySub.get(s) ?? [];
          list.push(ep);
          bySub.set(s, list);
        }
        for (const [sub, list] of [...bySub.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
          const parentSw = switches.find((s) => subnet24(s.ip_address) === sub) ?? switches[0];
          const parentKey = parentSw?.ip_address ?? routers.find((r) => subnet24(r.ip_address) === sub)?.ip_address ?? coreKey;
          if (expandedSubnets[sub]) {
            for (const ep of list.slice(0, maxEndpoints)) {
              ensureNode(ep.ip_address, 2);
              rawEdges.push({ from: parentKey, to: ep.ip_address, label: ep.category || sub, confirmed: false });
            }
          } else {
            const groupKey = `subnet:${sub}`;
            const onlineCnt = list.filter((d) => d.status === 'online').length;
            const offlineCnt = list.filter((d) => d.status === 'offline').length;
            rawNodesMap.set(groupKey, {
              key: groupKey,
              idLabel: '[SEG]',
              title: sub,
              subtitle: `${list.length} devices (${onlineCnt} online)`,
              meta: offlineCnt > 0 ? `${offlineCnt} offline · click to expand` : 'Click to expand segment',
              role: offlineCnt > 0 ? 'offline' : 'endpoint',
              tier: 2,
            });
            rawEdges.push({ from: parentKey, to: groupKey, label: `${list.length} nodes`, confirmed: false });
          }
        }
      } else {
        for (const ep of endpoints) {
          ensureNode(ep.ip_address, 2);
          const epSub = subnet24(ep.ip_address);
          const parentSw = switches.find((s) => subnet24(s.ip_address) === epSub) ?? switches[0];
          const parentKey = parentSw?.ip_address ?? routers.find((r) => subnet24(r.ip_address) === epSub)?.ip_address ?? coreKey;
          rawEdges.push({ from: parentKey, to: ep.ip_address, label: ep.category || epSub, confirmed: false });
        }
      }
    }

    const byTier: Record<0 | 1 | 2, Array<Omit<MapNode, 'x' | 'y'>>> = { 0: [], 1: [], 2: [] };
    for (const n of rawNodesMap.values()) byTier[n.tier].push(n);

    const activeTiers = ([0, 1, 2] as const).filter((t) => byTier[t].length > 0);
    const colGap = 320;
    const rowGap = 86;
    const maxRows = Math.max(1, ...activeTiers.map((t) => byTier[t].length));
    const canvasH = Math.max(380, maxRows * rowGap + 60);
    const canvasW = Math.max(760, activeTiers.length * colGap + 80);

    const positionedNodes: MapNode[] = [];
    activeTiers.forEach((tier, colIdx) => {
      const colItems = byTier[tier];
      const totalH = colItems.length * rowGap;
      const startY = Math.max(24, (canvasH - totalH) / 2);
      colItems.forEach((item, rowIdx) => {
        const off = nodeOffsets[item.key];
        positionedNodes.push({
          ...item,
          x: 24 + colIdx * colGap + (off?.dx ?? 0),
          y: startY + rowIdx * rowGap + (off?.dy ?? 0),
        });
      });
    });

    const pairCounts = new Map<string, number>();
    const positionedEdges: MapEdge[] = rawEdges.map((e, idx) => {
      const pairKey = `${e.from}::${e.to}`;
      const lane = pairCounts.get(pairKey) ?? 0;
      pairCounts.set(pairKey, lane + 1);
      return { id: `${e.from}-${e.to}-${idx}`, ...e, lane };
    });

    return {
      nodes: positionedNodes,
      edges: positionedEdges,
      width: canvasW,
      height: canvasH,
      usingConfirmed: useConfirmed,
      totalMatched: rawNodesMap.size,
      totalMatchingPool: poolCount,
      totalEdgesPool: useConfirmed ? poolCount : positionedEdges.length,
    };
  }, [devices, chains, l2Snap, mkSnap, mode, search, subnetFilter, roleFilter, compact, nodeOffsets, groupSubnets, expandedSubnets]);

  const nodeMap = useMemo(() => new Map(nodes.map((n) => [n.key, n])), [nodes]);

  function focusNode(key: string) {
    const target = nodeMap.get(key);
    if (!target) return;
    if (key.startsWith('subnet:')) {
      const sub = key.slice('subnet:'.length);
      setExpandedSubnets((prev) => ({ ...prev, [sub]: true }));
      return;
    }
    setSelectedKey(key);
    const nextZoom = Math.max(zoom, 1.05);
    setZoom(nextZoom);
    setPan({
      x: width / 2 - (target.x + CARD_W / 2) * nextZoom,
      y: height / 2 - (target.y + CARD_H / 2) * nextZoom,
    });
    if (target.device && onSelectDevice) onSelectDevice(target.device);
  }

  function onWheel(e: WheelEvent<SVGSVGElement>) {
    const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    setZoom((z) => Math.min(2.5, Math.max(0.35, z * factor)));
  }

  function onPointerDown(e: PointerEvent<SVGSVGElement>) {
    if (e.button !== 0 || (e.target as Element).closest('[data-interactive]')) return;
    panDragRef.current = { id: e.pointerId, x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function onNodePointerDown(e: PointerEvent<SVGGElement>, key: string) {
    if (e.button !== 0) return;
    e.stopPropagation();
    const off = nodeOffsets[key] ?? { dx: 0, dy: 0 };
    nodeDragRef.current = {
      id: e.pointerId,
      key,
      startX: e.clientX,
      startY: e.clientY,
      origDx: off.dx,
      origDy: off.dy,
      moved: false,
    };
    try {
      svgRef.current?.setPointerCapture(e.pointerId);
    } catch {
      // ignore synthetic pointer capture errors
    }
  }

  function onPointerMove(e: PointerEvent<SVGSVGElement>) {
    const m = svgRef.current?.getScreenCTM();
    if (!m || !m.a) return;

    const nd = nodeDragRef.current;
    if (nd && nd.id === e.pointerId) {
      const dxScreen = e.clientX - nd.startX;
      const dyScreen = e.clientY - nd.startY;
      if (Math.hypot(dxScreen, dyScreen) > 4) {
        nd.moved = true;
      }
      if (nd.moved) {
        const dx = nd.origDx + dxScreen / (m.a * zoom);
        const dy = nd.origDy + dyScreen / (m.a * zoom);
        setNodeOffsets((prev) => ({ ...prev, [nd.key]: { dx, dy } }));
      }
      return;
    }

    const pd = panDragRef.current;
    if (pd && pd.id === e.pointerId) {
      setPan({ x: pd.px + (e.clientX - pd.x) / m.a, y: pd.py + (e.clientY - pd.y) / m.a });
    }
  }

  function onPointerUp(e: PointerEvent<SVGSVGElement>) {
    if (nodeDragRef.current?.id === e.pointerId) {
      const finished = nodeDragRef.current;
      nodeDragRef.current = null;
      if (!finished.moved) {
        const node = nodeMap.get(finished.key);
        if (node) {
          setSelectedKey(node.key);
          if (node.device && onSelectDevice) onSelectDevice(node.device);
        }
      }
    }
    if (panDragRef.current?.id === e.pointerId) {
      panDragRef.current = null;
    }
  }

  return (
    <div ref={wrapRef} className="conn-map-wrap">
      <div className="conn-map-toolbar">
        <div className="conn-map-filters" role="group" aria-label="Map filters">
        <input
          type="search"
          aria-label="Filter connection map"
          placeholder="Filter IP, name, vendor..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select aria-label="Filter map subnet" value={subnetFilter} onChange={(e) => setSubnetFilter(e.target.value)}>
          <option value="all">All subnets</option>
          {availableSubnets.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <select aria-label="Filter map role" value={roleFilter} onChange={(e) => setRoleFilter(e.target.value)}>
          <option value="all">All roles</option>
          <option value="infra">Routers / Switches / Servers</option>
          <option value="ap">Access Points</option>
          <option value="phone">IP Phones</option>
          <option value="tv">Smart TVs</option>
          <option value="offline">Offline only</option>
        </select>
        <select aria-label="Connection map mode" value={mode} onChange={(e) => setMode(e.target.value as 'auto' | 'confirmed' | 'logical')}>
          <option value="auto">Auto (Confirmed L2 / Logical)</option>
          <option value="confirmed">Confirmed L2 / Collector Links</option>
          <option value="logical">Logical Subnet &amp; Role Map</option>
        </select>
        <button
          type="button"
          aria-pressed={groupSubnets}
          onClick={() => setGroupSubnets((g) => !g)}
        >
          {groupSubnets ? 'Ungroup subnets' : 'Group subnets'}
        </button>
        {groupSubnets && (
          <button
            type="button"
            onClick={() => {
              const anyExpanded = Object.values(expandedSubnets).some(Boolean);
              if (anyExpanded) {
                setExpandedSubnets({});
              } else {
                const next: Record<string, boolean> = {};
                for (const s of availableSubnets) next[s] = true;
                setExpandedSubnets(next);
              }
            }}
          >
            {Object.values(expandedSubnets).some(Boolean) ? 'Collapse groups' : 'Expand groups'}
          </button>
        )}
        </div>
        <div className="conn-map-actions" role="group" aria-label="Map viewport controls">
        <button
          type="button"
          onClick={() => {
            if (selectedKey && nodeMap.has(selectedKey)) {
              focusNode(selectedKey);
            } else if (nodes.length > 0) {
              focusNode(nodes[0].key);
            }
          }}
        >
          Focus
        </button>
        <button type="button" className="map-zoom-button" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.35, z / 1.2))}>−</button>
        <output aria-label="Map zoom">{Math.round(zoom * 100)}%</output>
        <button type="button" className="map-zoom-button" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(2.5, z * 1.2))}>+</button>
        <button
          type="button"
          onClick={() => {
            if (nodes.length === 0) return;
            const minX = Math.min(...nodes.map((n) => n.x));
            const minY = Math.min(...nodes.map((n) => n.y));
            const maxX = Math.max(...nodes.map((n) => n.x + CARD_W));
            const maxY = Math.max(...nodes.map((n) => n.y + CARD_H));
            const bw = Math.max(100, maxX - minX + 40);
            const bh = Math.max(100, maxY - minY + 40);
            const nextZoom = Math.max(0.45, Math.min(1.3, Math.min(width / bw, height / bh)));
            setZoom(nextZoom);
            setPan({ x: 20 - minX * nextZoom, y: 18 - minY * nextZoom });
          }}
        >
          Fit
        </button>
        <button
          type="button"
          onClick={() => {
            const el = wrapRef.current;
            if (!el) return;
            if (document.fullscreenElement) {
              void document.exitFullscreen();
            } else {
              void el.requestFullscreen?.();
            }
          }}
        >
          Fullscreen
        </button>
        <button
          type="button"
          onClick={() => {
            setZoom(1);
            setPan({ x: 20, y: 20 });
            setNodeOffsets({});
          }}
        >
          Reset
        </button>
        </div>
      </div>

      <div className="conn-map-summary"><span className={`map-evidence-badge ${usingConfirmed ? 'confirmed' : 'logical'}`}>{usingConfirmed ? 'Confirmed links' : 'Logical view'}</span><p className="muted conn-map-subtitle">
        {usingConfirmed
          ? `Confirmed L2 / collector links (${edges.length} of ${totalEdgesPool} links shown${totalEdgesPool > edges.length ? ` · ${totalEdgesPool - edges.length} links hidden` : ''}, ${totalMatched} nodes)`
          : `Logical subnet & role map (showing ${totalMatched} of ${totalMatchingPool} matching devices${totalMatchingPool > totalMatched ? ` · ${totalMatchingPool - totalMatched} hidden` : ''} — filter by subnet, group segments, or run L2/MikroTik collectors)`}
      </p></div>

      {nodes.length === 0 ? (
        <p className="empty">No matching devices or links for this filter.</p>
      ) : (
        <svg
          ref={svgRef}
          className={`topology-svg ${compact ? 'conn-map-compact' : ''}`}
          viewBox={`0 0 ${width} ${height}`}
          aria-label="Device connection map"
          onWheel={onWheel}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        >
          <defs>
            <marker id="conn-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#7c93b8" />
            </marker>
            <marker id="conn-arrow-confirmed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#4ade80" />
            </marker>
          </defs>
          <g transform={`translate(${pan.x} ${pan.y}) scale(${zoom})`}>
            {(() => {
              const highlightedEdges = new Set<string>();
              if (selectedKey) {
                const queue = [selectedKey];
                const visited = new Set<string>([selectedKey]);
                while (queue.length > 0) {
                  const cur = queue.shift()!;
                  for (const e of edges) {
                    if (e.to === cur) {
                      highlightedEdges.add(e.id);
                      if (!visited.has(e.from)) {
                        visited.add(e.from);
                        queue.push(e.from);
                      }
                    } else if (e.from === selectedKey) {
                      highlightedEdges.add(e.id);
                    }
                  }
                }
              }
              return edges.map((edge) => {
                const a = nodeMap.get(edge.from);
                const b = nodeMap.get(edge.to);
                if (!a || !b) return null;
                const x1 = a.x + CARD_W;
                const y1 = a.y + CARD_H / 2;
                const x2 = b.x;
                const y2 = b.y + CARD_H / 2;
                const cpx = (x1 + x2) / 2;
                const curveOffset = (edge.lane - 0.5) * 18;
                const path = `M ${x1} ${y1} C ${cpx} ${y1 + curveOffset}, ${cpx} ${y2 - curveOffset}, ${x2} ${y2}`;
                const isRelated = highlightedEdges.has(edge.id);
                const dimmed = Boolean(selectedKey) && !isRelated;
                const showLabel = (edge.confirmed && edges.length <= 32) || isRelated;
                const midX = (x1 + x2) / 2;
                const midY = (y1 + y2) / 2 + (edge.lane - 0.5) * 14;
                const labelText = edge.label ? edge.label.slice(0, 22) : '';
                return (
                  <g key={edge.id} style={dimmed ? { opacity: 0.25 } : undefined}>
                    <title>{`${a.title} → ${b.title} (${edge.label})`}</title>
                    <path
                      d={path}
                      fill="none"
                      stroke={edge.stale ? '#f59e0baa' : edge.confirmed ? '#4ade80aa' : isRelated ? '#93c5fdcc' : '#64748b88'}
                      strokeWidth={isRelated ? 2.4 : edge.confirmed ? 2 : 1.4}
                      strokeDasharray={edge.confirmed && !edge.stale ? undefined : '5 4'}
                      markerEnd={edge.confirmed ? 'url(#conn-arrow-confirmed)' : 'url(#conn-arrow)'}
                    />
                    {showLabel && labelText && (
                      <>
                        <rect
                          x={midX - Math.min(72, labelText.length * 3.4 + 8)}
                          y={midY - 14}
                          width={Math.min(144, labelText.length * 6.8 + 16)}
                          height={15}
                          rx={4}
                          fill="#09090be6"
                          stroke="#ffffff1a"
                        />
                        <text x={midX} y={midY - 3} textAnchor="middle" className="conn-edge-label">
                          {labelText}
                        </text>
                      </>
                    )}
                  </g>
                );
              });
            })()}
            {nodes.map((node) => {
              const isSelected = selectedKey === node.key;
              const palette =
                node.role === 'infra'
                  ? { fill: '#172e21', stroke: '#4ade80' }
                  : node.role === 'offline'
                    ? { fill: '#33171a', stroke: '#f87171' }
                    : { fill: '#16293f', stroke: '#60a5fa' };
              return (
                <g
                  key={node.key}
                  data-interactive="true"
                  role="button"
                  tabIndex={0}
                  transform={`translate(${node.x} ${node.y})`}
                  aria-label={`${node.title} ${node.subtitle} ${node.meta}`}
                  aria-pressed={isSelected}
                  onPointerDown={(e) => onNodePointerDown(e, node.key)}
                  onClick={() => {
                    if (nodeDragRef.current?.moved) return;
                    if (node.key.startsWith('subnet:')) {
                      const sub = node.key.slice('subnet:'.length);
                      setExpandedSubnets((prev) => ({ ...prev, [sub]: true }));
                      return;
                    }
                    setSelectedKey(node.key);
                    if (node.device && onSelectDevice) onSelectDevice(node.device);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setSelectedKey(node.key);
                      if (node.device && onSelectDevice) onSelectDevice(node.device);
                    }
                  }}
                >
                  <title>{`${node.title}\n${node.subtitle}\n${node.meta}`}</title>
                  <rect
                    width={CARD_W}
                    height={CARD_H}
                    rx={10}
                    fill={palette.fill}
                    stroke={isSelected ? '#ffffff' : palette.stroke}
                    strokeWidth={isSelected ? 2.5 : 1.5}
                  />
                  <text x={10} y={20} className="conn-card-title">
                    {`${node.idLabel} ${node.title}`.slice(0, 27)}
                  </text>
                  <text x={10} y={38} className="conn-card-sub">
                    {node.subtitle.slice(0, 32)}
                  </text>
                  <text x={10} y={54} className="conn-card-meta">
                    {node.meta.slice(0, 32)}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>
      )}

      <div className="topology-legend">
        <span><i style={{ background: '#4ade80' }} />Router / Switch / Server</span>
        <span><i style={{ background: '#60a5fa' }} />AP / Phone / TV / Endpoint</span>
        <span><i className="map-link-confirmed" />Confirmed link</span>
        <span><i className="map-link-inferred" />Inferred link</span>
        <span><i style={{ background: '#f59e0b' }} />Stale link</span>
        <span><i style={{ background: '#f87171' }} />Offline</span>
      </div>

      {selectedKey && nodeMap.has(selectedKey) && (
        <div className="panel" style={{ padding: 14 }}>
          {(() => {
            const sel = nodeMap.get(selectedKey)!;
            const relEdges = edges.filter((e) => e.from === selectedKey || e.to === selectedKey);
            return (
              <>
                <div className="panel-head">
                  <div>
                    <strong>{sel.title}</strong>
                    <small>{sel.subtitle} · {sel.meta}</small>
                  </div>
                  <button type="button" onClick={() => setSelectedKey(null)}>
                    Clear focus
                  </button>
                </div>
                {relEdges.length > 0 && (
                  <div style={{ display: 'grid', gap: 6, marginTop: 10 }}>
                    {relEdges.slice(0, 8).map((e) => {
                      const peerKey = e.from === selectedKey ? e.to : e.from;
                      return (
                        <div key={e.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                          <small>
                            {e.from} → {e.to} · {e.label}
                            {e.vlan ? ` · VLAN ${e.vlan}` : ''} ·{' '}
                            {e.confirmed ? (e.stale ? 'Confirmed (stale)' : 'Confirmed') : 'Inferred'}
                            {e.source ? ` · ${e.source}` : ''}
                          </small>
                          {nodeMap.has(peerKey) && (
                            <button type="button" className="btn-compact" onClick={() => focusNode(peerKey)}>
                              Focus {peerKey}
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            );
          })()}
        </div>
      )}
    </div>
  );
}
