import React, { useEffect, useState } from 'react';
import './dashboard.css';
import { Activity, AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, Cpu, Plus, RotateCcw, Save, SlidersHorizontal, Trash2 } from 'lucide-react';

type WidgetType = 'sla_incidents' | 'performance_latency' | 'agents_integrations' | 'infrastructure_health';

type WidgetConfig = {
  id: string;
  type: WidgetType;
  title: string;
  size: 'sm' | 'md' | 'lg';
};

type CatalogItem = {
  type: WidgetType;
  title: string;
  description: string;
  default_size: 'sm' | 'md' | 'lg';
};

type LayoutResponse = {
  owner_key: string;
  customized: boolean;
  widgets: WidgetConfig[];
  catalog: CatalogItem[];
};

type WidgetsData = {
  generated_at: string;
  sla_incidents: {
    avg_uptime_pct: number | null;
    sla_met_count: number;
    sla_breached_count: number;
    avg_mttr_seconds: number | null;
    open_incidents: number;
    critical_open: number;
    acknowledged_open: number;
    resolved_24h: number;
  };
  infrastructure_health: {
    total: number;
    online: number;
    offline: number;
    unknown: number;
    insufficient_data_count: number;
    stale_count: number;
  };
  agents_integrations: {
    total_agents: number;
    online_agents: number;
    offline_agents: number;
    queued_jobs: number;
    running_jobs: number;
    failed_jobs: number;
    total_integrations: number;
    healthy_integrations: number;
    error_integrations: number;
  };
  performance_latency: {
    total_samples: number;
    points: Array<{
      hour_start: string;
      sample_count: number;
      avg_latency_ms: number | null;
      packet_loss_pct: number | null;
    }>;
  };
};

