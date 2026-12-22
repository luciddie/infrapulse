import React, { useEffect, useRef, useState } from 'react';
import { Bell, CheckCircle2, CircleAlert, History, Network, RefreshCw, ShieldAlert } from 'lucide-react';
import { RcaPanel } from '../diagnostics/RcaPanel';

type IncidentRow = {
  id: number;
  device_id: number;
  ip_address?: string | null;
  hostname?: string | null;
  category?: string | null;
  status: string;
  severity?: string;
  reason: string;
  started_at: string;
  resolved_at: string | null;
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
  operator_notes?: string | null;
  suppressed_by_maintenance?: boolean;
  duration_seconds: number;
};

type ServiceIncidentRow = {
  id: number;
  service_id: number;
  status: string;
  reason: string;
  started_at: string;
  resolved_at: string | null;
};

type IncidentSummary = {
  total_incidents: number;
  open_incidents: number;
  resolved_incidents: number;
  critical_open?: number;
  acknowledged_open?: number;
  suppressed_open?: number;
};

type CorrelatedGroup = {
  group_id: string;
  probable_cause: string;
  confidence: 'high' | 'medium' | 'low';
  incident_count: number;
  incident_ids: number[];
  affected_devices: Array<{
    device_id: number;
    ip_address: string | null;
    hostname: string | null;
    severity: string;
  }>;
  evidence: string[];
  limitations: string[];
};

type HistoryEntry = {
  id: number;
  action: string;
  actor: string | null;
  details: string | null;
  created_at: string;
};

type NotificationChannel = {
  channel: string;
  enabled: boolean;
  configured: boolean;
  target_masked: string | null;
};

type NotificationRecord = {
  timestamp: string;
  event_type: string;
  channel: string;
  title: string;
  status: string;
  dry_run?: boolean;
};

function recordedTime(value: string | null | undefined) {
  const date = value ? new Date(value) : null;
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleString() : '—';
}

