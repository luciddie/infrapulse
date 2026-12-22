import React, { useEffect, useState } from 'react';
import { Activity, KeyRound, Play, Plus, RefreshCw, ShieldCheck, Stethoscope, Trash2 } from 'lucide-react';

type SdkConnection = {
  id: number;
  name: string;
  vendor: 'mikrotik' | 'origo' | 'cudy' | 'snmp' | 'lldp' | 'fdb' | 'generic';
  host: string;
  port: number | null;
  protocol: string;
  enabled: boolean;
  has_credentials: boolean;
  capabilities: string[];
  freshness_ttl_seconds: number;
  freshness: 'fresh' | 'stale' | 'unknown';
  schedule_interval_seconds: number | null;
  next_run_at: string | null;
  mock_mode: boolean;
  last_validated_at: string | null;
  last_collected_at: string | null;
  last_error: string | null;
};

type SdkRun = {
  id: number;
  connection_id: number;
  status: string;
  observations_count: number;
  structured_error: { message?: string } | null;
  started_at: string | null;
  completed_at: string | null;
};

type DiagnoseResult = {
  connection_id: number;
  vendor: string;
  mock_mode: boolean;
  healthy: boolean;
  checks: Array<{ check: string; ok: boolean; detail: string }>;
  recommendations: string[];
};

