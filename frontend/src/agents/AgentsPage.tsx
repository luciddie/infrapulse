import React, { useEffect, useState } from 'react';
import { Laptop, Play, RefreshCw, Shield, Square, KeyRound, Plus } from 'lucide-react';

type AgentInterface = {
  name: string;
  ip: string;
  prefix: number;
  netmask: string;
  network: string;
  gateway: string | null;
  mac: string | null;
  status: string;
  physical: boolean;
  virtual?: boolean;
  recommended: boolean;
  description?: string;
};

type NetworkAgent = {
  id: number;
  agent_uid: string;
  name: string;
  hostname: string | null;
  platform: string;
  agent_version: string | null;
  status: 'online' | 'offline' | 'disabled';
  allowed_cidrs: string;
  interfaces: AgentInterface[];
  active_interface: AgentInterface | null;
  capabilities: Record<string, unknown>;
  last_heartbeat_at: string | null;
};

type AgentJob = {
  id: number;
  job_uid: string;
  agent_id: number;
  job_type: string;
  target_cidr: string;
  interface_ip: string | null;
  workers: number;
  resolve_dns: boolean;
  segment_prefix: number | null;
  status: 'queued' | 'running' | 'completed' | 'cancelled' | 'failed';
  attempt_count?: number;
  max_attempts?: number;
  execution_timeout?: number;
  failure_reason?: string | null;
  cancel_requested: boolean;
  progress_done: number;
  progress_total: number;
  progress_percent: number;
  current_segment: string | null;
  completed_segments: string[];
  result_summary: {
    submitted_hosts?: number;
    online_devices?: number;
    completed_segments_count?: number;
  } | null;
  error_message: string | null;
  created_at: string | null;
  completed_at: string | null;
};

