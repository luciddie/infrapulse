import { useEffect, useState } from 'react';
import { Building2, Check, Plus, RefreshCw } from 'lucide-react';

export type SiteSummaryItem = {
  id: number;
  site_uid: string;
  code: string;
  name: string;
  timezone: string;
  cidr_blocks: string[];
  sla_target_pct: number;
  contact_info: string | null;
  status: 'active' | 'maintenance' | 'archived';
  notes: string | null;
  devices_total: number;
  devices_online: number;
  devices_offline: number;
  devices_unknown: number;
  open_incidents: number;
  agents_total: number;
  agents_online: number;
  integrations_total: number;
};

export function SitesPage({
  apiKey,
  revision,
  activeSiteId,
  isAdmin,
  onSelectSite,
  onSitesChanged,
}: {
  apiKey: string;
  revision: number;
  activeSiteId: number | null;
  isAdmin: boolean;
  onSelectSite: (siteId: number | null) => void;
  onSitesChanged: () => void;
}) {
  const [sites, setSites] = useState<SiteSummaryItem[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [timezone, setTimezone] = useState('UTC');
  const [cidrs, setCidrs] = useState('');
  const [slaTarget, setSlaTarget] = useState('99.9');
  const [contactInfo, setContactInfo] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [localRev, setLocalRev] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    setBusy(true);
    fetch('/api/sites/summary', {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => {
        if (!r.ok) throw new Error(`Failed to load sites (${r.status})`);
        return r.json();
      })
      .then((data: { sites: SiteSummaryItem[] }) => {
        if (!c.signal.aborted) {
          setSites(data.sites ?? []);
          setError('');
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setError(e instanceof Error ? e.message : 'Failed to load sites');
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim() || submitting) return;
    setSubmitting(true);
    setError('');
    try {
      const cidr_blocks = cidrs
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const resp = await fetch('/api/sites', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({
          name: name.trim(),
          code: code.trim() || undefined,
          timezone: timezone.trim() || 'UTC',
          cidr_blocks,
          sla_target_pct: Number(slaTarget) || 99.9,
          contact_info: contactInfo.trim() || undefined,
        }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.detail || `Create failed (${resp.status})`);
      }
      setName('');
      setCode('');
      setCidrs('');
      setContactInfo('');
      setShowCreate(false);
      setLocalRev((n) => n + 1);
      onSitesChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create site');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="workspace-stack">
      <div className="hero">
        <span className="eyebrow">CORE / MULTI-SITE OVERVIEW</span>
        <h1>Sites</h1>
        <p>Manage isolated sites, overlapping subnets, regional SLA targets, and operational scope.</p>
      </div>

      {error && <p role="alert" className="notice">{error}</p>}

      <div className="panel">
        <div className="panel-head">
          <div>
            <h2>Site Directory ({sites.length})</h2>
            <p>Select a site to scope Overview, Inventory, Discovery, Monitoring, and Reports.</p>
          </div>
          <div className="actions">
            {activeSiteId !== null && (
              <button type="button" onClick={() => onSelectSite(null)}>
                Show all sites
              </button>
            )}
            {isAdmin && (
              <button type="button" onClick={() => setShowCreate((v) => !v)}>
                <Plus size={15} /> {showCreate ? 'Close' : 'Add site'}
              </button>
            )}
            <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
              <RefreshCw size={15} /> Refresh
            </button>
          </div>
        </div>

        {showCreate && isAdmin && (
          <form className="monitoring-form-grid" onSubmit={(e) => void handleCreate(e)}>
            <h3>Register Site</h3>
            <div className="monitoring-fields-grid">
              <label>
                Site name
                <input required placeholder="North Campus" value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <label>
                Code (slug)
                <input placeholder="north-campus" value={code} onChange={(e) => setCode(e.target.value)} />
              </label>
              <label>
                Timezone
                <input value={timezone} onChange={(e) => setTimezone(e.target.value)} />
              </label>
              <label>
                CIDR blocks (comma-separated)
                <input placeholder="192.0.2.0/24" value={cidrs} onChange={(e) => setCidrs(e.target.value)} />
              </label>
              <label>
                SLA target (%)
                <input type="number" step="0.1" min="1" max="100" value={slaTarget} onChange={(e) => setSlaTarget(e.target.value)} />
              </label>
              <label>
                Contact
                <input placeholder="noc@example.invalid" value={contactInfo} onChange={(e) => setContactInfo(e.target.value)} />
              </label>
            </div>
            <div className="actions" style={{ marginTop: 14 }}>
              <button type="submit" disabled={submitting}>
                {submitting ? 'Creating...' : 'Create site'}
              </button>
            </div>
          </form>
        )}

        {busy && <p role="status" className="muted" style={{ marginTop: 14 }}>Loading sites...</p>}

        {!busy && sites.length === 0 && (
          <p className="empty">No sites configured yet. Add a site or import devices with site metadata.</p>
        )}

        {sites.length > 0 && (
          <div className="sites-grid">
            {sites.map((s) => {
              const selected = activeSiteId === s.id;
              return (
                <article key={s.id} className={`panel site-card${selected ? ' selected' : ''}`}>
                  <div className="panel-head">
                    <div>
                      <h3>
                        <Building2 size={16} /> {s.name}
                      </h3>
                      <small className="muted">
                        {s.code} · {s.timezone} · SLA {s.sla_target_pct}%
                      </small>
                    </div>
                    <span className={`status-pill ${s.status === 'active' ? 'online' : 'unknown'}`}>
                      {s.status}
                    </span>
                  </div>

                  <div className="freshness-mini-grid">
                    <div className="freshness-tile">
                      <strong>{s.devices_total}</strong>
                      <small>Devices ({s.devices_online} online)</small>
                    </div>
                    <div className="freshness-tile">
                      <strong className={s.open_incidents > 0 ? 'red' : 'green'}>{s.open_incidents}</strong>
                      <small>Open incidents</small>
                    </div>
                    <div className="freshness-tile">
                      <strong>{s.agents_online}/{s.agents_total}</strong>
                      <small>Agents online</small>
                    </div>
                    <div className="freshness-tile">
                      <strong>{s.integrations_total}</strong>
                      <small>Integrations</small>
                    </div>
                  </div>

                  {s.cidr_blocks.length > 0 && (
                    <small className="muted">CIDRs: {s.cidr_blocks.join(', ')}</small>
                  )}

                  <div className="actions" style={{ marginTop: 12 }}>
                    <button
                      type="button"
                      className={selected ? 'active' : ''}
                      onClick={() => onSelectSite(selected ? null : s.id)}
                    >
                      {selected ? <><Check size={14} /> Active scope</> : 'Select site scope'}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
