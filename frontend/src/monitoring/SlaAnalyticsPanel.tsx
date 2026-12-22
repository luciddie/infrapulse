import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, Clock, RefreshCw } from 'lucide-react';

type GroupOption = {
  id: number;
  name: string;
};

type SlaDeviceItem = {
  device_id: number;
  ip_address: string;
  hostname: string | null;
  display_name: string | null;
  category: string | null;
  status: string;
  groups: { id: number; name: string }[];
  uptime_pct: number | null;
  sla_met: boolean | null;
  raw_downtime_seconds: number;
  maintenance_excluded_seconds: number;
  effective_downtime_seconds: number;
  incident_count: number;
  mttr_seconds: number | null;
  mtbf_seconds: number | null;
  total_checks: number;
  online_checks: number;
  packet_loss_pct: number | null;
  avg_latency_ms: number | null;
  min_latency_ms: number | null;
  max_latency_ms: number | null;
  latest_checked_at: string | null;
  data_quality: 'ok' | 'stale' | 'insufficient_data';
};

type SlaGroupSummary = {
  group_id: number;
  group_name: string;
  device_count: number;
  avg_uptime_pct: number | null;
  effective_downtime_seconds: number;
  sla_breached_count: number;
  insufficient_data_count: number;
};

type SlaResponse = {
  window: string;
  start_at: string;
  end_at: string;
  sla_target_pct: number;
  total: number;
  summary: {
    total_devices: number;
    evaluated_devices: number;
    avg_uptime_pct: number | null;
    sla_met_count: number;
    sla_breached_count: number;
    insufficient_data_count: number;
    stale_count: number;
    avg_mttr_seconds: number | null;
    avg_mtbf_seconds: number | null;
  };
  groups: SlaGroupSummary[];
  devices: SlaDeviceItem[];
};

type TimeseriesPoint = {
  bucket_start: string;
  sample_count: number;
  online_count: number;
  packet_loss_pct: number | null;
  avg_latency_ms: number | null;
  min_latency_ms: number | null;
  max_latency_ms: number | null;
};

type TimeseriesResponse = {
  device_id: number;
  ip_address: string;
  hostname: string | null;
  bucket_minutes: number;
  total_samples: number;
  points: TimeseriesPoint[];
};

function fmtDuration(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return 'Insufficient data';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.round((seconds % 3600) / 60);
  return mins > 0 ? `${hrs}h ${mins}m` : `${hrs}h`;
}