export function AdvancedDashboard({
  apiKey,
  revision,
  onNavigate,
}: {
  apiKey: string;
  revision: number;
  onNavigate: (page: 'Monitoring' | 'Incidents' | 'Network Agents' | 'Integrations') => void;
}) {
  const [widgets, setWidgets] = useState<WidgetConfig[]>([]);
  const [savedWidgets, setSavedWidgets] = useState<WidgetConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [layoutAvailable, setLayoutAvailable] = useState(false);
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [customized, setCustomized] = useState(false);
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState('');
  const [data, setData] = useState<WidgetsData | null>(null);

  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    Promise.all([
      fetch('/api/dashboard/layout', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? (r.json() as Promise<LayoutResponse>) : null,
      ),
      fetch('/api/dashboard/widgets-data', { signal: c.signal, headers, cache: 'no-store' }).then((r) =>
        r.ok ? (r.json() as Promise<WidgetsData>) : null,
      ),
    ])
      .then(([layout, widgetsData]) => {
        if (c.signal.aborted) return;
        if (layout && Array.isArray(layout.widgets)) {
          setWidgets(layout.widgets);
          setSavedWidgets(layout.widgets);
          setLayoutAvailable(true);
          setCatalog(Array.isArray(layout.catalog) ? layout.catalog : []);
          setCustomized(Boolean(layout.customized));
        }
        setData(widgetsData?.sla_incidents && widgetsData.infrastructure_health && widgetsData.agents_integrations && Array.isArray(widgetsData.performance_latency?.points) ? widgetsData : null);
      })
      .catch(() => { if (!c.signal.aborted) setData(null); })
      .finally(() => { if (!c.signal.aborted) setLoading(false); });
    return () => c.abort();
  }, [apiKey, revision]);

  if (!layoutAvailable && !data) return <section className="panel dashboard-state" aria-label="Operations dashboard status"><h2>Operations &amp; Analytics</h2><p role="status">{loading ? 'Loading dashboard…' : 'Dashboard data unavailable.'}</p></section>;

  function moveWidget(index: number, delta: -1 | 1) {
    const nextIdx = index + delta;
    if (nextIdx < 0 || nextIdx >= widgets.length) return;
    const copy = [...widgets];
    const [item] = copy.splice(index, 1);
    copy.splice(nextIdx, 0, item);
    setWidgets(copy);
  }

  function removeWidget(id: string) {
    setWidgets((cur) => cur.filter((w) => w.id !== id));
  }

  function addWidget(item: CatalogItem) {
    const nextId = `w-${item.type}-${Date.now().toString(36)}`;
    setWidgets((cur) => [...cur, { id: nextId, type: item.type, title: item.title, size: item.default_size }]);
  }

  async function saveLayout() {
    setSaving(true);
    setStatusMsg('');
    try {
      const r = await fetch('/api/dashboard/layout', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({ widgets }),
      });
      if (!r.ok) throw new Error(`Save failed (${r.status})`);
      const res = (await r.json()) as LayoutResponse;
      setWidgets(res.widgets);
      setSavedWidgets(res.widgets);
      setCustomized(true);
      setEditing(false);
      setStatusMsg('Dashboard layout saved.');
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : 'Failed to save layout');
    } finally {
      setSaving(false);
    }
  }

  async function resetLayout() {
    setSaving(true);
    setStatusMsg('');
    try {
      const r = await fetch('/api/dashboard/layout/reset', { method: 'POST', headers });
      if (!r.ok) throw new Error(`Reset failed (${r.status})`);
      const res = (await r.json()) as LayoutResponse;
      setWidgets(res.widgets);
      setSavedWidgets(res.widgets);
      setCustomized(false);
      setEditing(false);
      setStatusMsg('Dashboard layout reset to default.');
    } catch (e) {
      setStatusMsg(e instanceof Error ? e.message : 'Failed to reset layout');
    } finally {
      setSaving(false);
    }
  }

  const measuredLatency = data?.performance_latency.points.flatMap(point => point.avg_latency_ms === null ? [] : [point.avg_latency_ms]) ?? [];
  const peakLatency = measuredLatency.length ? Math.max(...measuredLatency) : null;
  const maxLatency = Math.max(1, peakLatency ?? 0);

  return (
    <section className="dashboard-widgets-section" aria-label="Operations Dashboard Widgets">
      <div className="panel-head dashboard-heading">
        <div>
          <h2>Operations &amp; Analytics</h2>
          <p>{customized ? 'Custom widget layout' : 'Default widget layout'}</p>
        </div>
        <div className="dashboard-actions">
          {editing ? (
            <>
              <button type="button" disabled={saving} onClick={() => void saveLayout()}>
                <Save size={15} /> {saving ? 'Saving...' : 'Save layout'}
              </button>
              <button type="button" disabled={saving} onClick={() => void resetLayout()}>
                <RotateCcw size={15} /> Reset
              </button>
              <button type="button" disabled={saving} onClick={() => { setWidgets(savedWidgets); setEditing(false); }}>
                Cancel
              </button>
            </>
          ) : (
            <button type="button" disabled={!layoutAvailable} onClick={() => setEditing(true)}>
              <SlidersHorizontal size={15} /> Customize dashboard
            </button>
          )}
        </div>
      </div>

      {statusMsg && (
        <p role="status" className="muted" style={{ marginBottom: 10 }}>
          {statusMsg}
        </p>
      )}

      {editing && catalog.length > 0 && (
        <div className="panel" style={{ marginBottom: 14 }}>
          <strong style={{ fontSize: 13 }}>Add widget</strong>
          <div className="actions" style={{ marginTop: 10 }}>
            {catalog.map((c) => {
              const alreadyAdded = widgets.some((w) => w.type === c.type);
              return (
                <button
                  key={c.type}
                  type="button"
                  disabled={alreadyAdded}
                  onClick={() => addWidget(c)}
                >
                  <Plus size={14} /> {c.title}{alreadyAdded ? ' (Added)' : ''}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {data && <small className="dashboard-timestamp">Updated {new Date(data.generated_at).toLocaleString()}</small>}
      {!data && <p role="status" className="notice">{loading ? 'Loading widget data…' : 'Widget data unavailable.'}</p>}
      {widgets.length === 0 && <p className="panel empty">No dashboard widgets configured. Customize the dashboard to add widgets.</p>}
      <div className="dashboard-widget-grid">
        {widgets.map((w, idx) => (
          <article
            key={w.id}
            className={`panel dashboard-widget ${w.size === 'lg' ? 'widget-span-2' : ''}`}
          >
            <div className="panel-head">
              <div>
                <h3>{w.title}</h3>
              </div>
              {editing && (
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    aria-label={`Move ${w.title} up`}
                    disabled={idx === 0}
                    onClick={() => moveWidget(idx, -1)}
                  >
                    <ArrowUp size={14} />
                  </button>
                  <button
                    type="button"
                    aria-label={`Move ${w.title} down`}
                    disabled={idx === widgets.length - 1}
                    onClick={() => moveWidget(idx, 1)}
                  >
                    <ArrowDown size={14} />
                  </button>
                  <button
                    type="button"
                    aria-label={`Remove ${w.title}`}
                    onClick={() => removeWidget(w.id)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              )}
            </div>

            {w.type === 'sla_incidents' && data && (
              <div className="freshness-mini-grid">
                <div className="freshness-tile">
                  <strong className={data.sla_incidents.avg_uptime_pct === null ? '' : 'green'}>
                    {data.sla_incidents.avg_uptime_pct !== null
                      ? `${data.sla_incidents.avg_uptime_pct.toFixed(2)}%`
                      : 'N/A'}
                  </strong>
                  <small>24h Avg Uptime</small>
                </div>
                <div className="freshness-tile">
                  <strong className={data.sla_incidents.open_incidents > 0 ? 'red' : 'green'}>
                    {data.sla_incidents.open_incidents}
                  </strong>
                  <small>Open incidents ({data.sla_incidents.critical_open} critical)</small>
                </div>
                <div className="freshness-tile">
                  <strong>{data.sla_incidents.sla_breached_count}</strong>
                  <small>SLA breached (24h)</small>
                </div>
                <div className="freshness-tile">
                  <strong>{data.sla_incidents.resolved_24h}</strong>
                  <small>Resolved (24h)</small>
                </div>
              </div>
            )}

            {w.type === 'agents_integrations' && data && (
              <div className="freshness-mini-grid">
                <div className="freshness-tile">
                  <strong
                    className={
                      data.agents_integrations.total_agents === 0
                        ? ''
                        : data.agents_integrations.online_agents === data.agents_integrations.total_agents
                          ? 'green'
                          : 'red'
                    }
                  >
                    {data.agents_integrations.online_agents}/{data.agents_integrations.total_agents}
                  </strong>
                  <small>Agents online</small>
                </div>
                <div className="freshness-tile">
                  <strong>
                    {data.agents_integrations.queued_jobs + data.agents_integrations.running_jobs}
                  </strong>
                  <small>Active queue ({data.agents_integrations.failed_jobs} failed)</small>
                </div>
                <div className="freshness-tile">
                  <strong>
                    {data.agents_integrations.healthy_integrations}/{data.agents_integrations.total_integrations}
                  </strong>
                  <small>Integrations healthy</small>
                </div>
                <div className="freshness-tile">
                  <button type="button" onClick={() => onNavigate('Integrations')}>
                    <Cpu size={14} /> Open Integrations
                  </button>
                </div>
              </div>
            )}

            {w.type === 'infrastructure_health' && data && (
              <div className="freshness-mini-grid">
                <div className="freshness-tile">
                  <strong className="green">{data.infrastructure_health.online}</strong>
                  <small>Online / {data.infrastructure_health.total} total</small>
                </div>
                <div className="freshness-tile">
                  <strong className={data.infrastructure_health.offline > 0 ? 'red' : ''}>
                    {data.infrastructure_health.offline}
                  </strong>
                  <small>Offline devices</small>
                </div>
                <div className="freshness-tile">
                  <strong>{data.infrastructure_health.stale_count}</strong>
                  <small>Stale checks</small>
                </div>
                <div className="freshness-tile">
                  <strong>{data.infrastructure_health.insufficient_data_count}</strong>
                  <small>Insufficient data</small>
                </div>
              </div>
            )}

            {w.type === 'performance_latency' && data && (
              <div style={{ marginTop: 12 }}>
                {data.performance_latency.points.length === 0 ? (
                  <p className="empty">No 24h latency samples recorded yet.</p>
                ) : (
                  <>
                    <div className="perf-chart-wrap">
                      <div className="perf-y-axis">
                        <span>{Number(maxLatency.toFixed(1))} ms</span>
                        <span>{Number((maxLatency / 2).toFixed(1))} ms</span>
                        <span>0 ms</span>
                      </div>
                      <div className="perf-bar-chart" role="img" aria-label="24h average latency trend">
                        {data.performance_latency.points.map((pt) => {
                          const lat = pt.avg_latency_ms;
                          const pct = lat === null ? 0 : (lat / maxLatency) * 100;
                          const label = `${new Date(pt.hour_start).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}: ${lat === null ? 'No latency measurement' : `${lat.toFixed(1)} ms`} (${pt.sample_count} samples, ${pt.packet_loss_pct === null ? 'loss unavailable' : `${pt.packet_loss_pct}% loss`})`;
                          return (
                            <div key={pt.hour_start} className={`perf-bar-col${lat === null ? ' missing' : lat === 0 ? ' zero' : ''}`} title={label} tabIndex={0} aria-label={label}>
                              {lat !== null && <div className="perf-bar" style={{ height: `${pct}%` }} />}
                              <span className="perf-tooltip">{label}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                    <small style={{ marginTop: 8 }}>
                      {data.performance_latency.total_samples} samples across {data.performance_latency.points.length} hourly bucket(s) (peak {peakLatency === null ? 'unavailable' : `${peakLatency.toFixed(1)} ms`})
                    </small>
                    {data.performance_latency.points.some(point => point.avg_latency_ms === null) && <small className="perf-missing-legend">Hatched columns indicate missing latency measurements.</small>}
                  </>
                )}
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
