import React, { useEffect, useState } from 'react';
import { Activity, AlertTriangle, CheckCircle2, GitBranch, RefreshCw, ShieldAlert } from 'lucide-react';

type BlastRadius = {
  total_devices: number;
  switches: number;
  access_points: number;
  ip_phones: number;
  other_devices: number;
  services_count: number;
  subnets: string[];
  affected_devices: Array<{
    device_id: number;
    hostname: string | null;
    ip_address: string;
    category: string | null;
    status: string;
    is_root: boolean;
  }>;
  affected_services: Array<{
    service_id: number;
    name: string;
    protocol: string;
    device_id: number;
    incident_open: boolean;
  }>;
};

type RcaGroup = {
  group_id: string;
  site_id: number | null;
  root_device: {
    device_id: number;
    hostname: string | null;
    ip_address: string;
    category: string | null;
    status: string;
  };
  hypothesis: string;
  root_cause_confirmed: boolean;
  confidence: 'high' | 'medium' | 'low';
  confidence_score: number;
  incident_count: number;
  incident_ids: number[];
  blast_radius: BlastRadius;
  correlated_changes: Array<{
    id: number;
    device_id: number | null;
    category: string;
    event_type: string;
    severity: string;
    summary: string;
    created_at: string | null;
  }>;
  evidence: string[];
  limitations: string[];
};

type RcaReport = {
  generated_at: string;
  site_id: number | null;
  window_hours: number;
  summary: {
    total_open_incidents: number;
    rca_groups: number;
    confirmed_root_causes: number;
    unconfirmed_hypotheses: number;
    total_blast_radius_devices: number;
  };
  groups: RcaGroup[];
  limitations: string[];
};