export function SlaAnalyticsPanel({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [windowPreset, setWindowPreset] = useState<'24h' | '7d' | '30d' | '90d' | 'custom'>('24h');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [slaTarget, setSlaTarget] = useState<number>(99.9);
  const [groupId, setGroupId] = useState<string>('');
  const [searchQ, setSearchQ] = useState('');
  const [groups, setGroups] = useState<GroupOption[]>([]);
  const [data, setData] = useState<SlaResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [refreshTick, setRefreshTick] = useState(0);
  const [selectedDeviceId, setSelectedDeviceId] = useState<number | null>(null);
  const [series, setSeries] = useState<TimeseriesResponse | null>(null);
  const [seriesBusy, setSeriesBusy] = useState(false);
  const validWindow = windowPreset !== 'custom' || (!!customStart && !!customEnd && new Date(customStart).getTime() < new Date(customEnd).getTime());

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const c = new AbortController();
    fetch('/api/groups', { signal: c.signal, headers, cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((x) => {
        if (!c.signal.aborted && x) {
          const list = Array.isArray(x) ? x : Array.isArray(x.groups) ? x.groups : [];
          setGroups(list);
        }
      })
      .catch(() => {});
    return () => c.abort();
  }, [apiKey, revision]);

  useEffect(() => {
    if (!validWindow) { setData(null); setLoading(false); setError('Choose a valid start and end time.'); return; }
    const c = new AbortController();
    setLoading(true);
    setData(null);
    setError('');
    const params = new URLSearchParams({
      window: windowPreset,
      sla_target: String(slaTarget),
      limit: '100',
    });
    if (windowPreset === 'custom') {
      params.set('start_at', new Date(customStart).toISOString());
      params.set('end_at', new Date(customEnd).toISOString());
    }
    if (groupId) params.set('group_id', groupId);
    if (searchQ.trim()) params.set('q', searchQ.trim());

    fetch(`/api/analytics/sla?${params}`, { signal: c.signal, headers, cache: 'no-store' })
      .then(async (r) => {
        if (!r.ok) {
          const body = await r.json().catch(() => ({}));
          throw new Error(body.detail || `Request failed (${r.status})`);
        }
        return r.json() as Promise<SlaResponse>;
      })
      .then((res) => {
        if (!c.signal.aborted) {
          if (res && res.summary && Array.isArray(res.devices)) {
            setData(res);
          } else {
            setData(null);
          }
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Failed to load SLA analytics');
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [windowPreset, customStart, customEnd, slaTarget, groupId, searchQ, apiKey, revision, refreshTick]);

  useEffect(() => {
    if (!selectedDeviceId) {
      setSeries(null);
      return;
    }
    if (!validWindow) { setSeries(null); setSeriesBusy(false); return; }
    const c = new AbortController();
    setSeriesBusy(true);
    setSeries(null);
    const params = new URLSearchParams({ window: windowPreset });
    if (windowPreset === 'custom') {
      params.set('start_at', new Date(customStart).toISOString());
      params.set('end_at', new Date(customEnd).toISOString());
    }
    fetch(`/api/analytics/sla/devices/${selectedDeviceId}/timeseries?${params}`, {
      signal: c.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? (r.json() as Promise<TimeseriesResponse>) : null))
      .then((res) => {
        if (!c.signal.aborted) setSeries(res);
      })
      .catch(() => {
        if (!c.signal.aborted) setSeries(null);
      })
      .finally(() => {
        if (!c.signal.aborted) setSeriesBusy(false);
      });
    return () => c.abort();
  }, [selectedDeviceId, windowPreset, customStart, customEnd, apiKey, refreshTick]);

  return (
    <section className="panel workspace-table analytics-workspace" aria-label="Availability & SLA Analytics">
      <div className="panel-head">
        <div>
          <h2>Availability &amp; SLA Analytics</h2>
          <p>Uptime, downtime (maintenance-adjusted), MTTR, MTBF, latency &amp; packet loss</p>
        </div>
        <button type="button" onClick={() => setRefreshTick((n) => n + 1)}>
          <RefreshCw size={15} /> Refresh SLA
        </button>
      </div>

      <div className="monitoring-fields-grid intelligence-filter-grid">
        <label>
          Time Window
          <select
            aria-label="SLA time window"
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
          SLA Target (%)
          <select
            aria-label="SLA target"
            value={String(slaTarget)}
            onChange={(e) => setSlaTarget(Number(e.target.value))}
          >
            <option value="99.9">99.9%</option>
            <option value="99.5">99.5%</option>
            <option value="99.0">99.0%</option>
            <option value="95.0">95.0%</option>
          </select>
        </label>
        <label>
          Device Group
          <select
            aria-label="SLA group filter"
            value={groupId}
            onChange={(e) => setGroupId(e.target.value)}
          >
            <option value="">All groups</option>
            {groups.map((g) => (
              <option key={g.id} value={String(g.id)}>
                {g.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Filter devices
          <input
            aria-label="Search SLA devices"
            placeholder="IP, hostname, vendor..."
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
          />
        </label>
      </div>

      {windowPreset === 'custom' && (
        <div className="monitoring-fields-grid" style={{ marginTop: 10 }}>
          <label>
            Start (local)
            <input
              type="datetime-local"
              value={customStart}
              onChange={(e) => setCustomStart(e.target.value)}
            />
          </label>
          <label>
            End (local)
            <input
              type="datetime-local"
              value={customEnd}
              onChange={(e) => setCustomEnd(e.target.value)}
            />
          </label>
        </div>
      )}

      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {loading && <p role="status">Computing SLA metrics...</p>}

      {data && (
        <>
          <div className="analytics-context"><span>Coverage: <strong>{data.summary.evaluated_devices} / {data.summary.total_devices}</strong> devices evaluated</span><small>{new Date(data.start_at).toLocaleString()} – {new Date(data.end_at).toLocaleString()}</small></div>
          <div className="sla-kpi-grid" style={{ marginTop: 16 }}>
            <article className="metric panel">
              <div className={`metric-icon ${data.summary.avg_uptime_pct !== null && data.summary.avg_uptime_pct >= data.sla_target_pct ? 'green' : ''}`}>
                <CheckCircle2 size={20} />
              </div>
              <div>
                <strong>
                  {data.summary.avg_uptime_pct !== null ? `${data.summary.avg_uptime_pct.toFixed(2)}%` : 'N/A'}
                </strong>
                <span>Avg Uptime</span>
                <small>Target {data.sla_target_pct}%</small>
              </div>
            </article>
            <article className="metric panel">
              <div className="metric-icon red">
                <AlertTriangle size={20} />
              </div>
              <div>
                <strong>{data.summary.sla_breached_count}</strong>
                <span>SLA Breached</span>
                <small>{data.summary.sla_met_count} met target</small>
              </div>
            </article>
            <article className="metric panel">
              <div className="metric-icon">
                <Clock size={20} />
              </div>
              <div>
                <strong>{fmtDuration(data.summary.avg_mttr_seconds)}</strong>
                <span>Avg MTTR</span>
                <small>Mean time to resolve</small>
              </div>
            </article>
            <article className="metric panel">
              <div className="metric-icon">
                <Activity size={20} />
              </div>
              <div>
                <strong>{fmtDuration(data.summary.avg_mtbf_seconds)}</strong>
                <span>Avg MTBF</span>
                <small>Mean time between failures</small>
              </div>
            </article>
            <article className="metric panel">
              <div className="metric-icon">
                <AlertTriangle size={20} />
              </div>
              <div>
                <strong>{data.summary.insufficient_data_count + data.summary.stale_count}</strong>
                <span>Data Warnings</span>
                <small>
                  {data.summary.insufficient_data_count} insufficient / {data.summary.stale_count} stale
                </small>
              </div>
            </article>
          </div>

          {data.groups.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <h3 style={{ fontSize: 14, marginBottom: 8 }}>Group SLA Summary</h3>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Group</th>
                      <th>Devices</th>
                      <th>Avg Uptime</th>
                      <th>Effective Downtime</th>
                      <th>Breached</th>
                      <th>Insufficient Data</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.groups.map((g) => (
                      <tr key={g.group_id}>
                        <td>{g.group_name}</td>
                        <td>{g.device_count}</td>
                        <td>{g.avg_uptime_pct !== null ? `${g.avg_uptime_pct.toFixed(2)}%` : 'Insufficient data'}</td>
                        <td>{fmtDuration(g.effective_downtime_seconds)}</td>
                        <td>{g.sla_breached_count}</td>
                        <td>{g.insufficient_data_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="table-scroll" style={{ marginTop: 16 }}>
            <table>
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Uptime</th>
                  <th>Downtime (Maint. excl.)</th>
                  <th>MTTR / MTBF</th>
                  <th>Latency / Loss</th>
                  <th>Data Quality</th>
                  <th>History</th>
                </tr>
              </thead>
              <tbody>
                {data.devices.length === 0 ? (
                  <tr>
                    <td colSpan={7}>No devices match the selected filters.</td>
                  </tr>
                ) : (
                  data.devices.map((d) => (
                    <tr key={d.device_id}>
                      <td>
                        <strong>{d.display_name || d.hostname || d.ip_address}</strong>
                        <small>{d.ip_address}</small>
                      </td>
                      <td>
                        {d.uptime_pct !== null ? (
                          <span className={`status-pill ${d.sla_met ? 'online' : 'offline'}`}>
                            {d.uptime_pct.toFixed(2)}%
                          </span>
                        ) : (
                          <span className="status-pill unknown">No data</span>
                        )}
                      </td>
                      <td>
                        {fmtDuration(d.effective_downtime_seconds)}
                        {d.maintenance_excluded_seconds > 0 && (
                          <small>Maint. excl: {fmtDuration(d.maintenance_excluded_seconds)}</small>
                        )}
                      </td>
                      <td>
                        <small>MTTR: {fmtDuration(d.mttr_seconds)}</small>
                        <small>MTBF: {fmtDuration(d.mtbf_seconds)}</small>
                      </td>
                      <td>
                        <small>
                          {d.avg_latency_ms !== null ? `${d.avg_latency_ms.toFixed(1)} ms` : 'No latency'}
                        </small>
                        <small>
                          Loss: {d.packet_loss_pct !== null ? `${d.packet_loss_pct.toFixed(1)}%` : 'N/A'}
                        </small>
                      </td>
                      <td>
                        <span
                          className={`status-pill ${
                            d.data_quality === 'ok'
                              ? 'online'
                              : d.data_quality === 'stale'
                                ? 'unknown'
                                : 'offline'
                          }`}
                        >
                          {d.data_quality.replace('_', ' ')}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedDeviceId((cur) => (cur === d.device_id ? null : d.device_id))
                          }
                        >
                          {selectedDeviceId === d.device_id ? 'Hide' : 'Latency'}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {selectedDeviceId !== null && (
            <div className="panel" style={{ marginTop: 14 }}>
              <div className="panel-head">
                <div>
                  <h3>
                    Latency &amp; Packet Loss History ({series?.hostname || series?.ip_address || `#${selectedDeviceId}`})
                  </h3>
                  <p>
                    {series
                      ? `${series.total_samples} samples, ${series.bucket_minutes}m buckets`
                      : seriesBusy ? 'Loading timeseries...' : 'Timeseries unavailable'}
                  </p>
                </div>
                <button type="button" onClick={() => setSelectedDeviceId(null)}>
                  Close
                </button>
              </div>
              {seriesBusy && <p role="status">Loading latency buckets...</p>}
              {!seriesBusy && !series && <p role="alert" className="notice">Latency history unavailable.</p>}
              {series && series.points.length === 0 && (
                <p className="empty">No health check measurements recorded in this time window.</p>
              )}
              {series && series.points.length > 0 && (
                <div className="analytics-series"><SeriesChart points={series.points}/><div className="table-scroll" style={{ marginTop: 10 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Bucket Start</th>
                        <th>Samples</th>
                        <th>Avg Latency</th>
                        <th>Min / Max</th>
                        <th>Packet Loss</th>
                      </tr>
                    </thead>
                    <tbody>
                      {series.points.map((pt) => (
                        <tr key={pt.bucket_start}>
                          <td>{new Date(pt.bucket_start).toLocaleString()}</td>
                          <td>{pt.sample_count}</td>
                          <td>{pt.avg_latency_ms !== null ? `${pt.avg_latency_ms.toFixed(1)} ms` : 'N/A'}</td>
                          <td>
                            {pt.min_latency_ms !== null && pt.max_latency_ms !== null
                              ? `${pt.min_latency_ms.toFixed(1)} / ${pt.max_latency_ms.toFixed(1)} ms`
                              : 'N/A'}
                          </td>
                          <td>{pt.packet_loss_pct !== null ? `${pt.packet_loss_pct.toFixed(1)}%` : 'N/A'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div></div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

function SeriesChart({ points }: { points: TimeseriesPoint[] }) {
  const maxLatency = Math.max(1, ...points.flatMap(point => point.avg_latency_ms === null ? [] : [point.avg_latency_ms]));
  return <div className="analytics-chart-grid">{([{key: 'avg_latency_ms', title: 'Average latency', unit: 'ms', max: maxLatency}, {key: 'packet_loss_pct', title: 'Packet loss', unit: '%', max: 100}] as const).map(metric => <figure key={metric.key} className="analytics-chart"><figcaption>{metric.title} <small>0–{Number(metric.max.toFixed(1))} {metric.unit}</small></figcaption><div className="analytics-bars" aria-label={metric.title}>{points.map(point => {const value = point[metric.key];const label = `${new Date(point.bucket_start).toLocaleString()} · ${value === null ? 'No measurement' : `${value.toFixed(1)} ${metric.unit}`} · ${point.sample_count} samples`;return <div key={point.bucket_start} className={`analytics-bar ${value === null ? 'missing' : value === 0 ? 'zero' : ''}`} tabIndex={0} title={label} aria-label={label}>{value !== null && <span style={{height: `${Math.min(100, value / metric.max * 100)}%`}}/>}</div>;})}</div><div className="analytics-chart-times"><small>{new Date(points[0].bucket_start).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}</small><small>{new Date(points[points.length-1].bucket_start).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}</small></div>{points.some(point => point[metric.key]===null)&&<small>Hatched columns indicate unavailable measurements.</small>}</figure>)}</div>;
}
