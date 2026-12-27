import React, { useEffect, useState } from 'react';
import { Calendar, Download, FileText, Play, Plus, RefreshCw, Trash2 } from 'lucide-react';

type ReportType = 'inventory' | 'availability' | 'incidents' | 'sla' | 'changes';

type PreviewResponse = {
  report_type: ReportType;
  title: string;
  generated_at: string;
  window: string;
  total: number;
  summary: Record<string, unknown>;
  columns: string[];
  rows: Array<Record<string, unknown>>;
};

type ReportSchedule = {
  id: number;
  name: string;
  report_type: ReportType;
  export_format: 'csv' | 'pdf';
  cadence: 'daily' | 'weekly' | 'monthly';
  window: '24h' | '7d' | '30d' | '90d';
  sla_target_pct: number;
  enabled: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  last_row_count: number | null;
};

export function ReportsCenter({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [reportType, setReportType] = useState<ReportType>('inventory');
  const [windowPreset, setWindowPreset] = useState<'24h' | '7d' | '30d' | '90d' | 'custom'>('7d');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [slaTarget, setSlaTarget] = useState(99.9);
  const [statusFilter, setStatusFilter] = useState('all');
  const [searchQ, setSearchQ] = useState('');
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState(false);

  const [schedules, setSchedules] = useState<ReportSchedule[]>([]);
  const [schedName, setSchedName] = useState('');
  const [schedType, setSchedType] = useState<ReportType>('sla');
  const [schedFormat, setSchedFormat] = useState<'csv' | 'pdf'>('pdf');
  const [schedCadence, setSchedCadence] = useState<'daily' | 'weekly' | 'monthly'>('weekly');
  const [schedBusy, setSchedBusy] = useState(false);
  const [schedMsg, setSchedMsg] = useState('');
  const [runs, setRuns] = useState<Array<{ id: number; schedule_id: number | null; report_type: string; export_format: string; status: string; row_count: number; error: string | null; generated_at: string | null; download_available?: boolean }>>([]);
  const [tick, setTick] = useState(0);
  const [scheduleState, setScheduleState] = useState<'loading'|'ready'|'error'>('loading');
  const [runState, setRunState] = useState<'loading'|'ready'|'error'>('loading');
  const validWindow = windowPreset !== 'custom' || (!!customStart && !!customEnd && new Date(customStart).getTime() < new Date(customEnd).getTime());

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  function buildParams(extraLimit?: number) {
    const p = new URLSearchParams({
      report_type: reportType,
      window: windowPreset,
      sla_target: String(slaTarget),
      limit: String(extraLimit ?? 100),
    });
    if (windowPreset === 'custom' && customStart && customEnd) {
      p.set('start_at', new Date(customStart).toISOString());
      p.set('end_at', new Date(customEnd).toISOString());
    }
    if (statusFilter !== 'all') p.set('status', statusFilter);
    if (searchQ.trim()) p.set('q', searchQ.trim());
    return p;
  }

  useEffect(() => {
    if (!validWindow) { setPreview(null); setLoading(false); setError('Choose a valid start and end time.'); return; }
    const c = new AbortController();
    setLoading(true);
    setPreview(null);
    setError('');
    fetch(`/api/reports/preview?${buildParams()}`, { signal: c.signal, headers, cache: 'no-store' })
      .then(async (r) => {
        if (!r.ok) {
          const b = await r.json().catch(() => ({}));
          throw new Error(b.detail || `Preview failed (${r.status})`);
        }
        return r.json() as Promise<PreviewResponse>;
      })
      .then((res) => {
        if (!c.signal.aborted && res && Array.isArray(res.columns) && Array.isArray(res.rows)) {
          setPreview(res);
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Preview unavailable');
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [reportType, windowPreset, customStart, customEnd, slaTarget, statusFilter, searchQ, apiKey, revision, tick]);

  useEffect(() => {
    const c = new AbortController();
    setScheduleState('loading');
    setRunState('loading');
    Promise.all([
      fetch('/api/reports/schedules', { signal: c.signal, headers, cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)),
      fetch('/api/reports/runs?limit=20', { signal: c.signal, headers, cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)),
    ])
      .then(([schedRes, runsRes]) => {
        if (c.signal.aborted) return;
        const scheduleOk = !!schedRes && Array.isArray(schedRes.schedules);
        const runsOk = !!runsRes && Array.isArray(runsRes.runs);
        setSchedules(scheduleOk ? schedRes.schedules : []);
        setRuns(runsOk ? runsRes.runs : []);
        setScheduleState(scheduleOk ? 'ready' : 'error');
        setRunState(runsOk ? 'ready' : 'error');
      })
      .catch(() => { if (!c.signal.aborted) { setScheduleState('error'); setRunState('error'); setSchedules([]); setRuns([]); } });
    return () => c.abort();
  }, [apiKey, revision, tick]);

  async function downloadFile(path: string, filename: string) {
    if (exporting) return;
    setExporting(true);
    setError('');
    try {
      const r = await fetch(path, { headers, cache: 'no-store' });
      if (!r.ok) throw new Error(`Export failed (${r.status})`);
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Export failed');
    } finally {
      setExporting(false);
    }
  }

  async function downloadReport(fmt: 'csv' | 'pdf') {
    if (!validWindow) return;
    const p = buildParams(500);
    p.set('format', fmt);
    await downloadFile(`/api/reports/export?${p}`, `infrapulse-${reportType}-report.${fmt}`);
  }

  async function createSchedule(e: React.FormEvent) {
    e.preventDefault();
    if (schedBusy || !schedName.trim()) return;
    setSchedBusy(true);
    setSchedMsg('');
    try {
      const r = await fetch('/api/reports/schedules', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({
          name: schedName.trim(),
          report_type: schedType,
          export_format: schedFormat,
          cadence: schedCadence,
          window: windowPreset === 'custom' ? '7d' : windowPreset,
          sla_target_pct: slaTarget,
        }),
      });
      if (!r.ok) throw new Error(`Schedule creation failed (${r.status})`);
      setSchedName('');
      setSchedMsg('Scheduled report created.');
      setTick((n) => n + 1);
    } catch (err) {
      setSchedMsg(err instanceof Error ? err.message : 'Failed to create schedule');
    } finally {
      setSchedBusy(false);
    }
  }

  async function runSchedule(id: number) {
    setSchedBusy(true);
    setSchedMsg('');
    try {
      const r = await fetch(`/api/reports/schedules/${id}/run`, { method: 'POST', headers });
      if (!r.ok) throw new Error(`Run failed (${r.status})`);
      const res = (await r.json()) as { generated_rows: number };
      setSchedMsg(`Schedule executed (${res.generated_rows} rows generated).`);
      setTick((n) => n + 1);
    } catch (err) {
      setSchedMsg(err instanceof Error ? err.message : 'Run failed');
    } finally {
      setSchedBusy(false);
    }
  }

  async function deleteSchedule(id: number) {
    await fetch(`/api/reports/schedules/${id}`, { method: 'DELETE', headers });
    setTick((n) => n + 1);
  }

  return (
    <section className="reports-workspace" aria-label="Reports Center">
      <div className="hero">
        <span className="eyebrow">OPERATIONS / REPORTS CENTER</span>
        <h1>Reports Center</h1>
        <p>Inventory, availability, incident history, SLA compliance, and infrastructure changes</p>
      </div>

      <section className="panel workspace-table">
        <div className="panel-head">
          <div>
            <h2>Report Builder &amp; Preview</h2>
            <p>Filter, preview, and export structured CSV or PDF reports</p>
          </div>
          <div className="intelligence-actions">
            <button type="button" onClick={() => setTick((n) => n + 1)}>
              <RefreshCw size={15} /> Refresh
            </button>
            <button type="button" disabled={exporting || !validWindow || loading} onClick={() => void downloadReport('csv')}>
              <Download size={15} /> Export CSV
            </button>
            <button type="button" disabled={exporting || !validWindow || loading} onClick={() => void downloadReport('pdf')}>
              <FileText size={15} /> Export PDF
            </button>
          </div>
        </div>

        <div className="monitoring-fields-grid intelligence-filter-grid">
          <label>
            Report Type
            <select
              aria-label="Report type"
              value={reportType}
              onChange={(e) => setReportType(e.target.value as ReportType)}
            >
              <option value="inventory">Inventory</option>
              <option value="availability">Availability</option>
              <option value="incidents">Incident History</option>
              <option value="sla">SLA Compliance</option>
              <option value="changes">Infrastructure Changes</option>
            </select>
          </label>
          <label>
            Time Window
            <select
              aria-label="Report window"
              value={windowPreset}
              onChange={(e) => setWindowPreset(e.target.value as '24h' | '7d' | '30d' | '90d' | 'custom')}
            >
              <option value="24h">Last 24 hours</option>
              <option value="7d">Last 7 days</option>
              <option value="30d">Last 30 days</option>
              <option value="90d">Last 90 days</option>
              <option value="custom">Custom range</option>
            </select>
          </label>
          <label>
            Status Filter
            <select
              aria-label="Report status filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="all">All</option>
              <option value="online">Online</option>
              <option value="offline">Offline</option>
              <option value="open">Open (Incidents)</option>
              <option value="resolved">Resolved (Incidents)</option>
            </select>
          </label>
          {(reportType === 'sla' || reportType === 'availability') && (
            <label>
              SLA Target (%)
              <input
                type="number"
                min={50}
                max={100}
                step={0.1}
                value={slaTarget}
                onChange={(e) => setSlaTarget(Number(e.target.value))}
              />
            </label>
          )}
          <label>
            Search
            <input
              aria-label="Search report rows"
              placeholder="IP, hostname, reason..."
              value={searchQ}
              onChange={(e) => setSearchQ(e.target.value)}
            />
          </label>
        </div>

        {windowPreset === 'custom' && (
          <div className="monitoring-fields-grid" style={{ marginTop: 10 }}>
            <label>
              Start
              <input type="datetime-local" value={customStart} onChange={(e) => setCustomStart(e.target.value)} />
            </label>
            <label>
              End
              <input type="datetime-local" value={customEnd} onChange={(e) => setCustomEnd(e.target.value)} />
            </label>
          </div>
        )}

        {error && <p role="alert" className="notice">{error}</p>}
        {loading && <p role="status">Building report preview...</p>}

        {preview && (
          <>
            <div className="report-preview-summary"><strong>{preview.title}</strong><span>{preview.total} matching records · {preview.rows.length} preview rows</span><small>Generated {new Date(preview.generated_at).toLocaleString()}</small></div>
            <div className="table-scroll" style={{ marginTop: 10 }}>
              <table>
                <thead>
                  <tr>
                    {preview.columns.map((col) => (
                      <th key={col}>{col.replaceAll('_', ' ')}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.length === 0 ? (
                    <tr>
                      <td colSpan={Math.max(1, preview.columns.length)}>No records match the selected filters.</td>
                    </tr>
                  ) : (
                    preview.rows.map((row, idx) => (
                      <tr key={idx}>
                        {preview.columns.map((col) => (
                          <td key={col}>
                            {row[col] === null || row[col] === undefined || row[col] === ''
                              ? '-'
                              : String(row[col])}
                          </td>
                        ))}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>

      <section className="panel workspace-table" style={{ marginTop: 16 }}>
        <div className="panel-head">
          <div>
            <h2>Scheduled Reports</h2>
            <p>Configure recurring daily, weekly, or monthly archived reports (saved to Report Generation History)</p>
          </div>
          <Calendar size={18} />
        </div>

        <form onSubmit={createSchedule} className="monitoring-fields-grid" style={{ marginTop: 12 }}>
          <label>
            Schedule Name
            <input
              required
              placeholder="Weekly Executive SLA"
              value={schedName}
              onChange={(e) => setSchedName(e.target.value)}
            />
          </label>
          <label>
            Report Type
            <select value={schedType} onChange={(e) => setSchedType(e.target.value as ReportType)}>
              <option value="sla">SLA Compliance</option>
              <option value="availability">Availability</option>
              <option value="inventory">Inventory</option>
              <option value="incidents">Incident History</option>
              <option value="changes">Infrastructure Changes</option>
            </select>
          </label>
          <label>
            Format
            <select value={schedFormat} onChange={(e) => setSchedFormat(e.target.value as 'csv' | 'pdf')}>
              <option value="pdf">PDF</option>
              <option value="csv">CSV</option>
            </select>
          </label>
          <label>
            Cadence
            <select
              value={schedCadence}
              onChange={(e) => setSchedCadence(e.target.value as 'daily' | 'weekly' | 'monthly')}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
          </label>
          <div style={{ display: 'flex', alignItems: 'flex-end' }}>
            <button type="submit" disabled={schedBusy || !schedName.trim()}>
              <Plus size={15} /> Create schedule
            </button>
          </div>
        </form>

        {schedMsg && <p role="status" className="muted" style={{ marginTop: 8 }}>{schedMsg}</p>}

        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Type</th>
                <th>Format</th>
                <th>Cadence</th>
                <th>Last Run</th>
                <th>Next Run</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {schedules.length === 0 ? (
                <tr>
                  <td colSpan={7}>{scheduleState === 'loading' ? 'Loading schedules…' : scheduleState === 'error' ? 'Schedules unavailable.' : 'No report schedules configured.'}</td>
                </tr>
              ) : (
                schedules.map((s) => (
                  <tr key={s.id}>
                    <td>{s.name}</td>
                    <td>{s.report_type}</td>
                    <td>{s.export_format.toUpperCase()}</td>
                    <td>{s.cadence}</td>
                    <td>
                      {s.last_run_at
                        ? `${new Date(s.last_run_at).toLocaleString()} (${s.last_row_count ?? 0} rows)`
                        : 'Never'}
                    </td>
                    <td>{s.next_run_at ? new Date(s.next_run_at).toLocaleString() : '-'}</td>
                    <td>
                      <div style={{ display: 'flex', gap: 6 }}>
                        <button type="button" onClick={() => void runSchedule(s.id)}>
                          <Play size={14} /> Run now
                        </button>
                        <button type="button" aria-label={`Delete ${s.name}`} onClick={() => void deleteSchedule(s.id)}>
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
      </section>

      <section className="panel workspace-table" style={{ marginTop: 16 }}>
        <div className="panel-head">
          <div>
            <h2>Report Generation History</h2>
            <p>Recent scheduled and manual report executions</p>
          </div>
        </div>
        <div className="table-scroll" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Type</th>
                <th>Format</th>
                <th>Status</th>
                <th>Rows</th>
                <th>Generated</th>
                <th>Report</th>
              </tr>
            </thead>
            <tbody>
              {runs.length === 0 ? (
                <tr>
                  <td colSpan={7}>{runState === 'loading' ? 'Loading report history…' : runState === 'error' ? 'Report history unavailable.' : 'No report executions recorded yet.'}</td>
                </tr>
              ) : (
                runs.map((r) => (
                  <tr key={r.id}>
                    <td>#{r.id}</td>
                    <td>{r.report_type}</td>
                    <td>{r.export_format.toUpperCase()}</td>
                    <td>
                      <span className={`status-pill ${r.status === 'completed' ? 'online' : 'offline'}`}>
                        {r.status}
                      </span>
                    </td>
                    <td>{r.row_count}</td>
                    <td>{r.generated_at ? new Date(r.generated_at).toLocaleString() : '-'}</td>
                    <td>
                      {r.download_available ? (
                        <button
                          type="button"
                          disabled={exporting}
                          aria-label={`Download archived report ${r.id}`}
                          onClick={() => void downloadFile(`/api/reports/runs/${r.id}/download`, `infrapulse-report-${r.id}.${r.export_format}`)}
                        >
                          <Download size={14} /> Download
                        </button>
                      ) : <span className="muted">Unavailable</span>}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}