export function IncidentCenter({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [incidents, setIncidents] = useState<IncidentRow[]>([]);
  const [serviceIncidents, setServiceIncidents] = useState<ServiceIncidentRow[]>([]);
  const [summary, setSummary] = useState<IncidentSummary | null>(null);
  const [correlated, setCorrelated] = useState<CorrelatedGroup[]>([]);
  const [channels, setChannels] = useState<NotificationChannel[]>([]);
  const [notifications, setNotifications] = useState<NotificationRecord[]>([]);

  const [statusFilter, setStatusFilter] = useState('all');
  const [severityFilter, setSeverityFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [noteInput, setNoteInput] = useState('');
  const [selectedHistoryId, setSelectedHistoryId] = useState<number | null>(null);
  const [historyEntries, setHistoryEntries] = useState<HistoryEntry[]>([]);
  const [historyState, setHistoryState] = useState<'loading' | 'ready' | 'error'>('loading');
  const historyRequest = useRef(0);
  const [actionPending, setActionPending] = useState<number | null>(null);
  const [localRev, setLocalRev] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const c = new AbortController();
    const headers: HeadersInit = apiKey ? { 'X-API-Key': apiKey } : {};
    setBusy(true);
    setError('');
    const params = new URLSearchParams({ limit: '200' });
    if (statusFilter !== 'all') params.set('status', statusFilter);
    if (severityFilter !== 'all') params.set('severity', severityFilter);
    if (search.trim()) params.set('q', search.trim());

    Promise.all([
      fetch(`/api/incidents?${params.toString()}`, { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(`Incidents (${r.status})`)),
      ),
      fetch('/api/incidents/summary', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch('/api/incidents/correlated', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { groups: [] }))
        .catch(() => ({ groups: [] })),
      fetch('/api/service-incidents?limit=100', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { incidents: [] }))
        .catch(() => ({ incidents: [] })),
      fetch('/api/notifications/channels', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { channels: [] }))
        .catch(() => ({ channels: [] })),
      fetch('/api/notifications/history?limit=15', { signal: c.signal, headers, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : { notifications: [] }))
        .catch(() => ({ notifications: [] })),
    ])
      .then(([incData, sumData, corrData, svcData, chData, histData]) => {
        if (c.signal.aborted) return;
        setIncidents(Array.isArray(incData.incidents) ? (incData.incidents as IncidentRow[]) : []);
        setSummary(typeof sumData?.open_incidents === 'number' ? sumData as IncidentSummary : null);
        setCorrelated(Array.isArray(corrData?.groups) ? (corrData.groups as CorrelatedGroup[]) : []);
        setServiceIncidents(Array.isArray(svcData?.incidents) ? (svcData.incidents as ServiceIncidentRow[]) : []);
        setChannels(Array.isArray(chData?.channels) ? (chData.channels as NotificationChannel[]) : []);
        setNotifications(Array.isArray(histData?.notifications) ? (histData.notifications as NotificationRecord[]) : []);
      })
      .catch((err) => {
        if (!c.signal.aborted) { setError(err instanceof Error ? err.message : 'Failed to load incidents'); setSummary(null); setIncidents([]); }
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });

  return () => c.abort();
  }, [apiKey, revision, localRev, statusFilter, severityFilter, search]);

  async function runOperatorAction(id: number, action: 'acknowledge' | 'resolve') {
    if (actionPending !== null) return;
    setActionPending(id);
    setError('');
    setNotice('');
    try {
      const resp = await fetch(`/api/incidents/${id}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({ note: noteInput.trim() || null }),
      });
      if (!resp.ok) throw new Error(`Failed to ${action} incident #${id} (${resp.status})`);
      setNotice(`Incident #${id} ${action === 'acknowledge' ? 'acknowledged' : 'resolved'}.`);
      setNoteInput('');
      setLocalRev((n) => n + 1);
      if (selectedHistoryId === id) {
        void loadHistory(id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Operator action failed');
    } finally { setActionPending(null); }
  }

  async function loadHistory(id: number) {
    const requestId = ++historyRequest.current;
    setSelectedHistoryId(id);
    setHistoryEntries([]);
    setHistoryState('loading');
    try {
      const resp = await fetch(`/api/incidents/${id}/history`, {
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
        cache: 'no-store',
      });
      if (!resp.ok) throw new Error('History unavailable');
      const data = await resp.json();
      if (requestId !== historyRequest.current) return;
      setHistoryEntries(Array.isArray(data.history) ? data.history as HistoryEntry[] : []);
      setHistoryState('ready');
    } catch {
      if (requestId === historyRequest.current) setHistoryState('error');
    }
  }

  async function sendMockTelegramTest() {
    setError('');
    setNotice('');
    try {
      const resp = await fetch('/api/notifications/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({
          event_type: 'device_offline',
          channel: 'telegram',
          title: 'InfraPulse Mock Alert',
          message: 'Synthetic incident delivery check (dry_run=true)',
          dry_run: true,
        }),
      });
      if (!resp.ok) throw new Error(`Test delivery failed (${resp.status})`);
      const data = await resp.json();
      setNotice(`Telegram mock test recorded: ${data.notification?.status ?? 'dry_run'}`);
      setLocalRev((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Notification test failed');
    }
  }

  const visibleIncidents = incidents.filter((inc) => {
    if (statusFilter !== 'all' && inc.status !== statusFilter) return false;
    if (severityFilter !== 'all' && (inc.severity ?? 'warning') !== severityFilter) return false;
    return true;
  });

  return (
    <section className="incident-center">
      <div className="hero">
        <span className="eyebrow">MONITORING / INCIDENT CENTER</span>
        <h1>Incidents</h1>
        <p>Correlated outages, operator acknowledgement, audit trail, and notification delivery</p>
      </div>

      <div className="metrics">
        <article className="metric panel">
          <div className="metric-icon red">
            <CircleAlert size={22} />
          </div>
          <div>
            <strong>{summary?.open_incidents ?? '—'}</strong>
            <span>Open incidents</span>
            <small>Active device faults</small>
          </div>
        </article>
        <article className="metric panel">
          <div className="metric-icon red">
            <ShieldAlert size={22} />
          </div>
          <div>
            <strong>{summary?.critical_open ?? '—'}</strong>
            <span>Critical open</span>
            <small>Critical device faults</small>
          </div>
        </article>
        <article className="metric panel">
          <div className="metric-icon">
            <CheckCircle2 size={22} />
          </div>
          <div>
            <strong>{summary?.acknowledged_open ?? '—'}</strong>
            <span>Acknowledged</span>
            <small>Operator acknowledged</small>
          </div>
        </article>
        <article className="metric panel">
          <div className="metric-icon green">
            <CheckCircle2 size={22} />
          </div>
          <div>
            <strong>{summary?.resolved_incidents ?? '—'}</strong>
            <span>Resolved</span>
            <small>Historical total</small>
          </div>
        </article>
        <article className="metric panel">
          <div className="metric-icon">
            <Bell size={22} />
          </div>
          <div>
            <strong>{summary?.suppressed_open ?? '—'}</strong>
            <span>Maintenance</span>
            <small>Suppressed alerts</small>
          </div>
        </article>
      </div>

      {!summary && !busy && <p className="muted incident-summary-status">Incident totals unavailable.</p>}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="auth-success">
          {notice}
        </p>
      )}

      <div className="panel inventory-tools incident-filter-panel"><div className="incident-filter-header"><h2>Incident filters</h2><button type="button" onClick={() => {setStatusFilter('all');setSeverityFilter('all');setSearch('')}}>Reset filters</button></div>
        <label>
          Status
          <select aria-label="Filter incidents" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="all">All statuses</option>
            <option value="open">Open</option>
            <option value="resolved">Resolved</option>
          </select>
        </label>
        <label>
          Severity
          <select aria-label="Filter incident severity" value={severityFilter} onChange={(e) => setSeverityFilter(e.target.value)}>
            <option value="all">All severities</option>
            <option value="critical">Critical</option>
            <option value="warning">Warning</option>
            <option value="info">Info</option>
          </select>
        </label>
        <label>
          Search device / reason
          <input
            aria-label="Search incidents"
            placeholder="IP, hostname, reason..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ background: '#09090b', border: '1px solid #ffffff22', padding: 10, borderRadius: 10 }}
          />
        </label>
        <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      <RcaPanel apiKey={apiKey} revision={revision} />

      <section className="panel workspace-table">
        <div className="panel-head">
          <div>
            <h2>Device Incidents ({visibleIncidents.length})</h2>
            <p>Deduplicated availability incidents with operator workflow</p>
          </div>
          <label className="incident-operator-note">
            <small style={{ marginBottom: 4 }}>Operator note (for Ack / Resolve)</small>
            <input
              aria-label="Operator note"
              placeholder="Investigating uplink..."
              value={noteInput}
              onChange={(e) => setNoteInput(e.target.value)}
              style={{ background: '#09090b', border: '1px solid #ffffff22', padding: '8px 10px', borderRadius: 10 }}
            />
          </label>
        </div>
        {busy && visibleIncidents.length === 0 ? (
          <p role="status">Loading incidents...</p>
        ) : visibleIncidents.length === 0 ? (
          <p className="empty">{error ? 'Incident records unavailable.' : 'No matching incidents recorded.'}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Device</th>
                  <th>Severity</th>
                  <th>Status</th>
                  <th>Reason</th>
                  <th>Ack / Notes</th>
                  <th>Started</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleIncidents.map((inc) => (
                  <tr key={inc.id}>
                    <td>#{inc.id}</td>
                    <td>
                      <strong>{inc.hostname || inc.ip_address || `Device #${inc.device_id}`}</strong>{inc.hostname && <small>{inc.ip_address ?? `Device #${inc.device_id}`}</small>}
                    </td>
                    <td>
                      <span
                        className={
                          'status-pill ' +
                          (inc.severity === 'critical' ? 'offline' : inc.severity === 'warning' ? 'severity-warning' : 'unknown')
                        }
                      >
                        {inc.severity ?? 'warning'}
                      </span>
                    </td>
                    <td>
                      <span className={'status-pill ' + (inc.status === 'open' ? 'offline' : 'online')}>
                        {inc.status}
                        {inc.suppressed_by_maintenance ? ' · maint' : ''}
                      </span>
                    </td>
                    <td>{inc.reason}</td>
                    <td>
                      {inc.acknowledged_by ? `${inc.acknowledged_by}` : '-'}
                      {inc.operator_notes ? ` — ${inc.operator_notes}` : ''}
                    </td>
                    <td>{recordedTime(inc.started_at)}</td>
                    <td>
                      <div className="table-actions">
                        {inc.status === 'open' && !inc.acknowledged_at && (
                          <button type="button" disabled={actionPending !== null} onClick={() => void runOperatorAction(inc.id, 'acknowledge')}>
                            Acknowledge
                          </button>
                        )}
                        {inc.status === 'open' && (
                          <button type="button" disabled={actionPending !== null} onClick={() => void runOperatorAction(inc.id, 'resolve')}>
                            Resolve
                          </button>
                        )}
                        <button type="button" onClick={() => void loadHistory(inc.id)}>
                          <History size={14} /> History
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {selectedHistoryId !== null && (
        <section className="panel workspace-table">
          <div className="panel-head">
            <div>
              <h2>Incident #{selectedHistoryId} Audit History</h2>
              <p>Recorded state transitions and operator actions</p>
            </div>
            <button type="button" onClick={() => { historyRequest.current++; setSelectedHistoryId(null); }}>
              Close
            </button>
          </div>
          {historyState === 'loading' ? <p role="status">Loading incident history…</p> : historyState === 'error' ? <p role="alert" className="notice">Incident history unavailable.</p> : historyEntries.length === 0 ? (
            <p className="empty">No history entries recorded for this incident.</p>
          ) : (
            <div className="session-list">
              {historyEntries.map((h) => (
                <div key={h.id} className="audit-entry">
                  <strong>{h.action}</strong> · {h.actor ?? 'system'}
                  <small>{recordedTime(h.created_at)}</small>
                  {h.details && <p>{h.details}</p>}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="overview-grid">
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>
                <Network size={16} /> Correlated Failure Groups ({correlated.length})
              </h2>
              <p>Evidence-backed outage grouping with confidence &amp; limitations</p>
            </div>
          </div>
          {correlated.length === 0 ? (
            <p className="empty">No open incidents to correlate.</p>
          ) : (
            <div className="session-list">
              {correlated.map((g) => (
                <article key={g.group_id} className="audit-entry">
                  <div className="panel-head">
                    <strong>{g.probable_cause}</strong>
                    <span
                      className={
                        'status-pill ' +
                        (g.confidence === 'high' ? 'offline' : g.confidence === 'medium' ? 'unknown' : 'online')
                      }
                    >
                      confidence: {g.confidence}
                    </span>
                  </div>
                  <small>
                    Devices ({g.incident_count}):{' '}
                    {g.affected_devices.map((d) => d.hostname || d.ip_address || `#${d.device_id}`).join(', ')}
                  </small>
                  <small>Evidence: {g.evidence.join('; ')}</small>
                  {g.limitations.length > 0 && <small>Limitations: {g.limitations.join(', ')}</small>}
                </article>
              ))}
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>
                <Bell size={16} /> Notifications &amp; Telegram Mock
              </h2>
              <p>Configured channels and recent alert dispatches</p>
            </div>
            <button type="button" onClick={() => void sendMockTelegramTest()}>
              Test Telegram (mock)
            </button>
          </div>
          <div className="session-list">
            {channels.map((ch) => (
              <div key={ch.channel} className="session-row">
                <div>
                  <strong>{ch.channel}</strong>
                  <small>{ch.configured ? `configured (${ch.target_masked ?? 'ready'})` : 'not configured'}</small>
                </div>
                <span className={'status-pill ' + (ch.enabled ? 'online' : 'unknown')}>
                  {ch.enabled ? 'enabled' : 'disabled'}
                </span>
              </div>
            ))}
          </div>
          {notifications.length > 0 && (
            <div className="raw-json-details" style={{ marginTop: 14 }}>
              <strong>Recent dispatches ({notifications.length})</strong>
              {notifications.slice(0, 6).map((n, idx) => (
                <small key={idx} style={{ marginTop: 6 }}>
                  [{n.channel}] {n.title} — {n.status}
                  {n.dry_run ? ' (dry_run)' : ''}
                </small>
              ))}
            </div>
          )}
        </section>
      </div>

      {serviceIncidents.length > 0 && (
        <section className="panel workspace-table">
          <h2>Service Incidents ({serviceIncidents.length})</h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Service ID</th>
                  <th>Status</th>
                  <th>Reason</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {serviceIncidents.map((si) => (
                  <tr key={si.id}>
                    <td>#{si.id}</td>
                    <td>{si.service_id}</td>
                    <td>{si.status}</td>
                    <td>{si.reason}</td>
                    <td>{new Date(si.started_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </section>
  );
}