export function RcaPanel({
  apiKey,
  revision,
  siteId,
}: {
  apiKey: string;
  revision: number;
  siteId?: number | null;
}) {
  const [report, setReport] = useState<RcaReport | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [tick, setTick] = useState(0);

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const controller = new AbortController();
    setState('loading');
    const qs = new URLSearchParams({ hours: '24' });
    if (siteId != null) qs.set('site_id', String(siteId));
    fetch(`/api/rca/analysis?${qs.toString()}`, {
      signal: controller.signal,
      headers,
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (controller.signal.aborted) return;
        if (data && Array.isArray(data.groups)) {
          setReport(data as RcaReport);
          setState('ready');
        } else {
          setState('error');
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setState('error');
      });
    return () => controller.abort();
  }, [apiKey, revision, siteId, tick]);

  async function runAndNotify() {
    setBusy(true);
    setStatusMsg('');
    try {
      const resp = await fetch('/api/rca/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({ site_id: siteId ?? null, hours: 24, emit_events: true }),
      });
      if (!resp.ok) throw new Error(`RCA analyze failed (${resp.status})`);
      const data = (await resp.json()) as RcaReport;
      setReport(data);
      setState('ready');
      setStatusMsg(
        `RCA completed: ${data.summary.rca_groups} group(s), ${data.summary.confirmed_root_causes} confirmed, events emitted to Change Stream & Notification Engine.`
      );
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : 'RCA analysis failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel workspace-table" aria-label="Root Cause Analysis Engine" style={{ marginBottom: 18 }}>
      <div className="panel-head">
        <div>
          <h2>Root Cause Analysis Engine</h2>
          <p>Multi-hop dependency correlation, blast radius &amp; evidence-backed confidence scoring</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" onClick={() => setTick((n) => n + 1)} disabled={busy}>
            <RefreshCw size={15} /> Refresh RCA
          </button>
          <button type="button" onClick={runAndNotify} disabled={busy}>
            <Activity size={15} /> Run RCA &amp; Notify
          </button>
        </div>
      </div>

      {statusMsg && (
        <p role="status" className="muted" style={{ marginBottom: 10 }}>
          {statusMsg}
        </p>
      )}

      {state === 'loading' && <p className="muted">Analyzing multi-hop dependencies and incidents…</p>}
      {state === 'error' && <p role="alert" className="notice">Root Cause Analysis unavailable.</p>}

      {state === 'ready' && report && (
        <>
          <div className="integration-kpis" style={{ marginBottom: 14 }}>
            <div className="integration-kpi">
              <small>RCA Groups</small>
              <strong>{report.summary.rca_groups}</strong>
            </div>
            <div className="integration-kpi">
              <small>Confirmed Causes</small>
              <strong>{report.summary.confirmed_root_causes}</strong>
            </div>
            <div className="integration-kpi">
              <small>Hypotheses (Unconfirmed)</small>
              <strong>{report.summary.unconfirmed_hypotheses}</strong>
            </div>
            <div className="integration-kpi">
              <small>Total Blast Radius</small>
              <strong>{report.summary.total_blast_radius_devices} devices</strong>
            </div>
          </div>

          {report.limitations.length > 0 && (
            <div className="muted" style={{ marginBottom: 12, fontSize: '0.88rem' }}>
              <strong>Analysis limitations:</strong> {report.limitations.join(' · ')}
            </div>
          )}

          {report.groups.length === 0 ? (
            <p className="muted">No open incident groups detected in the current scope.</p>
          ) : (
            <div style={{ display: 'grid', gap: 14 }}>
              {report.groups.map((g) => (
                <article
                  key={g.group_id}
                  style={{
                    border: '1px solid rgba(255,255,255,0.12)',
                    borderRadius: 12,
                    padding: 14,
                    background: 'rgba(255,255,255,0.02)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                    <div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <GitBranch size={16} />
                        <strong>{g.root_device.hostname || g.root_device.ip_address}</strong>
                        <small className="muted">{g.root_device.ip_address}</small>
                        <span className={`pill ${g.root_cause_confirmed ? 'danger' : 'warning'}`}>
                          {g.root_cause_confirmed ? (
                            <><CheckCircle2 size={12} /> Confirmed Root Cause</>
                          ) : (
                            <><AlertTriangle size={12} /> Unconfirmed Hypothesis</>
                          )}
                        </span>
                        <span className="pill">
                          Confidence: {g.confidence} ({g.confidence_score}%)
                        </span>
                      </div>
                      <p style={{ margin: '6px 0 0' }}>{g.hypothesis}</p>
                    </div>
                    <small className="muted">
                      Grouped incidents: {g.incident_count} ({g.incident_ids.map((id) => `#${id}`).join(', ')})
                    </small>
                  </div>

                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
                      gap: 8,
                      marginTop: 12,
                      padding: 10,
                      borderRadius: 8,
                      background: 'rgba(0,0,0,0.22)',
                    }}
                  >
                    <div>
                      <small className="muted">Devices Impacted</small>
                      <div><strong>{g.blast_radius.total_devices}</strong></div>
                    </div>
                    <div>
                      <small className="muted">Switches / APs</small>
                      <div><strong>{g.blast_radius.switches} / {g.blast_radius.access_points}</strong></div>
                    </div>
                    <div>
                      <small className="muted">IP Phones</small>
                      <div><strong>{g.blast_radius.ip_phones}</strong></div>
                    </div>
                    <div>
                      <small className="muted">Services / Subnets</small>
                      <div><strong>{g.blast_radius.services_count} / {g.blast_radius.subnets.length}</strong></div>
                    </div>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12, marginTop: 12 }}>
                    <div>
                      <small className="muted" style={{ display: 'block', marginBottom: 4 }}>Recorded Evidence</small>
                      <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.88rem' }}>
                        {g.evidence.map((ev, i) => (
                          <li key={i}>{ev}</li>
                        ))}
                      </ul>
                    </div>
                    <div>
                      <small className="muted" style={{ display: 'block', marginBottom: 4 }}>Limitations &amp; Caveats</small>
                      {g.limitations.length === 0 ? (
                        <small className="muted">No caveats recorded for this group.</small>
                      ) : (
                        <ul style={{ margin: 0, paddingLeft: 18, fontSize: '0.88rem' }}>
                          {g.limitations.map((lim, i) => (
                            <li key={i}>{lim}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>

                  {g.correlated_changes.length > 0 && (
                    <div style={{ marginTop: 10 }}>
                      <small className="muted">
                        Correlated changes:{' '}
                        {g.correlated_changes
                          .slice(0, 4)
                          .map((c) => `${c.event_type} (${c.summary})`)
                          .join(' · ')}
                      </small>
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
