import React, { useEffect, useState } from 'react';
import { CheckCircle2, Play, Plus, RefreshCw, Router, ShieldAlert } from 'lucide-react';

type SdkConnection = {
  id: number;
  name: string;
  vendor: string;
  host: string;
  port: number | null;
  protocol: string;
  enabled: boolean;
  has_credentials: boolean;
  config: Record<string, unknown>;
  capabilities: string[];
  freshness: string;
  last_validated_at: string | null;
  last_collected_at: string | null;
  last_error: string | null;
};

type AgentOption = { id: number; name: string; status: string };
type CollectionRun = {
  id: number;
  status: string;
  observations_count: number;
  structured_error: { code?: string; message?: string } | null;
  started_at: string | null;
  completed_at: string | null;
};

type MikroTikSnapshot = {
  source_host: string;
  collected_at: string;
  counts: Record<string, number>;
  sections: Record<string, Array<Record<string, unknown>>>;
  correlation?: { matched_devices: number; created_devices: number; ip_changes: number };
  vlans?: { configured: string[]; observed: string[] };
  segmentation_findings?: Array<{ kind: string; severity: string; confidence: string; message: string }>;
};

export function MikroTikPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [connections, setConnections] = useState<SdkConnection[]>([]);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const [snapshot, setSnapshot] = useState<MikroTikSnapshot | null>(null);
  const [runs, setRuns] = useState<CollectionRun[]>([]);
  const [selectedConnId, setSelectedConnId] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<'dhcp_lease' | 'arp_entry' | 'interface' | 'vlan' | 'bridge_host' | 'hotspot_active'>('dhcp_lease');
  const [showAdd, setShowAdd] = useState(false);
  const [localRev, setLocalRev] = useState(0);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const [name, setName] = useState('');
  const [host, setHost] = useState('192.168.1.1');
  const [transport, setTransport] = useState<'ssh' | 'rest_api'>('ssh');
  const [port, setPort] = useState(22);
  const [agentId, setAgentId] = useState('');
  const [credRef, setCredRef] = useState('');
  const [hostKeySha, setHostKeySha] = useState('');
  const [tlsVerify, setTlsVerify] = useState(true);

  useEffect(() => {
    const c = new AbortController();
    const headers: HeadersInit = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/integration-sdk/connections', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : { connections: [] },
      ),
      fetch('/api/agents', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : { agents: [] },
      ),
      fetch('/api/integration-sdk/mikrotik/latest', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : { available: false, snapshot: null },
      ),
    ])
      .then(([connRes, agRes, snapRes]) => {
        if (c.signal.aborted) return;
        const list = ((connRes.connections ?? []) as SdkConnection[]).filter((x) => x.vendor === 'mikrotik');
        setConnections(list);
        const agList = (agRes.agents ?? []) as AgentOption[];
        setAgents(agList);
        if (!agentId && agList.length > 0) setAgentId(String(agList[0].id));
        if (!selectedConnId && list.length > 0) setSelectedConnId(list[0].id);
        setSnapshot((snapRes.snapshot as MikroTikSnapshot | null) ?? null);
      })
      .catch((e) => {
        if (!c.signal.aborted) setErr(e instanceof Error ? e.message : 'Failed to load MikroTik SDK');
      });
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  useEffect(() => {
    if (!selectedConnId) {
      setRuns([]);
      return;
    }
    const c = new AbortController();
    const headers: HeadersInit = apiKey ? { 'X-API-Key': apiKey } : {};
    fetch(`/api/integration-sdk/connections/${selectedConnId}/runs?limit=10`, {
      signal: c.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : { runs: [] }))
      .then((d) => {
        if (!c.signal.aborted) setRuns((d.runs ?? []) as CollectionRun[]);
      })
      .catch(() => undefined);
    return () => c.abort();
  }, [selectedConnId, apiKey, localRev]);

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
          vendor: 'mikrotik',
          host: host.trim(),
          port,
          protocol: transport,
          config: {
            transport,
            agent_id: agentId ? Number(agentId) : null,
            credential_ref: credRef.trim() || null,
            ssh_host_key_sha256: hostKeySha.trim() || null,
            tls_verify: tlsVerify,
          },
        }),
      });
      if (!resp.ok) {
        const b = await resp.json().catch(() => ({}));
        throw new Error(b.detail || `Failed to create connection (${resp.status})`);
      }
      setName('');
      setShowAdd(false);
      setMsg('MikroTik read-only connection saved.');
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to add MikroTik connection');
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
      setMsg(d.valid ? 'Connection configuration valid.' : `Validation note: ${d.error?.message ?? 'Invalid'}`);
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Validation failed');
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
          ? `Queued collector job on agent #${assignedAgent}.`
          : `Collection ${d.run?.status}: ${d.run?.observations_count ?? 0} observations.`,
      );
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Collection failed');
    }
  }

  const activeRows = snapshot?.sections?.[activeTab] ?? [];

  return (
    <section className="panel workspace-table">
      <div className="panel-head">
        <div>
          <h2>
            <Router size={18} /> MikroTik Live Integration (Read-Only)
          </h2>
          <p>RouterOS v7 SSH / REST API collection, device correlation, and HotSpot/VLAN visibility.</p>
        </div>
        <div className="actions">
          <button type="button" onClick={() => setShowAdd((v) => !v)}>
            <Plus size={15} /> {showAdd ? 'Close' : 'Add MikroTik connection'}
          </button>
          <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      {err && <p role="alert" className="notice">{err}</p>}
      {msg && <p role="status" className="panel">{msg}</p>}

      {showAdd && (
        <form className="settings" onSubmit={(e) => void handleAdd(e)}>
          <label>
            Connection name
            <input required placeholder="Core CCR2004" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Host
            <input required value={host} onChange={(e) => setHost(e.target.value)} />
          </label>
          <label>
            Transport
            <select
              value={transport}
              onChange={(e) => {
                const t = e.target.value as 'ssh' | 'rest_api';
                setTransport(t);
                setPort(t === 'ssh' ? 22 : 443);
              }}
            >
              <option value="ssh">SSH (Read-only)</option>
              <option value="rest_api">RouterOS REST API (HTTPS)</option>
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
            Credential reference (stored on agent)
            <input placeholder="mikrotik_ro" value={credRef} onChange={(e) => setCredRef(e.target.value)} />
          </label>
          {transport === 'ssh' ? (
            <label>
              Pinned SSH Host Key SHA-256
              <input placeholder="sha256:..." value={hostKeySha} onChange={(e) => setHostKeySha(e.target.value)} />
            </label>
          ) : (
            <label className="consent">
              <input type="checkbox" checked={tlsVerify} onChange={(e) => setTlsVerify(e.target.checked)} />
              Verify TLS certificate
            </label>
          )}
          <div className="actions">
            <button type="submit">Save MikroTik connection</button>
          </div>
        </form>
      )}

      {connections.length === 0 ? (
        <p className="empty">No MikroTik SDK connections configured yet.</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Endpoint</th>
                <th>Freshness</th>
                <th>Capabilities</th>
                <th>Last Collected</th>
                <th>Error</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {connections.map((c) => (
                <tr key={c.id} onClick={() => setSelectedConnId(c.id)}>
                  <td>{c.name}</td>
                  <td>
                    {c.host}:{c.port ?? (c.protocol === 'rest_api' ? 443 : 22)} ({c.protocol})
                  </td>
                  <td>{c.freshness}</td>
                  <td>{c.capabilities.slice(0, 4).join(', ')}</td>
                  <td>{c.last_collected_at ? new Date(c.last_collected_at).toLocaleString() : 'Never'}</td>
                  <td>{c.last_error ?? '-'}</td>
                  <td className="actions">
                    <button type="button" onClick={() => void handleValidate(c.id)}>
                      <CheckCircle2 size={14} /> Test Connection
                    </button>
                    <button type="button" onClick={() => void handleCollectNow(c)}>
                      <Play size={14} /> Collect Now
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {runs.length > 0 && (
        <div className="audit-entry">
          <strong>Recent Collection History</strong>
          {runs.slice(0, 5).map((r) => (
            <small key={r.id}>
              Run #{r.id} · {r.status} · {r.observations_count} observations ·{' '}
              {r.structured_error?.message ?? 'OK'}
            </small>
          ))}
        </div>
      )}

      {snapshot && (
        <div className="workspace-table">
          <h3>
            Latest MikroTik Inventory ({snapshot.source_host} · {new Date(snapshot.collected_at).toLocaleString()})
          </h3>
          {snapshot.correlation && (
            <p className="muted">
              Correlation: {snapshot.correlation.matched_devices} matched, {snapshot.correlation.created_devices} created,{' '}
              {snapshot.correlation.ip_changes} IP changes.
            </p>
          )}
          <div className="actions">
            {(
              [
                ['dhcp_lease', 'DHCP Leases'],
                ['arp_entry', 'ARP'],
                ['interface', 'Interfaces'],
                ['vlan', 'VLANs'],
                ['bridge_host', 'Bridge Hosts'],
                ['hotspot_active', 'HotSpot'],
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
                    {Object.keys(activeRows[0]).slice(0, 6).map((col) => (
                      <th key={col}>{col}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {activeRows.slice(0, 25).map((row, idx) => (
                    <tr key={idx}>
                      {Object.keys(activeRows[0])
                        .slice(0, 6)
                        .map((col) => (
                          <td key={col}>{String(row[col] ?? '-')}</td>
                        ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {snapshot.segmentation_findings && snapshot.segmentation_findings.length > 0 && (
            <div className="audit-entry">
              <strong>
                <ShieldAlert size={14} /> MikroTik Segmentation Findings ({snapshot.segmentation_findings.length})
              </strong>
              {snapshot.segmentation_findings.map((f, idx) => (
                <small key={idx}>
                  [{f.severity}/{f.confidence}] {f.kind}: {f.message}
                </small>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