export function IntegrationCenterPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [connections, setConnections] = useState<SdkConnection[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [runs, setRuns] = useState<SdkRun[]>([]);
  const [diag, setDiag] = useState<DiagnoseResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [tick, setTick] = useState(0);
  const [connectionState, setConnectionState] = useState<'loading'|'ready'|'error'>('loading');
  const [runState, setRunState] = useState<'loading'|'ready'|'error'>('loading');
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');

  const [name, setName] = useState('');
  const [vendor, setVendor] = useState<'mikrotik' | 'origo' | 'cudy'>('mikrotik');
  const [host, setHost] = useState('192.0.2.1');
  const [scheduleSec, setScheduleSec] = useState('300');
  const [mockMode, setMockMode] = useState(true);
  const [username, setUsername] = useState('');
  const [secret, setSecret] = useState('');

  const [rotateId, setRotateId] = useState<number | null>(null);
  const [rotateSecret, setRotateSecret] = useState('');

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const c = new AbortController();
    setConnectionState('loading');
    fetch('/api/integration-sdk/connections', { signal: c.signal, headers, cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (!c.signal.aborted && res && Array.isArray(res.connections)) {
          setConnections(res.connections);
          setConnectionState('ready');
        } else if (!c.signal.aborted) { setConnections([]); setConnectionState('error'); }
      })
      .catch(() => { if (!c.signal.aborted) { setConnections([]); setConnectionState('error'); } });
    return () => c.abort();
  }, [apiKey, revision, tick]);

  useEffect(() => {
    if (!selectedId) {
      setRuns([]);
      return;
    }
    const c = new AbortController();
    setRuns([]);
    setRunState('loading');
    fetch(`/api/integration-sdk/connections/${selectedId}/runs?limit=15`, {
      signal: c.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (!c.signal.aborted && res && Array.isArray(res.runs)) {
          setRuns(res.runs);
          setRunState('ready');
        } else if (!c.signal.aborted) setRunState('error');
      })
      .catch(() => { if (!c.signal.aborted) setRunState('error'); });
    return () => c.abort();
  }, [selectedId, apiKey, tick]);

  async function createConnection(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !name.trim() || !host.trim()) return;
    setBusy(true);
    setMsg('');
    try {
      const creds = username.trim() || secret.trim() ? { username: username.trim(), password: secret } : undefined;
      const r = await fetch('/api/integration-sdk/connections', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({
          name: name.trim(),
          vendor,
          host: host.trim(),
          mock_mode: mockMode,
          schedule_interval_seconds: scheduleSec ? Number(scheduleSec) : null,
          credentials: creds,
        }),
      });
      if (!r.ok) {
        const b = await r.json().catch(() => ({}));
        throw new Error(b.detail || `Create failed (${r.status})`);
      }
      setName('');
      setSecret('');
      setMsg('Integration connection created.');
      setTick((n) => n + 1);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Failed to create connection');
    } finally {
      setBusy(false);
    }
  }

  async function runAction(id: number, action: 'validate' | 'collect' | 'diagnose') {
    setBusy(true);
    setMsg('');
    setSelectedId(id);
    try {
      const r = await fetch(`/api/integration-sdk/connections/${id}/${action}`, {
        method: 'POST',
        headers: action === 'collect' ? { 'Content-Type': 'application/json', ...headers } : headers,
        body: action === 'collect' ? JSON.stringify({}) : undefined,
      });
      if (!r.ok) {
        const b = await r.json().catch(() => ({}));
        throw new Error(b.detail || `${action} failed (${r.status})`);
      }
      const res = await r.json();
      if (action === 'diagnose') {
        setDiag(res as DiagnoseResult);
      } else if (action === 'collect') {
        setMsg(`Collection ${res.run?.status ?? 'done'}: ${res.run?.observations_count ?? 0} observations.`);
      } else {
        setMsg(res.valid ? 'Validation succeeded.' : `Validation failed: ${res.error?.message ?? 'unknown'}`);
      }
      setTick((n) => n + 1);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : `${action} failed`);
    } finally {
      setBusy(false);
    }
  }

  async function updateConnection(id: number, method: 'PATCH' | 'DELETE', body?: object): Promise<boolean> {
    if (busy) return false;
    setBusy(true);
    setMsg('');
    try {
      const response = await fetch(`/api/integration-sdk/connections/${id}`, {
        method, headers: body ? { 'Content-Type': 'application/json', ...headers } : headers,
        body: body ? JSON.stringify(body) : undefined,
      });
      if (!response.ok) throw new Error(`Connection update failed (${response.status})`);
      setTick(n => n + 1);
      return true;
    } catch (error) {
      setMsg(error instanceof Error ? error.message : 'Connection update failed');
      return false;
    } finally { setBusy(false); }
  }

  async function toggleEnabled(c: SdkConnection) {
    if (await updateConnection(c.id, 'PATCH', { enabled: !c.enabled })) setMsg(c.enabled ? 'Connection disabled.' : 'Connection enabled.');
  }

  async function saveRotatedCredentials(id: number) {
    if (!rotateSecret.trim()) return;
    if (await updateConnection(id, 'PATCH', { credentials: { password: rotateSecret } })) {
      setRotateId(null);
      setRotateSecret('');
      setMsg('Encrypted credentials updated.');
    }
  }

  async function removeConnection(id: number) {
    if (await updateConnection(id, 'DELETE')) {
      if (selectedId === id) setSelectedId(null);
      if (diag?.connection_id === id) setDiag(null);
      if (rotateId === id) { setRotateId(null); setRotateSecret(''); }
      setMsg('Connection removed.');
    }
  }

  const visibleConnections = connections.filter(c => {
    const matchesText = `${c.name} ${c.host} ${c.vendor}`.toLowerCase().includes(query.trim().toLowerCase());
    const matchesFilter = filter === 'all' || (filter === 'mock' && c.mock_mode) || (filter === 'fresh' && c.freshness === 'fresh' && c.enabled && !c.last_error) || (filter === 'issues' && (!!c.last_error || c.freshness === 'stale')) || (filter === 'disabled' && !c.enabled);
    return matchesText && matchesFilter;
  });
  const stats = [{key:'all',label:'Connections',count:connections.length},{key:'fresh',label:'Fresh & enabled',count:connections.filter(c=>c.freshness==='fresh'&&c.enabled&&!c.last_error).length},{key:'issues',label:'Stale / error',count:connections.filter(c=>!!c.last_error||c.freshness==='stale').length},{key:'mock',label:'Mock mode',count:connections.filter(c=>c.mock_mode).length}];
  return (
    <section className="panel workspace-table integration-workspace" style={{ marginBottom: 16 }} aria-label="Integration Center">
      <div className="panel-head">
        <div>
          <h2>Integration Center</h2>
          <p>Unified collector schedule, capabilities, freshness, diagnostics &amp; synthetic mock mode</p>
        </div>
        <button type="button" onClick={() => setTick((n) => n + 1)}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      <div className="integration-kpis" aria-label="Integration summary">{stats.map(stat=><button type="button" className={`integration-kpi ${filter===stat.key ? 'active' : ''}`} aria-pressed={filter===stat.key} key={stat.key} onClick={()=>setFilter(stat.key)}><small>{stat.label}</small><strong>{connectionState==='ready'?stat.count:'—'}</strong></button>)}</div>
      <details className="integration-create" open><summary>Add collector connection</summary><form onSubmit={createConnection} className="monitoring-fields-grid intelligence-filter-grid">
        <label>
          Connection Name
          <input required placeholder="Lab MikroTik Mock" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          Vendor
          <select value={vendor} onChange={(e) => setVendor(e.target.value as 'mikrotik' | 'origo' | 'cudy')}>
            <option value="mikrotik">MikroTik</option>
            <option value="origo">ORIGO</option>
            <option value="cudy">Cudy</option>
          </select>
        </label>
        <label>
          Host (IP/CIDR)
          <input required value={host} onChange={(e) => setHost(e.target.value)} />
        </label>
        <label>
          Schedule (seconds)
          <input type="number" min={60} max={86400} value={scheduleSec} onChange={(e) => setScheduleSec(e.target.value)} />
        </label>
        <label>
          Username (write-only)
          <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="readonly-user" />
        </label>
        <label>
          Secret / Password (write-only)
          <input type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
        </label>
        <label className="consent" style={{ flexDirection: 'row', alignItems: 'center', gap: 8, alignSelf: 'end', paddingBottom: 10 }}>
          <input type="checkbox" style={{ width: 'auto' }} checked={mockMode} onChange={(e) => setMockMode(e.target.checked)} />
          <span>Mock mode (RFC 5737 synthetic)</span>
        </label>
        <div style={{ display: 'flex', alignItems: 'flex-end' }}>
          <button type="submit" disabled={busy || !name.trim()}>
            <Plus size={15} /> Add connection
          </button>
        </div>
      </form></details>

      {msg && (
        <p role="status" className="muted" style={{ marginTop: 10 }}>
          {msg}
        </p>
      )}

      <div className="integration-filter"><label>Search connections<input aria-label="Search connections" placeholder="Name, host, vendor…" value={query} onChange={event=>setQuery(event.target.value)}/></label><label>Connection state<select aria-label="Filter connections" value={filter} onChange={event=>setFilter(event.target.value)}><option value="all">All connections</option><option value="fresh">Fresh &amp; enabled</option><option value="issues">Stale / error</option><option value="mock">Mock mode</option><option value="disabled">Disabled</option></select></label></div>
      <div className="table-scroll" style={{ marginTop: 14 }}>
        <table>
          <thead>
            <tr>
              <th>Connection</th>
              <th>Capabilities</th>
              <th>Schedule &amp; Freshness</th>
              <th>Status / Error</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {visibleConnections.length === 0 ? (
              <tr>
                <td colSpan={5}>{connectionState==='loading'?'Loading connections…':connectionState==='error'?'Integration connections unavailable.':connections.length?'No matching connections.':'No integration connections configured.'}</td>
              </tr>
            ) : (
              visibleConnections.map((c) => (
                <tr key={c.id}>
                  <td>
                    <strong>{c.name}</strong>
                    <small>
                      {c.vendor} · {c.host} {c.mock_mode ? '· MOCK' : ''} ·{' '}
                      {c.has_credentials ? 'Encrypted creds' : 'No creds'}
                    </small>
                  </td>
                  <td>
                    <small>{c.capabilities.length > 0 ? c.capabilities.join(', ') : 'Default'}</small>
                  </td>
                  <td>
                    <small>
                      Interval: {c.schedule_interval_seconds ? `${c.schedule_interval_seconds}s` : 'Manual'}
                    </small>
                    <small>
                      Freshness: <span className={`status-pill ${c.freshness==='fresh'?'online':c.freshness==='stale'?'severity-warning':'unknown'}`}>{c.freshness}</span>
                    </small>
                    <small>Last collection: {c.last_collected_at ? new Date(c.last_collected_at).toLocaleString() : 'Never'}</small>
                    <small>Next run: {c.next_run_at ? new Date(c.next_run_at).toLocaleString() : '—'}</small>
                  </td>
                  <td>
                    <span className={`status-pill ${c.last_error ? 'offline' : 'unknown'}`}>
                      {c.last_error ? 'Error' : c.enabled ? 'Enabled' : 'Disabled'}
                    </span>
                    {c.last_error && <small className="red">{c.last_error}</small>}
                  </td>
                  <td>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                      <button type="button" disabled={busy} onClick={() => void runAction(c.id, 'validate')}>
                        <ShieldCheck size={14} /> Test
                      </button>
                      <button type="button" disabled={busy} onClick={() => void runAction(c.id, 'diagnose')}>
                        <Stethoscope size={14} /> Diagnose
                      </button>
                      <button type="button" disabled={busy || !c.enabled} onClick={() => void runAction(c.id, 'collect')}>
                        <Play size={14} /> Collect
                      </button>
                      <button type="button" disabled={busy} onClick={() => void toggleEnabled(c)}>
                        {c.enabled ? 'Disable' : 'Enable'}
                      </button>
                      <button type="button" onClick={() => {setRotateSecret('');setRotateId(rotateId === c.id ? null : c.id);}}>
                        <KeyRound size={14} /> Creds
                      </button>
                      <button type="button" onClick={() => setSelectedId(c.id)}>
                        <Activity size={14} /> Runs
                      </button>
                      <button type="button" aria-label={`Delete ${c.name}`} disabled={busy} onClick={() => void removeConnection(c.id)}>
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {rotateId !== null && (
        <div className="panel" style={{ marginTop: 12 }}>
          <strong>Update encrypted credentials for connection #{rotateId}</strong>
          <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
            <input
              type="password"
              autoComplete="off"
              placeholder="New secret / password"
              value={rotateSecret}
              onChange={(e) => setRotateSecret(e.target.value)}
            />
            <button type="button" disabled={busy || !rotateSecret.trim()} onClick={() => void saveRotatedCredentials(rotateId)}>
              Save encrypted
            </button>
          </div>
        </div>
      )}

      {diag && (
        <div className="panel" style={{ marginTop: 12 }}>
          <div className="panel-head">
            <strong>
              Connection Diagnostics (#{diag.connection_id} · {diag.vendor})
            </strong>
            <span className={`status-pill ${diag.healthy ? 'online' : 'offline'}`}>
              {diag.healthy ? 'Healthy' : 'Issues detected'}
            </span>
          </div>
          <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
            {diag.checks.map((chk) => (
              <li key={chk.check}>
                <strong>{chk.check}</strong>: {chk.ok ? 'OK' : 'FAIL'} — {chk.detail}
              </li>
            ))}
          </ul>
          {diag.recommendations.length > 0 && (
            <small style={{ marginTop: 6 }}>Recommendations: {diag.recommendations.join(' ')}</small>
          )}
        </div>
      )}

      {selectedId !== null && (
        <div className="panel" style={{ marginTop: 12 }}>
          <div className="panel-head"><strong>Collection Run History (Connection #{selectedId})</strong><button type="button" onClick={()=>setSelectedId(null)}>Close history</button></div>
          <div className="table-scroll" style={{ marginTop: 8 }}>
            <table>
              <thead>
                <tr>
                  <th>Run ID</th>
                  <th>Status</th>
                  <th>Observations</th>
                  <th>Error</th>
                  <th>Completed</th>
                </tr>
              </thead>
              <tbody>
                {runs.length === 0 ? (
                  <tr>
                    <td colSpan={5}>{runState==='loading'?'Loading collection history…':runState==='error'?'Collection history unavailable.':'No runs recorded yet.'}</td>
                  </tr>
                ) : (
                  runs.map((r) => (
                    <tr key={r.id}>
                      <td>#{r.id}</td>
                      <td>{r.status}</td>
                      <td>{r.observations_count}</td>
                      <td>{r.structured_error?.message || '-'}</td>
                      <td>{r.completed_at ? new Date(r.completed_at).toLocaleString() : '-'}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
