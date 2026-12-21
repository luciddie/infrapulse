import React, { useEffect, useState } from 'react';
import { Activity, Edit3, Pause, Play, Plus, RefreshCw, Trash2, X } from 'lucide-react';

type AgentOption = {
  id: number;
  name: string;
  status: string;
};

type DeviceGroupOption = {
  id: number;
  name: string;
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

type FreshnessState = 'online' | 'offline' | 'unknown' | 'stale' | 'agent_unavailable' | 'monitoring_paused';

type FreshnessItem = {
  device_id: number;
  ip_address: string;
  hostname: string | null;
  state: FreshnessState;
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

type AgentJobRow = {
  id: number;
  job_uid: string;
  job_type: string;
  target_cidr: string;
  status: string;
  attempt_count: number;
  max_attempts: number;
  execution_timeout: number;
  failure_reason: string | null;
  error_message: string | null;
  created_at: string | null;
};

type HealthCheckRow = {
  id: number;
  status: string;
  latency_ms: number | null;
  checked_at: string;
};

const FRESHNESS_STATES: Array<{ key: FreshnessState; label: string }> = [
  { key: 'online', label: 'Online' },
  { key: 'offline', label: 'Offline' },
  { key: 'stale', label: 'Stale' },
  { key: 'unknown', label: 'Unknown' },
  { key: 'agent_unavailable', label: 'Agent unavailable' },
  { key: 'monitoring_paused', label: 'Paused' },
];

export function MonitoringPoliciesPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [policies, setPolicies] = useState<MonitoringPolicy[]>([]);
  const [agents, setAgents] = useState<AgentOption[]>([]);
  const [groups, setGroups] = useState<DeviceGroupOption[]>([]);
  const [freshness, setFreshness] = useState<FreshnessItem[]>([]);
  const [jobs, setJobs] = useState<AgentJobRow[]>([]);
  const [queue, setQueue] = useState<QueueCounts>({ queued: 0, running: 0, failed: 0 });
  const [localRev, setLocalRev] = useState(0);
  const [showCreate, setShowCreate] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const [stateFilter, setStateFilter] = useState<'all' | FreshnessState>('all');
  const [chartDevice, setChartDevice] = useState<FreshnessItem | null>(null);
  const [chartChecks, setChartChecks] = useState<HealthCheckRow[]>([]);
  const [chartBusy, setChartBusy] = useState(false);

  const [name, setName] = useState('');
  const [agentId, setAgentId] = useState('');
  const [groupId, setGroupId] = useState('');
  const [intervalSeconds, setIntervalSeconds] = useState(60);
  const [priority, setPriority] = useState(100);
  const [timeoutSeconds, setTimeoutSeconds] = useState(45);
  const [maxConcurrent, setMaxConcurrent] = useState(4);
  const [enabled, setEnabled] = useState(true);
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
      fetch('/api/monitoring-policies/freshness?limit=200', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(`Freshness (${r.status})`)),
      ),
      fetch('/api/groups', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { groups: [] }))
        .catch(() => ({ groups: [] })),
      fetch('/api/agents/jobs?limit=30', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { jobs: [] }))
        .catch(() => ({ jobs: [] })),
    ])
      .then(([polData, agentData, freshData, groupData, jobsData]) => {
        if (c.signal.aborted) return;
        const list = (polData.policies ?? []) as MonitoringPolicy[];
        const agList = (agentData.agents ?? []) as AgentOption[];
        setPolicies(list);
        setAgents(agList);
        if (!agentId && agList.length > 0) setAgentId(String(agList[0].id));
        setGroups(Array.isArray(groupData.groups) ? (groupData.groups as DeviceGroupOption[]) : []);
        setFreshness((freshData.devices ?? []) as FreshnessItem[]);
        setQueue((freshData.queue ?? { queued: 0, running: 0, failed: 0 }) as QueueCounts);
        setJobs(Array.isArray(jobsData.jobs) ? (jobsData.jobs as AgentJobRow[]) : []);
        setError('');
      })
      .catch((err) => {
        if (!c.signal.aborted) setError(err instanceof Error ? err.message : 'Failed to load policies');
      });
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  useEffect(() => {
    if (!chartDevice) {
      setChartChecks([]);
      return;
    }
    const c = new AbortController();
    const headers: HeadersInit = apiKey ? { 'X-API-Key': apiKey } : {};
    setChartBusy(true);
    fetch(`/api/devices/${chartDevice.device_id}/health?limit=30`, { signal: c.signal, headers, cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { checks: [] }))
      .then((d) => {
        if (!c.signal.aborted) setChartChecks(Array.isArray(d.checks) ? (d.checks as HealthCheckRow[]) : []);
      })
      .catch(() => {
        if (!c.signal.aborted) setChartChecks([]);
      })
      .finally(() => {
        if (!c.signal.aborted) setChartBusy(false);
      });
    return () => c.abort();
  }, [chartDevice, apiKey, localRev]);

  function resetForm() {
    setEditingId(null);
    setName('');
    setGroupId('');
    setIntervalSeconds(60);
    setPriority(100);
    setTimeoutSeconds(45);
    setMaxConcurrent(4);
    setEnabled(true);
    setDeviceIdsText('');
  }

  function startEdit(p: MonitoringPolicy) {
    setEditingId(p.id);
    setShowCreate(true);
    setName(p.name);
    setAgentId(String(p.agent_id));
    setGroupId(p.device_group_id ? String(p.device_group_id) : '');
    setIntervalSeconds(p.interval_seconds);
    setPriority(p.priority);
    setTimeoutSeconds(p.timeout_seconds);
    setMaxConcurrent(p.max_concurrent_jobs);
    setEnabled(p.enabled);
    setDeviceIdsText((p.device_ids ?? []).join(', '));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || !agentId || busy) return;
    setBusy(true);
    setError('');
    const deviceIds = deviceIdsText
      .split(/[\s,]+/)
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isInteger(n) && n > 0);
    try {
      const url = editingId ? `/api/monitoring-policies/${editingId}` : '/api/monitoring-policies';
      const method = editingId ? 'PATCH' : 'POST';
      const resp = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({
          name: name.trim(),
          agent_id: Number(agentId),
          device_group_id: groupId ? Number(groupId) : null,
          interval_seconds: intervalSeconds,
          priority,
          timeout_seconds: timeoutSeconds,
          max_concurrent_jobs: maxConcurrent,
          enabled,
          device_ids: deviceIds,
        }),
      });
      if (!resp.ok) {
        const b = await resp.json().catch(() => ({}));
        throw new Error(b.detail || `Save policy failed (${resp.status})`);
      }
      resetForm();
      setShowCreate(false);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save policy');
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
      if (editingId === id && action === 'delete') {
        resetForm();
        setShowCreate(false);
      }
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Policy action failed');
    }
  }

  const stateCounts = FRESHNESS_STATES.reduce(
    (acc, s) => {
      acc[s.key] = freshness.filter((f) => f.state === s.key).length;
      return acc;
    },
    {} as Record<FreshnessState, number>,
  );

  const filteredFreshness =
    stateFilter === 'all' ? freshness : freshness.filter((item) => item.state === stateFilter);

  const monitoringJobs = jobs.filter((j) => j.job_type === 'ping_batch' || jobs.length <= 10);
  const maxLatency = Math.max(
    10,
    ...chartChecks.map((c) => (typeof c.latency_ms === 'number' ? c.latency_ms : 0)),
  );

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
            <button
              type="button"
              onClick={() => {
                if (showCreate) {
                  resetForm();
                  setShowCreate(false);
                } else {
                  resetForm();
                  setShowCreate(true);
                }
              }}
            >
              {showCreate ? <X size={15} /> : <Plus size={15} />}
              {showCreate ? 'Close form' : 'New policy'}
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
          <form className="panel settings monitoring-form-grid" onSubmit={(e) => void handleSubmit(e)}>
            <h3>{editingId ? `Edit policy #${editingId}` : 'Create monitoring policy'}</h3>
            <div className="monitoring-fields-grid">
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
                Device group (optional)
                <select value={groupId} onChange={(e) => setGroupId(e.target.value)}>
                  <option value="">Explicit device IDs only</option>
                  {groups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Device IDs (comma-separated)
                <input
                  placeholder="1, 2, 14, 15"
                  value={deviceIdsText}
                  onChange={(e) => setDeviceIdsText(e.target.value)}
                />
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
                Priority (lower runs first)
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={priority}
                  onChange={(e) => setPriority(Number(e.target.value))}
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
            </div>
            <label className="consent">
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
              Policy enabled
            </label>
            <div className="actions">
              <button type="submit" disabled={busy || !name.trim() || !agentId}>
                {editingId ? <Edit3 size={15} /> : <Plus size={15} />}
                {editingId ? 'Save policy' : 'Create policy'}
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
                  <th>Target</th>
                  <th>Interval</th>
                  <th>Priority</th>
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
                    <td>
                      {p.device_group_id
                        ? groups.find((g) => g.id === p.device_group_id)?.name ?? `Group #${p.device_group_id}`
                        : `${p.device_ids?.length ?? 0} devices`}
                    </td>
                    <td>{p.interval_seconds}s</td>
                    <td>{p.priority}</td>
                    <td>{p.timeout_seconds}s</td>
                    <td>
                      <span
                        className={
                          'status-pill ' +
                          (p.paused ? 'unknown' : p.enabled ? 'online' : 'offline')
                        }
                      >
                        {p.paused ? 'paused' : p.enabled ? 'active' : 'disabled'}
                      </span>
                    </td>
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
                      <button type="button" aria-label={`Edit ${p.name}`} onClick={() => startEdit(p)}>
                        <Edit3 size={14} />
                      </button>
                      <button type="button" aria-label={`Delete ${p.name}`} onClick={() => void policyAction(p.id, 'delete')}>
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
        <div className="panel-head">
          <div>
            <h2>Data Freshness ({filteredFreshness.length})</h2>
            <p>Agent-aware availability states separated from stale or paused checks</p>
          </div>
          {stateFilter !== 'all' && (
            <button type="button" onClick={() => setStateFilter('all')}>
              Show all ({freshness.length})
            </button>
          )}
        </div>

        <div className="freshness-state-grid">
          {FRESHNESS_STATES.map((st) => (
            <button
              key={st.key}
              type="button"
              className={'freshness-tile freshness-filter-btn ' + (stateFilter === st.key ? 'active' : '')}
              onClick={() => setStateFilter((cur) => (cur === st.key ? 'all' : st.key))}
            >
              <strong className={st.key === 'online' ? 'green' : st.key === 'offline' ? 'red' : ''}>
                {stateCounts[st.key]}
              </strong>
              <small>{st.label}</small>
            </button>
          ))}
        </div>

        {chartDevice && (
          <div className="health-summary">
            <div className="panel-head">
              <div>
                <h3>
                  <Activity size={15} /> Availability &amp; Latency:{' '}
                  {chartDevice.hostname ? `${chartDevice.hostname} (${chartDevice.ip_address})` : chartDevice.ip_address}
                </h3>
                <p>Last 30 health check samples</p>
              </div>
              <button type="button" onClick={() => setChartDevice(null)}>
                <X size={14} /> Close chart
              </button>
            </div>
            {chartBusy ? (
              <p role="status">Loading latency history...</p>
            ) : chartChecks.length === 0 ? (
              <p className="muted">No health checks recorded yet for this device.</p>
            ) : (
              <div className="latency-bars" aria-label="Device latency history chart">
                {[...chartChecks].reverse().map((chk) => {
                  const pct =
                    chk.status === 'online' && typeof chk.latency_ms === 'number'
                      ? Math.max(12, Math.min(100, Math.round((chk.latency_ms / maxLatency) * 100)))
                      : 100;
                  const bg = chk.status === 'online' ? '#8dd47e' : '#f58a8a';
                  return (
                    <div
                      key={chk.id}
                      title={`${new Date(chk.checked_at).toLocaleString()} — ${chk.status}${chk.latency_ms !== null ? ` (${chk.latency_ms} ms)` : ''}`}
                      style={{ height: `${pct}%`, background: bg }}
                    />
                  );
                })}
              </div>
            )}
          </div>
        )}

        {filteredFreshness.length === 0 ? (
          <p className="empty">No matching devices in inventory.</p>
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
                  <th>Latency</th>
                </tr>
              </thead>
              <tbody>
                {filteredFreshness.slice(0, 30).map((item) => (
                  <tr key={item.device_id}>
                    <td>{item.hostname ? `${item.hostname} (${item.ip_address})` : item.ip_address}</td>
                    <td>
                      <span
                        className={
                          'status-pill ' +
                          (item.state === 'online' ? 'online' : item.state === 'offline' ? 'offline' : 'unknown')
                        }
                      >
                        {item.state}
                      </span>
                    </td>
                    <td>{item.policy_name ?? '-'}</td>
                    <td>{item.agent_name ?? '-'}</td>
                    <td>{item.last_checked_at ? new Date(item.last_checked_at).toLocaleString() : 'Never'}</td>
                    <td>{item.age_seconds !== null ? `${item.age_seconds}s` : '-'}</td>
                    <td>
                      <button type="button" onClick={() => setChartDevice(item)}>
                        Chart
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
        <div className="panel-head">
          <div>
            <h2>Agent Monitoring Queue &amp; Execution History ({monitoringJobs.length})</h2>
            <p>Recent ping_batch runs, retry attempts, timeouts, and failure reasons</p>
          </div>
        </div>
        {monitoringJobs.length === 0 ? (
          <p className="empty">No monitoring jobs recorded yet.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Target</th>
                  <th>Status</th>
                  <th>Attempts</th>
                  <th>Timeout</th>
                  <th>Failure / Error</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {monitoringJobs.slice(0, 20).map((j) => (
                  <tr key={j.id}>
                    <td>#{j.id}</td>
                    <td>{j.target_cidr}</td>
                    <td>
                      <span
                        className={
                          'status-pill ' +
                          (j.status === 'completed'
                            ? 'online'
                            : j.status === 'failed'
                              ? 'offline'
                              : 'unknown')
                        }
                      >
                        {j.status}
                      </span>
                    </td>
                    <td>
                      {j.attempt_count} / {j.max_attempts}
                    </td>
                    <td>{j.execution_timeout}s</td>
                    <td>{j.failure_reason || j.error_message || '-'}</td>
                    <td>{j.created_at ? new Date(j.created_at).toLocaleString() : '-'}</td>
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