export function AgentsPage({
  apiKey,
  revision,
  onInventoryUpdated,
}: {
  apiKey: string;
  revision: number;
  onInventoryUpdated: () => void;
}) {
  const [agents, setAgents] = useState<NetworkAgent[]>([]);
  const [jobs, setJobs] = useState<AgentJob[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [localRev, setLocalRev] = useState(0);
  const [dataAvailable, setDataAvailable] = useState(false);
  const [agentFilter, setAgentFilter] = useState('all');
  const [jobFilter, setJobFilter] = useState('all');
  const [agentQuery, setAgentQuery] = useState('');
  const [rotatingId, setRotatingId] = useState<number|null>(null);

  // Registration form
  const [agentName, setAgentName] = useState('');
  const [allowedCidrs, setAllowedCidrs] = useState('');
  const [issuedToken, setIssuedToken] = useState('');
  const [registerBusy, setRegisterBusy] = useState(false);

  // Scan launch form
  const [selectedAgentId, setSelectedAgentId] = useState<string>('');
  const [targetCidr, setTargetCidr] = useState('');
  const [jobType, setJobType] = useState<'scan_segmented' | 'scan_cidr'>('scan_segmented');
  const [interfaceIp, setInterfaceIp] = useState('');
  const [workers, setWorkers] = useState(4);
  const [resolveDns, setResolveDns] = useState(true);
  const [authorized, setAuthorized] = useState(false);
  const [launchBusy, setLaunchBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load() {
      try {
        const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
        const [aResp, jResp] = await Promise.all([
          fetch('/api/agents', { headers, signal: controller.signal, cache: 'no-store' }),
          fetch('/api/agents/jobs?limit=30', { headers, signal: controller.signal, cache: 'no-store' }),
        ]);
        if (!aResp.ok || !jResp.ok) {
          throw new Error(`Failed to load agent state (${aResp.status}/${jResp.status})`);
        }
        const aData = (await aResp.json()) as { agents: NetworkAgent[] };
        const jData = (await jResp.json()) as { jobs: AgentJob[] };
        if (controller.signal.aborted) return;

        setDataAvailable(true);
        setAgents(aData.agents);
        setJobs(jData.jobs);
        setError('');
        setSelectedAgentId((prev) => {
          if (prev && aData.agents.some((a) => String(a.id) === prev)) return prev;
          const online = aData.agents.find((a) => a.status === 'online') ?? aData.agents[0];
          return online ? String(online.id) : '';
        });

        const hasActive = jData.jobs.some((j) => j.status === 'queued' || j.status === 'running');
        timer = setTimeout(load, hasActive ? 2500 : 10000);
      } catch (err) {
        if (!controller.signal.aborted) {
          setDataAvailable(false);
          setError(err instanceof Error ? err.message : 'Unable to load agents');
          timer = setTimeout(load, 10000);
        }
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }

    void load();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [apiKey, revision, localRev]);

  useEffect(() => { setAuthorized(false); }, [selectedAgentId, targetCidr, interfaceIp]);

  const selectedAgent = agents.find((a) => String(a.id) === selectedAgentId) ?? null;
  const physicalInterfaces = (selectedAgent?.interfaces ?? []).filter(
    (i) => i.physical && !i.virtual && i.status === 'Up'
  );
  const excludedInterfaces = (selectedAgent?.interfaces ?? []).filter(
    (i) => i.virtual || !i.physical
  );

  async function handleRegister(e: React.FormEvent) {
    e.preventDefault();
    if (registerBusy) return;
    setRegisterBusy(true);
    setError('');
    try {
      const resp = await fetch('/api/agents', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({
          name: agentName.trim(),
          allowed_cidrs: allowedCidrs.trim(),
          platform: 'windows',
        }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.detail || `Agent registration failed (${resp.status})`);
      }
      const data = (await resp.json()) as { agent: NetworkAgent; token: string };
      setIssuedToken(data.token);
      setSelectedAgentId(String(data.agent.id));
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Agent registration failed');
    } finally {
      setRegisterBusy(false);
    }
  }

  async function handleRotateToken(agentId: number) {
    if (rotatingId !== null) return;
    if (!window.confirm('Rotate this agent token? The previous token will be revoked.')) return;
    setRotatingId(agentId);
    setError('');
    try {
      const resp = await fetch(`/api/agents/${agentId}/rotate-token`, {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      if (!resp.ok) throw new Error(`Token rotation failed (${resp.status})`);
      const data = (await resp.json()) as { token: string };
      setIssuedToken(data.token);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Token rotation failed');
    } finally { setRotatingId(null); }
  }

  async function handleStartJob(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedAgentId || !targetCidr.trim() || !authorized || launchBusy) return;
    setLaunchBusy(true);
    setError('');
    try {
      const resp = await fetch('/api/agents/jobs', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({
          agent_id: Number(selectedAgentId),
          job_type: jobType,
          target_cidr: targetCidr.trim(),
          interface_ip: interfaceIp || null,
          workers,
          resolve_dns: resolveDns,
          segment_prefix: jobType === 'scan_segmented' ? 24 : null,
        }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.detail || `Failed to queue job (${resp.status})`);
      }
      setAuthorized(false);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to queue job');
    } finally {
      setLaunchBusy(false);
    }
  }

  async function handleCancelJob(jobUid: string) {
    setError('');
    try {
      const resp = await fetch(`/api/agents/jobs/${encodeURIComponent(jobUid)}/cancel`, {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      if (!resp.ok) throw new Error(`Cancel failed (${resp.status})`);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Cancel failed');
    }
  }

  const visibleAgents = agents.filter(a=>(agentFilter==='all'||a.status===agentFilter)&&`${a.name} ${a.hostname ?? ''} ${a.allowed_cidrs}`.toLowerCase().includes(agentQuery.trim().toLowerCase()));
  const visibleJobs = jobs.filter(j=>jobFilter==='all'||j.status===jobFilter);
  const agentStats = [{key:'all',label:'Registered agents',count:agents.length},{key:'online',label:'Online',count:agents.filter(a=>a.status==='online').length},{key:'offline',label:'Offline',count:agents.filter(a=>a.status==='offline').length},{key:'disabled',label:'Disabled',count:agents.filter(a=>a.status==='disabled').length}];
  return (
    <section className="agents-workspace">
      <div className="hero">
        <span className="eyebrow">INFRASTRUCTURE / WINDOWS NETWORK AGENTS</span>
        <h1>Network Agents</h1>
        <p>
          Native Windows agents execute ICMP, ARP, DNS, and OUI discovery on the physical LAN
          while excluding VPN, WSL, and Docker virtual adapters.
        </p>
      </div>

      <div className="admin-kpi-grid" aria-label="Agent summary">{agentStats.map(stat=><button type="button" className={`admin-kpi ${agentFilter===stat.key?'active':''}`} aria-pressed={agentFilter===stat.key} key={stat.key} onClick={()=>setAgentFilter(stat.key)}><small>{stat.label}</small><strong className={stat.key==='offline'&&stat.count>0?'red':stat.key==='online'&&stat.count>0?'green':''}>{dataAvailable?stat.count:'—'}</strong></button>)}</div>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}

      {issuedToken && (
        <section className="panel settings">
          <h2>
            <KeyRound size={18} /> Agent token issued (shown once)
          </h2>
          <p>
            Store this token securely for <code>INFRAPULSE_AGENT_TOKEN</code> on the Windows host.
          </p>
          <pre style={{ userSelect: 'all', overflowX: 'auto' }}>{issuedToken}</pre>
          <button type="button" onClick={() => setIssuedToken('')}>
            Dismiss token
          </button>
        </section>
      )}

      <section className="panel workspace-table agents-list">
        <div className="panel-head">
          <h2>Registered Agents ({visibleAgents.length})</h2>
          <button
            type="button"
            onClick={() => {
              setLocalRev((n) => n + 1);
              onInventoryUpdated();
            }}
          >
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
        <div className="admin-list-filters"><label>Search agents<input aria-label="Search agents" placeholder="Name, host, network…" value={agentQuery} onChange={event=>setAgentQuery(event.target.value)}/></label><label>Agent status<select aria-label="Filter agents" value={agentFilter} onChange={event=>setAgentFilter(event.target.value)}><option value="all">All agents</option><option value="online">Online</option><option value="offline">Offline</option><option value="disabled">Disabled</option></select></label></div>
        {!dataAvailable && !busy ? <p role="status" className="empty">Agent data unavailable.</p> : busy && agents.length === 0 ? (
          <p role="status">Loading agents...</p>
        ) : visibleAgents.length === 0 ? (
          <p className="empty">{agents.length ? 'No matching agents.' : 'No network agents registered yet.'}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Status</th>
                  <th>Hostname</th>
                  <th>Active Physical Interface</th>
                  <th>Allowed CIDRs</th>
                  <th>Last Heartbeat</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleAgents.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <Laptop size={15} /> {a.name}
                    </td>
                    <td>
                      <span className={`status-pill ${a.status === 'online' ? 'online' : a.status === 'offline' ? 'offline' : 'unknown'}`}>{a.status}</span>
                    </td>
                    <td>{a.hostname ?? '-'}</td>
                    <td>
                      {a.active_interface
                        ? `${a.active_interface.name} (${a.active_interface.ip}/${a.active_interface.prefix})`
                        : '-'}
                    </td>
                    <td>{a.allowed_cidrs}</td>
                    <td>
                      {a.last_heartbeat_at
                        ? new Date(a.last_heartbeat_at).toLocaleString()
                        : 'Never'}
                    </td>
                    <td>
                      <button type="button" disabled={rotatingId!==null} onClick={() => void handleRotateToken(a.id)}>
                        <Shield size={14} /> Rotate token
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {selectedAgent && excludedInterfaces.length > 0 && (
          <p className="muted">
            Excluded virtual/VPN/WSL adapters on {selectedAgent.name}:{' '}
            {excludedInterfaces.map((i) => `${i.name} (${i.ip})`).join(', ')}
          </p>
        )}
      </section>

      <div className="agents-form-grid">
        <form className="panel settings" onSubmit={handleStartJob}>
          <h2>
            <Play size={18} /> Launch Agent Scan
          </h2>
          <label>
            Target Agent
            <select
              value={selectedAgentId}
              onChange={(e) => {setSelectedAgentId(e.target.value);setInterfaceIp('');setAuthorized(false);}}
              required
            >
              <option value="">Select agent</option>
              {agents.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  {a.name} ({a.status}) {a.hostname ? `- ${a.hostname}` : ''}
                </option>
              ))}
            </select>
          </label>
          <label>
            Target IPv4 CIDR
            <input
              required
              value={targetCidr}
              onChange={(e) => {setTargetCidr(e.target.value);setAuthorized(false);}}
              placeholder="192.0.2.0/24"
            />
          </label>
          <label>
            Scan Mode
            <select
              value={jobType}
              onChange={(e) => setJobType(e.target.value as 'scan_segmented' | 'scan_cidr')}
            >
              <option value="scan_segmented">Segmented (/24 slices, resumable)</option>
              <option value="scan_cidr">Single CIDR pass</option>
            </select>
          </label>
          <label>
            Physical Interface
            <select value={interfaceIp} onChange={(e) => {setInterfaceIp(e.target.value);setAuthorized(false);}}>
              <option value="">Automatic physical non-VPN interface</option>
              {physicalInterfaces.map((iface) => (
                <option key={iface.ip} value={iface.ip}>
                  {iface.name} / {iface.ip}/{iface.prefix} ({iface.mac ?? 'no MAC'})
                </option>
              ))}
            </select>
          </label>
          <label>
            Parallel Workers (max 16, recommended 4)
            <input
              type="number"
              min={1}
              max={16}
              value={workers}
              onChange={(e) => setWorkers(Number(e.target.value))}
            />
          </label>
          <label className="consent">
            <input
              type="checkbox"
              checked={resolveDns}
              onChange={(e) => setResolveDns(e.target.checked)}
            />
            Resolve DNS hostnames
          </label>
          <label className="consent">
            <input
              type="checkbox"
              checked={authorized}
              onChange={(e) => setAuthorized(e.target.checked)}
            />
            I am authorized to scan this configured network segment.
          </label>
          <button type="submit" disabled={!selectedAgentId || !targetCidr.trim() || !authorized || launchBusy || !dataAvailable}>
            {launchBusy ? 'Queueing...' : 'Start Agent Scan'}
          </button>
        </form>

        <form className="panel settings" onSubmit={handleRegister}>
          <h2>
            <Plus size={18} /> Register Windows Agent
          </h2>
          <label>
            Agent Name
            <input
              required
              value={agentName}
              onChange={(e) => setAgentName(e.target.value)}
              placeholder="lab-windows-agent"
            />
          </label>
          <label>
            Allowed CIDRs
            <input
              required
              value={allowedCidrs}
              onChange={(e) => setAllowedCidrs(e.target.value)}
              placeholder="192.0.2.0/24"
            />
          </label>
          <button type="submit" disabled={registerBusy}>
            {registerBusy ? 'Registering...' : 'Register Agent'}
          </button>
        </form>
      </div>

      <section className="panel workspace-table">
        <div className="panel-head"><div><h2>Agent Scan Jobs ({visibleJobs.length})</h2><p>Recent recorded job executions</p></div><select aria-label="Filter agent jobs" value={jobFilter} onChange={event=>setJobFilter(event.target.value)}><option value="all">All jobs</option>{['queued','running','completed','failed','cancelled'].map(status=><option key={status} value={status}>{status}</option>)}</select></div>
        {!dataAvailable && !busy ? <p className="empty">Job history unavailable.</p> : visibleJobs.length === 0 ? (
          <p className="empty">{busy?'Loading jobs…':jobs.length?'No matching jobs.':'No agent jobs queued yet.'}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Target</th>
                  <th>Mode</th>
                  <th>Status</th>
                  <th>Attempts</th>
                  <th>Timeout</th>
                  <th>Failure Reason</th>
                  <th>Progress</th>
                  <th>Current Segment</th>
                  <th>Online Found</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleJobs.map((j) => (
                  <tr key={j.job_uid}>
                    <td>{j.target_cidr}</td>
                    <td>{j.job_type}</td>
                    <td><span className={`status-pill ${j.status==='completed'?'online':j.status==='failed'?'offline':'unknown'}`}>{j.status}</span></td>
                    <td>{j.attempt_count ?? 0}/{j.max_attempts ?? 3}</td>
                    <td>{j.execution_timeout ?? 45}s</td>
                    <td>{j.failure_reason ?? '-'}</td>
                    <td>
                      <div className="agent-job-progress">{Number.isFinite(j.progress_percent)?<><progress aria-label={`Progress of job ${j.id}`} max={100} value={Math.max(0,Math.min(100,j.progress_percent))}/><small>{j.progress_done}/{j.progress_total} ({j.progress_percent}%)</small></>:<small>Unavailable</small>}</div>
                    </td>
                    <td>{j.current_segment ?? '-'}</td>
                    <td>{j.result_summary?.online_devices ?? '-'}</td>
                    <td>
                      {(j.status === 'queued' || j.status === 'running') && (
                        <button
                          type="button"
                          disabled={j.cancel_requested}
                          onClick={() => void handleCancelJob(j.job_uid)}
                        >
                          <Square size={14} /> {j.cancel_requested ? 'Cancelling...' : 'Cancel'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </section>
  );
}
