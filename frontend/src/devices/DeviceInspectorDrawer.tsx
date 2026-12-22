import React, { useEffect, useState } from 'react';
import { Check, Copy, Server, X } from 'lucide-react';

type InspectorDevice = {
  id: number;
  device_uid?: string;
  ip_address: string;
  hostname: string | null;
  display_name?: string | null;
  vendor: string | null;
  mac_address: string | null;
  status: string;
  category?: string | null;
  site?: string | null;
  location?: string | null;
  floor?: string | null;
  zone?: string | null;
  asset_tag?: string | null;
  notes?: string | null;
  first_seen?: string | null;
  last_seen: string | null;
  updated_at?: string | null;
};

type DetailsBundle = {
  device_id: number;
  interfaces: Array<{
    id: number;
    name: string;
    mac_address: string | null;
    admin_status: string;
    oper_status: string;
    speed_bps: number | null;
  }>;
  connections: Array<{
    protocol: string;
    local_port: string;
    remote_name: string;
    remote_port: string;
  }>;
  incidents: Array<{
    id: number;
    status: string;
    severity: string;
    reason: string;
    started_at: string | null;
    resolved_at: string | null;
    acknowledged_by: string | null;
  }>;
};

function fmtDate(iso?: string | null): string {
  if (!iso) return 'Unknown';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

export function DeviceInspectorDrawer({
  device,
  apiKey,
  revision,
  onClose,
  onViewMonitoring,
  onOpenDiagnostics,
  renderIntelligence,
  renderEditor,
  renderAuditHistory,
  renderNetworkHistory,
}: {
  device: InspectorDevice;
  apiKey: string;
  revision: number;
  onClose: () => void;
  onViewMonitoring: () => void;
  onOpenDiagnostics: () => void;
  renderIntelligence: () => React.ReactNode;
  renderEditor: () => React.ReactNode;
  renderAuditHistory: () => React.ReactNode;
  renderNetworkHistory: () => React.ReactNode;
}) {
  const [tab, setTab] = useState<'overview' | 'network' | 'history' | 'incidents'>('overview');
  const [bundle, setBundle] = useState<DetailsBundle | null>(null);
  const [bundleStatus, setBundleStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [copiedUid, setCopiedUid] = useState(false);
  const [deviceChanges, setDeviceChanges] = useState<Array<{ id: number; event_type: string; severity: string; summary: string; created_at: string | null }>>([]);

  useEffect(() => {
    setTab('overview');
    setBundle(null);
    setBundleStatus('loading');
    const c = new AbortController();
    fetch(`/api/devices/${device.id}/details-bundle`, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => {
        if (!r.ok) throw new Error('Device details unavailable');
        return r.json() as Promise<DetailsBundle>;
      })
      .then((res) => {
        if (c.signal.aborted) return;
        if (res.device_id !== device.id) throw new Error('Unexpected device details');
        setBundle(res);
        setBundleStatus('ready');
      })
      .catch(() => {
        if (!c.signal.aborted) setBundleStatus('error');
      });
    return () => c.abort();
  }, [device.id, apiKey, revision]);

  useEffect(() => {
    if (tab !== 'history') return;
    const c = new AbortController();
    fetch(`/api/devices/${device.id}/changes?limit=20`, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : { changes: [] }))
      .then((d: { changes?: Array<{ id: number; event_type: string; severity: string; summary: string; created_at: string | null }> }) => {
        if (!c.signal.aborted) setDeviceChanges(d.changes ?? []);
      })
      .catch(() => {});
    return () => c.abort();
  }, [tab, device.id, apiKey, revision]);

  async function copyUid() {
    if (!device.device_uid) return;
    try {
      await navigator.clipboard?.writeText(device.device_uid);
      setCopiedUid(true);
      setTimeout(() => setCopiedUid(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  }

  useEffect(() => {
    if (tab !== 'history') return;
    const c = new AbortController();
    fetch(`/api/devices/${device.id}/changes?limit=20`, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : { changes: [] }))
      .then((d: { changes?: Array<{ id: number; event_type: string; severity: string; summary: string; created_at: string | null }> }) => {
        if (!c.signal.aborted) setDeviceChanges(d.changes ?? []);
      })
      .catch(() => {});
    return () => c.abort();
  }, [tab, device.id, apiKey, revision]);

  return (
    <>
      <div className="inspector-backdrop" onClick={onClose} aria-hidden="true" />
      <section className="inspector panel" aria-label="Device details">
        <div className="panel-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Server size={24} />
            <div>
              <span className="eyebrow" style={{ display: 'block', marginBottom: 2 }}>Device details</span>
              <h2>{device.display_name || device.hostname || device.ip_address}</h2>
            </div>
          </div>
          <button type="button" aria-label="Close details" onClick={onClose}>
            <X size={19} />
          </button>
        </div>

        <div className="inspector-tabs" role="tablist" aria-label="Device inspector sections">
          <button type="button" role="tab" aria-selected={tab === 'overview'} className={tab === 'overview' ? 'active' : ''} onClick={() => setTab('overview')}>
            Overview
          </button>
          <button type="button" role="tab" aria-selected={tab === 'network'} className={tab === 'network' ? 'active' : ''} onClick={() => setTab('network')}>
            Network
          </button>
          <button type="button" role="tab" aria-selected={tab === 'history'} className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>
            History
          </button>
          <button type="button" role="tab" aria-selected={tab === 'incidents'} className={tab === 'incidents' ? 'active' : ''} onClick={() => setTab('incidents')}>
            Incidents{Array.isArray(bundle?.incidents) && bundle.incidents.length > 0 ? ` (${bundle.incidents.length})` : ''}
          </button>
        </div>

        {tab === 'overview' && (
          <>
            <dl>
              <dt>Device UID</dt>
              <dd style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontFamily: 'ui-monospace, monospace', fontSize: 12 }}>{device.device_uid ?? 'Unknown'}</span>
                {device.device_uid && (
                  <button type="button" className="btn-compact" aria-label="Copy Device UID" onClick={() => void copyUid()}>
                    {copiedUid ? <Check size={13} /> : <Copy size={13} />}
                  </button>
                )}
              </dd>
              <dt>IP address</dt>
              <dd>{device.ip_address}</dd>
              <dt>Hostname</dt>
              <dd>{device.hostname ?? 'Unknown'}</dd>
              <dt>MAC</dt>
              <dd>{device.mac_address ?? 'Unknown'}</dd>
              <dt>Vendor</dt>
              <dd>{device.vendor ?? 'Unknown'}</dd>
              <dt>Status</dt>
              <dd>
                <span className={`status-pill ${device.status === 'online' ? 'online' : device.status === 'offline' ? 'offline' : 'unknown'}`}>
                  {device.status}
                </span>
              </dd>
              <dt>First seen</dt>
              <dd>{fmtDate(device.first_seen)}</dd>
              <dt>Last seen</dt>
              <dd>{fmtDate(device.last_seen)}</dd>
              <dt>Updated</dt>
              <dd>{fmtDate(device.updated_at)}</dd>
            </dl>
            {renderIntelligence()}
            {renderEditor()}
          </>
        )}

        {(tab === 'network' || tab === 'incidents') && bundleStatus === 'loading' && (
          <p role="status" className="muted">Loading device details…</p>
        )}
        {(tab === 'network' || tab === 'incidents') && bundleStatus === 'error' && (
          <p role="alert" className="notice">Device details are unavailable. Try reopening the device.</p>
        )}

        {tab === 'network' && bundleStatus === 'ready' && (
          <div style={{ display: 'grid', gap: 14 }}>
            <div>
              <h3>Interfaces ({Array.isArray(bundle?.interfaces) ? bundle.interfaces.length : 0})</h3>
              {!Array.isArray(bundle?.interfaces) || bundle.interfaces.length === 0 ? (
                <p className="muted">No interfaces recorded.</p>
              ) : (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Port</th>
                        <th>Oper</th>
                        <th>MAC</th>
                      </tr>
                    </thead>
                    <tbody>
                      {bundle.interfaces.map((i) => (
                        <tr key={i.id}>
                          <td>{i.name}</td>
                          <td>{i.oper_status}</td>
                          <td>{i.mac_address ?? '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
            <div>
              <h3>Connections ({Array.isArray(bundle?.connections) ? bundle.connections.length : 0})</h3>
              {!Array.isArray(bundle?.connections) || bundle.connections.length === 0 ? (
                <p className="muted">No L2 neighbor connections recorded.</p>
              ) : (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Local</th>
                        <th>Remote</th>
                        <th>Proto</th>
                      </tr>
                    </thead>
                    <tbody>
                      {bundle.connections.map((c, idx) => (
                        <tr key={idx}>
                          <td>{c.local_port}</td>
                          <td>{c.remote_name} ({c.remote_port})</td>
                          <td>{c.protocol}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
        {tab === 'network' && renderNetworkHistory()}

        {tab === 'history' && (
          <div style={{ display: 'grid', gap: 12 }}>
            <div className="device-audit">
              <h3>Device Change Timeline ({deviceChanges.length})</h3>
              {deviceChanges.length === 0 ? (
                <p className="muted">No unified infrastructure changes recorded for this device.</p>
              ) : (
                deviceChanges.map((ch) => (
                  <article className="audit-entry" key={ch.id}>
                    <strong>{ch.event_type}</strong>
                    <small>{fmtDate(ch.created_at)} · {ch.severity}</small>
                    <p>{ch.summary}</p>
                  </article>
                ))
              )}
            </div>
            {renderAuditHistory()}
            {renderNetworkHistory()}
          </div>
        )}

        {tab === 'incidents' && bundleStatus === 'ready' && (
          <div style={{ display: 'grid', gap: 10 }}>
            <h3>Associated Incidents ({Array.isArray(bundle?.incidents) ? bundle.incidents.length : 0})</h3>
            {!Array.isArray(bundle?.incidents) || bundle.incidents.length === 0 ? (
              <p className="muted">No incidents recorded for this device.</p>
            ) : (
              bundle.incidents.map((inc) => (
                <article key={inc.id} className="panel" style={{ padding: 12 }}>
                  <div className="panel-head">
                    <strong>#{inc.id} · {inc.severity}</strong>
                    <span className={`status-pill ${inc.status === 'open' ? 'offline' : 'online'}`}>{inc.status}</span>
                  </div>
                  <p style={{ marginTop: 6 }}>{inc.reason}</p>
                  <small>{fmtDate(inc.started_at)}</small>
                </article>
              ))
            )}
          </div>
        )}

        <div style={{ display: 'grid', gap: 8, marginTop: 14 }}>
          <button type="button" className="detail-action" onClick={onViewMonitoring}>
            View health history
          </button>
          <button type="button" className="detail-action" disabled={!device.device_uid} onClick={onOpenDiagnostics}>
            Open diagnostics
          </button>
        </div>
      </section>
    </>
  );
}
