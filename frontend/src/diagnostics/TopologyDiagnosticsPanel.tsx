import React, { useEffect, useState } from 'react';
import { Activity, GitBranch, RefreshCw, ShieldAlert } from 'lucide-react';

type TopologyDependency = {
  upstream_ip: string;
  upstream_hostname: string | null;
  upstream_status: string;
  downstream_ip: string;
  downstream_hostname: string | null;
  downstream_status: string;
  port: string;
  protocol: string;
  confirmed: boolean;
  last_seen: string | null;
};

type TopologyCorrelation = {
  incident_id: number;
  device_id: number;
  ip_address: string;
  hostname: string | null;
  severity: string;
  hypothesis: string;
  confidence: 'high' | 'medium' | 'low';
  evidence: string[];
  limitations: string[];
};

type TimelineItem = {
  timestamp: string | null;
  kind: string;
  title: string;
  device: string;
  source: string;
  details: Record<string, unknown>;
};

type AnalysisResponse = {
  generated_at: string;
  window_hours: number;
  dependencies_count: number;
  dependencies: TopologyDependency[];
  correlations: TopologyCorrelation[];
  timeline: TimelineItem[];
  limitations: string[];
};

export function TopologyDiagnosticsPanel({
  apiKey,
  revision,
  deviceUid,
}: {
  apiKey: string;
  revision: number;
  deviceUid?: string;
}) {
  const [hours, setHours] = useState(24);
  const [data, setData] = useState<AnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    setError('');
    const params = new URLSearchParams({ hours: String(hours), limit: '50' });
    if (deviceUid) params.set('device_uid', deviceUid);

    fetch(`/api/diagnostics/topology-analysis?${params}`, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then(async (r) => {
        if (!r.ok) throw new Error(`Analysis failed (${r.status})`);
        return r.json() as Promise<AnalysisResponse>;
      })
      .then((res) => {
        if (!c.signal.aborted && res && Array.isArray(res.dependencies)) {
          setData(res);
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Analysis unavailable');
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [apiKey, revision, deviceUid, hours, tick]);

  return (
    <section className="panel diagnostic-stack" aria-label="Topology & Incident Diagnostics">
      <div className="panel-head">
        <div>
          <h2>Network Topology Diagnostics &amp; Event Timeline</h2>
          <p>Correlates open incidents with observed L2/neighbor dependencies and recorded events</p>
        </div>
        <div className="actions" style={{ marginTop: 0 }}>
          <select
            aria-label="Diagnostics timeline window"
            value={String(hours)}
            onChange={(e) => setHours(Number(e.target.value))}
          >
            <option value="24">Last 24h</option>
            <option value="72">Last 72h</option>
            <option value="168">Last 7d</option>
          </select>
          <button type="button" onClick={() => setTick((n) => n + 1)}>
            <RefreshCw size={14} /> Refresh analysis
          </button>
        </div>
      </div>

      {error && <p role="alert" className="notice">{error}</p>}
      {loading && <p role="status">Analyzing topology dependencies &amp; events...</p>}

      {data && (
        <>
          {data.limitations.length > 0 && (
            <div className="notice" style={{ background: '#262629', color: '#d4d4d8' }}>
              <ShieldAlert size={16} />
              <span>Limitations: {data.limitations.join(' ')}</span>
            </div>
          )}

          <div>
            <h3 style={{ fontSize: 15, marginBottom: 8 }}>
              <ShieldAlert size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              Topology-Correlated Outage Hypotheses ({data.correlations.length})
            </h3>
            {data.correlations.length === 0 ? (
              <p className="muted">No open incidents to correlate in this scope.</p>
            ) : (
              <div style={{ display: 'grid', gap: 10 }}>
                {data.correlations.map((corr) => (
                  <article key={corr.incident_id} className="panel" style={{ padding: 14 }}>
                    <div className="panel-head">
                      <strong>
                        {corr.hostname || corr.ip_address} ({corr.severity})
                      </strong>
                      <span
                        className={`status-pill ${
                          corr.confidence === 'high'
                            ? 'online'
                            : corr.confidence === 'medium'
                              ? 'unknown'
                              : 'offline'
                        }`}
                      >
                        Confidence: {corr.confidence}
                      </span>
                    </div>
                    <p style={{ marginTop: 6 }}>{corr.hypothesis}</p>
                    <small style={{ marginTop: 6 }}>Evidence: {corr.evidence.join(' · ')}</small>
                    {corr.limitations.length > 0 && (
                      <small style={{ marginTop: 4, color: '#f58a8a' }}>
                        Limitations: {corr.limitations.join(' · ')}
                      </small>
                    )}
                  </article>
                ))}
              </div>
            )}
          </div>

          <div>
            <h3 style={{ fontSize: 15, marginBottom: 8 }}>
              <GitBranch size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              Observed Device Dependencies ({data.dependencies_count})
            </h3>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Upstream</th>
                    <th>Port</th>
                    <th>Downstream</th>
                    <th>Protocol</th>
                    <th>Confirmed</th>
                  </tr>
                </thead>
                <tbody>
                  {data.dependencies.length === 0 ? (
                    <tr>
                      <td colSpan={5}>No topology dependencies observed.</td>
                    </tr>
                  ) : (
                    data.dependencies.map((dep, idx) => (
                      <tr key={idx}>
                        <td>
                          {dep.upstream_hostname || dep.upstream_ip} ({dep.upstream_status})
                        </td>
                        <td>{dep.port}</td>
                        <td>
                          {dep.downstream_hostname || dep.downstream_ip} ({dep.downstream_status})
                        </td>
                        <td>{dep.protocol}</td>
                        <td>{dep.confirmed ? 'Confirmed' : 'Inferred'}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <h3 style={{ fontSize: 15, marginBottom: 8 }}>
              <Activity size={15} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              Network Event &amp; Diagnostic Timeline ({data.timeline.length})
            </h3>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Type</th>
                    <th>Device</th>
                    <th>Title</th>
                    <th>Source</th>
                  </tr>
                </thead>
                <tbody>
                  {data.timeline.length === 0 ? (
                    <tr>
                      <td colSpan={5}>No events recorded in the selected window.</td>
                    </tr>
                  ) : (
                    data.timeline.map((ev, idx) => (
                      <tr key={idx}>
                        <td>{ev.timestamp ? new Date(ev.timestamp).toLocaleString() : '-'}</td>
                        <td>{ev.kind}</td>
                        <td>{ev.device}</td>
                        <td>{ev.title}</td>
                        <td>{ev.source}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </section>
  );
}
