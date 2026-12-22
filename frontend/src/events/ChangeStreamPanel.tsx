import { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';

type InfraChange = {
  id: number;
  change_uid: string;
  site_id: number | null;
  device_id: number | null;
  ip_address: string | null;
  hostname: string | null;
  category: string;
  event_type: string;
  severity: 'info' | 'warning' | 'critical';
  source: string;
  summary: string;
  details: Record<string, unknown>;
  created_at: string | null;
};

const CATEGORIES = [
  ['', 'All categories'],
  ['device_lifecycle', 'Device lifecycle'],
  ['ip_mac_change', 'IP / MAC changes'],
  ['topology_link', 'Topology links'],
  ['config_change', 'Config changes'],
  ['flapping', 'Flapping'],
  ['incident', 'Incidents'],
] as const;

export function ChangeStreamPanel({
  apiKey,
  revision,
  siteId,
}: {
  apiKey: string;
  revision: number;
  siteId: number | null;
}) {
  const [category, setCategory] = useState('');
  const [severity, setSeverity] = useState('');
  const [q, setQ] = useState('');
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [changes, setChanges] = useState<InfraChange[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [localRev, setLocalRev] = useState(0);
  const limit = 25;

  useEffect(() => {
    const c = new AbortController();
    setBusy(true);
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (siteId !== null) params.set('site_id', String(siteId));
    if (category) params.set('category', category);
    if (severity) params.set('severity', severity);
    if (q.trim()) params.set('q', q.trim());

    fetch('/api/changes?' + params, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => {
        if (!r.ok) throw new Error(`Failed to load change stream (${r.status})`);
        return r.json();
      })
      .then((d: { total: number; changes: InfraChange[] }) => {
        if (!c.signal.aborted) {
          setTotal(d.total ?? 0);
          setChanges(d.changes ?? []);
          setError('');
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Change stream unavailable');
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });
    return () => c.abort();
  }, [apiKey, revision, siteId, category, severity, q, offset, localRev]);

  return (
    <section className="panel workspace-table" aria-label="Unified Infrastructure Change Stream">
      <div className="panel-head">
        <div>
          <h2>Infrastructure Change Stream</h2>
          <p>Unified timeline across lifecycle, IP/MAC, topology links, flapping, and configuration changes.</p>
        </div>
        <div className="actions">
          <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      <div className="inventory-tools" style={{ marginTop: 14 }}>
        <label>
          Category
          <select
            aria-label="Filter change category"
            value={category}
            onChange={(e) => {
              setCategory(e.target.value);
              setOffset(0);
            }}
          >
            {CATEGORIES.map(([val, label]) => (
              <option key={val || 'all'} value={val}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Severity
          <select
            aria-label="Filter change severity"
            value={severity}
            onChange={(e) => {
              setSeverity(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">All severities</option>
            <option value="info">Info</option>
            <option value="warning">Warning</option>
            <option value="critical">Critical</option>
          </select>
        </label>
        <label>
          Search
          <input
            aria-label="Search changes"
            placeholder="IP, summary, event..."
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
          />
        </label>
      </div>

      {busy && <p role="status" className="muted">Loading change stream...</p>}
      {error && <p role="alert" className="notice">{error}</p>}
      {!busy && !error && changes.length === 0 && (
        <p className="empty">No infrastructure changes match the current filters.</p>
      )}
      {!busy && !error && changes.length > 0 && (
        <>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Severity</th>
                  <th>Category</th>
                  <th>Event</th>
                  <th>Target</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {changes.map((c) => (
                  <tr key={c.change_uid}>
                    <td>{c.created_at ? new Date(c.created_at).toLocaleString() : '-'}</td>
                    <td>
                      <span
                        className={`status-pill ${
                          c.severity === 'critical'
                            ? 'offline'
                            : c.severity === 'warning'
                              ? 'severity-warning'
                              : 'online'
                        }`}
                      >
                        {c.severity}
                      </span>
                    </td>
                    <td>{c.category.replaceAll('_', ' ')}</td>
                    <td>{c.event_type}</td>
                    <td>{c.hostname || c.ip_address || (c.device_id ? `Device #${c.device_id}` : '-')}</td>
                    <td>{c.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="pagination">
            <span>
              Showing {offset + 1}-{Math.min(offset + changes.length, total)} of {total} changes
            </span>
            <div className="actions">
              <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>
                Previous
              </button>
              <button disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>
                Next
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
