import React, { useEffect, useState } from 'react';
import { CheckCircle2, Network, Play, Plus, RefreshCw } from 'lucide-react';

type SdkConnection = {
  id: number;
  name: string;
  vendor: string;
  host: string;
  port: number | null;
  protocol: string;
  freshness: string;
  capabilities: string[];
  config: Record<string, unknown>;
  last_collected_at: string | null;
  last_error: string | null;
};

type AgentOption = { id: number; name: string; status: string };

type L2Snapshot = {
  source_vendor: string;
  source_host: string;
  collected_at: string;
  counts: Record<string, number>;
  sections: Record<string, Array<Record<string, unknown>>>;
  correlation?: {
    unique_macs: number;
    matched_devices: number;
    access_port_bindings: number;
    uplink_ports: number;
  };
  uplink_ports?: string[];
  findings?: Array<{ kind: string; severity: string; message: string }>;
};

const L2_VENDORS = new Set(['origo', 'snmp', 'lldp', 'fdb']);

export function SwitchCollectorsPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [connections, setConnections] = useState<SdkConnection[]>([]);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const [snapshot, setSnapshot] = useState<L2Snapshot | null>(null);
  const [activeTab, setActiveTab] = useState<'fdb_entry' | 'lldp_neighbor' | 'interface' | 'vlan' | 'poe_port'>('fdb_entry');
  const [showAdd, setShowAdd] = useState(false);
  const [localRev, setLocalRev] = useState(0);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const [name, setName] = useState('');
  const [vendor, setVendor] = useState<'origo' | 'snmp' | 'lldp' | 'fdb'>('origo');
  const [host, setHost] = useState('192.168.4.90');
  const [transport, setTransport] = useState<'snmp' | 'ssh'>('snmp');
  const [port, setPort] = useState(161);
  const [agentId, setAgentId] = useState('');
  const [credRef, setCredRef] = useState('');
  const [hostKeySha, setHostKeySha] = useState('');

  useEffect(() => {
    const c = new AbortController();
    const h: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/integration-sdk/connections', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { connections: [] })),
      fetch('/api/agents', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { agents: [] })),
      fetch('/api/integration-sdk/l2/latest', { headers: h, signal: c.signal }).then((r) => (r.ok ? r.json() : { available: false })),
    ])
      .then(([connData, agentData, l2Data]) => {
        if (c.signal.aborted) return;
        const l2Conns = ((connData.connections ?? []) as SdkConnection[]).filter((x) => L2_VENDORS.has(x.vendor));
        setConnections(l2Conns);
        setAgents(agentData.agents ?? []);
        setSnapshot(l2Data.available ? l2Data.snapshot : null);
      })
      .catch(() => {});
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    setErr('');
    setMsg('');
    try {
      const resp = await fetch('/api/integration-sdk/connections', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({
          name: name.trim(),
          vendor,
          host: host.trim(),
          port,
          protocol: transport,
          config: {
            transport,
            agent_id: agentId ? Number(agentId) : null,
            credential_ref: credRef.trim() || null,
            ssh_host_key_sha256: transport === 'ssh' && hostKeySha.trim() ? hostKeySha.trim() : null,
          },
        }),
      });
      const d = await resp.json();
      if (!resp.ok) throw new Error(d.detail || `Failed (${resp.status})`);
      setName('');
      setShowAdd(false);
      setMsg('L2 / Switch collector connection saved.');
      setLocalRev((n) => n + 1);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Failed to save L2 connection');
    }
  }

  async function handleValidate(connId: number) {
    setErr('');
    setMsg('');
    try {
      const resp = await fetch(`/api/integration-sdk/connections/${connId}/validate`, {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      const d = await resp.json();
      if (!resp.ok) throw new Error(d.detail || `Validation failed (${resp.status})`);
      setMsg(d.valid ? 'L2 connection configuration valid.' : `Validation note: ${d.error?.message ?? 'Invalid'}`);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Validation failed');
    }
  }

  async function handleCollectNow(conn: SdkConnection) {
    setErr('');
    setMsg('');
    const assignedAgent = typeof conn.config?.agent_id === 'number' ? conn.config.agent_id : null;
    try {
      const resp = await fetch(`/api/integration-sdk/connections/${conn.id}/collect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({ agent_id: assignedAgent }),
      });
      const d = await resp.json();
      if (!resp.ok) throw new Error(d.detail || `Collection failed (${resp.status})`);
      setMsg(
        assignedAgent
          ? `Queued L2 collector job on agent #${assignedAgent}.`
          : `Collection ${d.run?.status}: ${d.run?.observations_count ?? 0} observations.`,
      );
      setLocalRev((n) => n + 1);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Collection failed');
    }
  }

  const activeRows = snapshot?.sections?.[activeTab] ?? [];

  return (
    <section className="panel workspace-table">
      <div className="panel-head">
        <div>
          <h2>
            <Network size={18} /> Switch &amp; L2 Collectors (ORIGO, SNMP, LLDP, FDB)
          </h2>
          <p>Read-only MAC forwarding tables (FDB), LLDP neighbors, VLANs, and PoE port telemetry.</p>
        </div>
        <div className="actions">
          <button type="button" onClick={() => setShowAdd((v) => !v)}>
            <Plus size={15} /> {showAdd ? 'Close' : 'Add L2 collector'}
          </button>
          <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
            <RefreshCw size={15} /> Refresh L2
          </button>
        </div>
      </div>

      {err && <p role="alert" className="notice">{err}</p>}
      {msg && <p role="status" className="panel">{msg}</p>}

      {showAdd && (
        <form className="settings" onSubmit={(e) => void handleAdd(e)}>
          <label>
            Collector name
            <input required placeholder="ORIGO Switch 01" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Collector type
            <select
              value={vendor}
              onChange={(e) => {
                const v = e.target.value as 'origo' | 'snmp' | 'lldp' | 'fdb';
                setVendor(v);
                if (v !== 'origo') {
                  setTransport('snmp');
                  setPort(161);
                }
              }}
            >
              <option value="origo">ORIGO OS3152</option>
              <option value="snmp">SNMP (v2c / v3)</option>
              <option value="lldp">LLDP Neighbors</option>
              <option value="fdb">FDB (MAC Table)</option>
            </select>
          </label>
          <label>
            Switch IP / Host
            <input required value={host} onChange={(e) => setHost(e.target.value)} />
          </label>
          <label>
            Transport
            <select
              value={transport}
              onChange={(e) => {
                const t = e.target.value as 'snmp' | 'ssh';
                setTransport(t);
                setPort(t === 'ssh' ? 22 : 161);
              }}
            >
              <option value="snmp">SNMP (Read-only)</option>
              {vendor === 'origo' && <option value="ssh">SSH (Read-only)</option>}
            </select>
          </label>
          <label>
            Port
            <input type="number" min={1} max={65535} value={port} onChange={(e) => setPort(Number(e.target.value))} />
          </label>
          <label>
            Agent assignment
            <select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              <option value="">Direct backend</option>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.status})
                </option>
              ))}
            </select>
          </label>
          <label>
            Credential reference (on agent)
            <input placeholder="origo_snmp_ro" value={credRef} onChange={(e) => setCredRef(e.target.value)} />
          </label>
          {transport === 'ssh' && (
            <label>
              Pinned SSH Host Key SHA-256
              <input placeholder="SHA256:..." value={hostKeySha} onChange={(e) => setHostKeySha(e.target.value)} />
            </label>
          )}
          <div className="actions">
            <button type="submit">Save L2 collector</button>
          </div>
        </form>
      )}

      {connections.length === 0 ? (
        <p className="empty">No ORIGO / SNMP / LLDP / FDB collectors configured yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Type</th>
                <th>Endpoint</th>
                <th>Freshness</th>
                <th>Last Collected</th>
                <th>Error</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {connections.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  <td>{c.vendor.toUpperCase()}</td>
                  <td>{c.host}:{c.port ?? 161} ({c.protocol})</td>
                  <td>{c.freshness}</td>
                  <td>{c.last_collected_at ? new Date(c.last_collected_at).toLocaleString() : 'Never'}</td>
                  <td>{c.last_error ?? '-'}</td>
                  <td className="actions">
                    <button type="button" onClick={() => void handleValidate(c.id)}>
                      <CheckCircle2 size={14} /> Test L2
                    </button>
                    <button type="button" onClick={() => void handleCollectNow(c)}>
                      <Play size={14} /> Collect L2
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {snapshot && (
        <div className="workspace-table">
          <h3>
            Latest L2 Snapshot ({snapshot.source_vendor.toUpperCase()} · {snapshot.source_host})
          </h3>
          {snapshot.correlation && (
            <p className="muted">
              MACs: {snapshot.correlation.unique_macs} · Matched devices: {snapshot.correlation.matched_devices} ·
              Access port bindings: {snapshot.correlation.access_port_bindings} · Uplink ports: {snapshot.correlation.uplink_ports}
            </p>
          )}
          <div className="actions">
            {(
              [
                ['fdb_entry', 'FDB MAC Table'],
                ['lldp_neighbor', 'LLDP Neighbors'],
                ['interface', 'Interfaces'],
                ['vlan', 'VLANs'],
                ['poe_port', 'PoE Ports'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={activeTab === key ? 'active' : ''}
                onClick={() => setActiveTab(key)}
              >
                {label} ({snapshot.counts?.[key] ?? 0})
              </button>
            ))}
          </div>
          {activeRows.length === 0 ? (
            <p className="empty">No records in {activeTab}.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    {Object.keys(activeRows[0]).slice(0, 5).map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {activeRows.slice(0, 50).map((row, idx) => (
                    <tr key={idx}>
                      {Object.keys(activeRows[0]).slice(0, 5).map((col) => (
                        <td key={col}>{String(row[col] ?? '-')}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {snapshot.findings && snapshot.findings.length > 0 && (
            <div className="audit-entry">
              <strong>L2 Findings</strong>
              {snapshot.findings.map((f, idx) => (
                <small key={idx}>
                  [{f.severity}] {f.kind}: {f.message}
                </small>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
