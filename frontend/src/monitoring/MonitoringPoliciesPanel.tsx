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
  const [queue, setQueue] = useState<QueueCounts | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [freshnessPage, setFreshnessPage] = useState(0);
  const [jobFilter, setJobFilter] = useState('all');
  const [chartError, setChartError] = useState(false);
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
    setLoading(true);
    setLoadError(false);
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
        setQueue(freshData.queue ?? null);
        setFreshnessPage(0);
        setJobs(Array.isArray(jobsData.jobs) ? (jobsData.jobs as AgentJobRow[]) : []);
        setError('');
      })
      .catch((err) => {
        if (!c.signal.aborted) { setError(err instanceof Error ? err.message : 'Failed to load policies'); setLoadError(true); setQueue(null); setPolicies([]); setFreshness([]); setJobs([]); }
      }).finally(() => { if (!c.signal.aborted) setLoading(false); });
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
    setChartError(false);
    setChartChecks([]);
    fetch(`/api/devices/${chartDevice.device_id}/health?limit=30`, { signal: c.signal, headers, cache: 'no-store' })
      .then((r) => r.ok ? r.json() : Promise.reject(new Error('Health history unavailable')))
      .then((d) => {
        if (!c.signal.aborted) setChartChecks(Array.isArray(d.checks) ? (d.checks as HealthCheckRow[]) : []);
      })
      .catch(() => {
        if (!c.signal.aborted) { setChartChecks([]); setChartError(true); }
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
  const visibleJobs = monitoringJobs.filter(job => jobFilter === 'all' || job.status === jobFilter);
  const freshnessPageCount = Math.max(1, Math.ceil(filteredFreshness.length / 30));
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
              {queue ? `Queued: ${queue.queued} · Running: ${queue.running} · Failed: ${queue.failed}` : loading ? 'Loading queue…' : 'Queue data unavailable'}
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

        <div className="operator-kpi-grid" aria-label="Monitoring queue summary">
          {(['queued', 'running', 'failed'] as const).map(state => <button key={state} type="button" className={`operator-kpi ${jobFilter === state ? 'selected' : ''}`} aria-pressed={jobFilter === state} onClick={() => setJobFilter(current => current === state ? 'all' : state)}><small>{state}</small><strong className={state === 'failed' && (queue?.failed ?? 0) > 0 ? 'red' : ''}>{queue?.[state] ?? '—'}</strong></button>)}
        </div>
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
          <p className="empty">{loading ? 'Loading monitoring policies…' : loadError ? 'Monitoring policies unavailable.' : 'No monitoring policies configured.'}</p>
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
                    <td><div className="table-actions">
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
                    </div></td>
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
            <button type="button" onClick={() => { setStateFilter('all'); setFreshnessPage(0); }}>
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
              aria-pressed={stateFilter === st.key}
              onClick={() => { setStateFilter((cur) => (cur === st.key ? 'all' : st.key)); setFreshnessPage(0); }}
            >
              <strong className={st.key === 'online' ? 'green' : st.key === 'offline' ? 'red' : ''}>
                {loading || loadError ? '—' : stateCounts[st.key]}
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
            ) : chartError ? (
              <p role="alert" className="notice">Latency history unavailable.</p>
            ) : chartChecks.length === 0 ? (
              <p className="muted">No health checks recorded yet for this device.</p>
            ) : (
              <div className="latency-bars" aria-label="Device latency history chart">
                {[...chartChecks].reverse().map((chk) => {
                  const measured = chk.status === 'online' && typeof chk.latency_ms === 'number';
                  const pct = measured ? Math.min(100, (chk.latency_ms! / maxLatency) * 100) : 0;
                  const label = `${new Date(chk.checked_at).toLocaleString()} — ${chk.status}${measured ? ` (${chk.latency_ms} ms)` : ' · latency unavailable'}`;
                  return <div key={chk.id} className={`monitoring-latency-sample${!measured ? ' missing' : pct === 0 ? ' zero' : ''}`} tabIndex={0} title={label} aria-label={label}>{measured && <span style={{ height: `${pct}%` }} />}</div>;
                })}
              </div>
            )}
            <small>Hatched columns indicate checks without a latency measurement.</small>
          </div>
        )}

        {filteredFreshness.length === 0 ? (
          <p className="empty">{loading ? 'Loading device freshness…' : loadError ? 'Freshness data unavailable.' : 'No matching devices in inventory.'}</p>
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
                {filteredFreshness.slice(freshnessPage * 30, (freshnessPage + 1) * 30).map((item) => (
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
        {filteredFreshness.length > 30 && <div className="operator-pagination"><small>Showing {freshnessPage * 30 + 1}–{Math.min((freshnessPage + 1) * 30, filteredFreshness.length)} of {filteredFreshness.length} loaded devices</small><button type="button" disabled={freshnessPage === 0} onClick={() => setFreshnessPage(page => page - 1)}>Previous</button><button type="button" disabled={freshnessPage + 1 >= freshnessPageCount} onClick={() => setFreshnessPage(page => page + 1)}>Next</button></div>}
      </section>

      <section className="panel workspace-table">
        <div className="panel-head">
          <div>
            <h2>Agent Monitoring Queue &amp; Execution History ({visibleJobs.length})</h2>
            <p>Recent ping_batch runs, retry attempts, timeouts, and failure reasons</p>
          </div>
          <select aria-label="Filter monitoring jobs" value={jobFilter} onChange={event => setJobFilter(event.target.value)}><option value="all">All jobs</option>{[...new Set(['queued', 'running', 'failed', 'completed', ...monitoringJobs.map(job => job.status)])].map(status => <option key={status} value={status}>{status}</option>)}</select>
        </div>
        {visibleJobs.length === 0 ? (
          <p className="empty">{loading ? 'Loading jobs…' : loadError ? 'Job history unavailable.' : 'No matching monitoring jobs recorded.'}</p>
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
                {visibleJobs.map((j) => (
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
