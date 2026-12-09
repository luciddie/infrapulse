import React, { useEffect, useState } from 'react';
import { Pause, Play, Plus, RefreshCw, Trash2 } from 'lucide-react';

type AgentOption = {
  id: number;
  name: string;
  status: string;
};

type MonitoringPolicy = {
  id: number;
  name: string;
  enabled: boolean;
  paused: boolean;
  interval_seconds: number;
  priority: number;
  agent_id: number;
  device_group_id: number | null;
  device_ids: number[];
  max_concurrent_jobs: number;
  timeout_seconds: number;
  last_run_at: string | null;
  next_run_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
};

type FreshnessItem = {
  device_id: number;
  ip_address: string;
  hostname: string | null;
  state: 'online' | 'offline' | 'unknown' | 'stale' | 'agent_unavailable' | 'monitoring_paused';
  last_checked_at: string | null;
  age_seconds: number | null;
  policy_name: string | null;
  agent_name: string | null;
};

type QueueCounts = {
  queued: number;
  running: number;
  failed: number;
};

export function MonitoringPoliciesPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [policies, setPolicies] = useState<MonitoringPolicy[]>([]);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const [freshness, setFreshness] = useState<FreshnessItem[]>([]);
  const [queue, setQueue] = useState<QueueCounts>({ queued: 0, running: 0, failed: 0 });
  const [localRev, setLocalRev] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const [name, setName] = useState('');
  const [agentId, setAgentId] = useState('');
  const [intervalSeconds, setIntervalSeconds] = useState(60);
  const [timeoutSeconds, setTimeoutSeconds] = useState(45);
  const [maxConcurrent, setMaxConcurrent] = useState(4);
  const [deviceIdsText, setDeviceIdsText] = useState('');

  useEffect(() => {
    const c = new AbortController();
    const headers: HeadersInit = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/monitoring-policies', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(`Policies (${r.status})`)),
      ),
      fetch('/api/agents', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(`Agents (${r.status})`)),
      ),
      fetch('/api/monitoring-policies/freshness?limit=50', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(`Freshness (${r.status})`)),
      ),
    ])
      .then(([polData, agentData, freshData]) => {
        if (c.signal.aborted) return;
        const list = (polData.policies ?? []) as MonitoringPolicy[];
        const agList = (agentData.agents ?? []) as AgentOption[];
        setPolicies(list);
        setAgents(agList);
        if (!agentId && agList.length > 0) setAgentId(String(agList[0].id));
        setFreshness((freshData.devices ?? []) as FreshnessItem[]);
        setQueue((freshData.queue ?? { queued: 0, running: 0, failed: 0 }) as QueueCounts);
        setError('');
      })
      .catch((err) => {
        if (!c.signal.aborted) setError(err instanceof Error ? err.message : 'Failed to load policies');
      });
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !agentId || busy) return;
    setBusy(true);
    setError('');
    const deviceIds = deviceIdsText
      .split(/[\s,]+/)
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isInteger(n) && n > 0);
    try {
      const resp = await fetch('/api/monitoring-policies', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({
          name: name.trim(),
          agent_id: Number(agentId),
          interval_seconds: intervalSeconds,
          timeout_seconds: timeoutSeconds,
          max_concurrent_jobs: maxConcurrent,
          device_ids: deviceIds,
        }),
      });
      if (!resp.ok) {
        const b = await resp.json().catch(() => ({}));
        throw new Error(b.detail || `Create policy failed (${resp.status})`);
      }
      setName('');
      setDeviceIdsText('');
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create policy');
    } finally {
      setBusy(false);
    }
  }

  async function policyAction(id: number, action: 'pause' | 'resume' | 'run-now' | 'delete') {
    setError('');
    try {
      const resp = await fetch(
        action === 'delete' ? `/api/monitoring-policies/${id}` : `/api/monitoring-policies/${id}/${action}`,
        {
          method: action === 'delete' ? 'DELETE' : 'POST',
          headers: apiKey ? { 'X-API-Key': apiKey } : {},
        },
      );
      if (!resp.ok) throw new Error(`Policy ${action} failed (${resp.status})`);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Policy action failed');
    }
  }

  return (
    <div className="monitoring-policies">
      <section className="panel workspace-table">
        <div className="panel-head">
          <div>
            <h2>Monitoring Policies &amp; Queue Status</h2>
            <p>
              Queued: {queue.queued} · Running: {queue.running} · Failed: {queue.failed}
            </p>
          </div>
          <div className="actions">
            <button type="button" onClick={() => setShowCreate((v) => !v)}>
              <Plus size={15} /> {showCreate ? 'Close form' : 'New policy'}
            </button>
            <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
              <RefreshCw size={15} /> Refresh
            </button>
          </div>
        </div>

        {error && (
          <p role="alert" className="notice">
            {error}
          </p>
        )}

        {showCreate && (
        <form className="settings" onSubmit={(e) => void handleCreate(e)}>
          <h3>Create monitoring policy</h3>
          <label>
            Policy name
            <input required placeholder="Core infrastructure 60s" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Agent assignment
            <select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              <option value="">Select agent</option>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.status})
                </option>
              ))}
            </select>
          </label>
          <label>
            Monitoring interval (seconds)
            <input
              type="number"
              min={15}
              max={86400}
              value={intervalSeconds}
              onChange={(e) => setIntervalSeconds(Number(e.target.value))}
            />
          </label>
          <label>
            Job timeout (seconds)
            <input
              type="number"
              min={5}
              max={600}
              value={timeoutSeconds}
              onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
            />
          </label>
          <label>
            Max concurrent jobs
            <input
              type="number"
              min={1}
              max={64}
              value={maxConcurrent}
              onChange={(e) => setMaxConcurrent(Number(e.target.value))}
            />
          </label>
          <label>
            Device IDs (comma-separated)
            <input
              placeholder="1, 2, 14, 15"
              value={deviceIdsText}
              onChange={(e) => setDeviceIdsText(e.target.value)}
            />
          </label>
          <div className="actions">
            <button type="submit" disabled={busy || !name.trim() || !agentId}>
              <Plus size={15} /> Create policy
            </button>
          </div>
        </form>
        )}

        {policies.length === 0 ? (
          <p className="empty">No monitoring policies configured.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Policy</th>
                  <th>Agent</th>
                  <th>Interval</th>
                  <th>Timeout</th>
                  <th>Status</th>
                  <th>Next scheduled run</th>
                  <th>Last successful check</th>
                  <th>Last error</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {policies.map((p) => (
                  <tr key={p.id}>
                    <td>{p.name}</td>
                    <td>{agents.find((a) => a.id === p.agent_id)?.name ?? p.agent_id}</td>
                    <td>{p.interval_seconds}s</td>
                    <td>{p.timeout_seconds}s</td>
                    <td>{p.paused ? 'paused' : p.enabled ? 'active' : 'disabled'}</td>
                    <td>{p.next_run_at ? new Date(p.next_run_at).toLocaleString() : '-'}</td>
                    <td>{p.last_success_at ? new Date(p.last_success_at).toLocaleString() : '-'}</td>
                    <td>{p.last_error ?? '-'}</td>
                    <td className="actions">
                      <button type="button" onClick={() => void policyAction(p.id, 'run-now')}>
                        Run now
                      </button>
                      <button type="button" onClick={() => void policyAction(p.id, p.paused ? 'resume' : 'pause')}>
                        {p.paused ? <Play size={14} /> : <Pause size={14} />}
                        {p.paused ? 'Resume' : 'Pause'}
                      </button>
                      <button type="button" onClick={() => void policyAction(p.id, 'delete')}>
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel workspace-table">
        <h2>Data Freshness ({freshness.length})</h2>
        {freshness.length === 0 ? (
          <p className="empty">No devices in inventory.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Freshness</th>
                  <th>Policy</th>
                  <th>Agent</th>
                  <th>Last checked</th>
                  <th>Age</th>
                </tr>
              </thead>
              <tbody>
                {freshness.slice(0, 25).map((item) => (
                  <tr key={item.device_id}>
                    <td>{item.hostname ? `${item.hostname} (${item.ip_address})` : item.ip_address}</td>
                    <td>{item.state}</td>
                    <td>{item.policy_name ?? '-'}</td>
                    <td>{item.agent_name ?? '-'}</td>
                    <td>{item.last_checked_at ? new Date(item.last_checked_at).toLocaleString() : 'Never'}</td>
                    <td>{item.age_seconds !== null ? `${item.age_seconds}s` : '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
