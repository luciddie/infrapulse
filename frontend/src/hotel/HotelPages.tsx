import React, { useEffect, useState } from 'react';
import { Bell, Building2, Check, FileText, Network, Phone, RefreshCw, Router, Server, Tv, Upload, Wifi } from 'lucide-react';
import { MikroTikPanel } from '../integrations/MikroTikPanel';
import { SwitchCollectorsPanel } from '../integrations/SwitchCollectorsPanel';
import { IntegrationCenterPanel } from '../integrations/IntegrationCenterPanel';
import { NotificationRulesPanel } from '../notifications/NotificationRulesPanel';

type RoomDevice = {
  id: number;
  role: string;
  mac_address: string | null;
  device_id: number | null;
  ip_address: string | null;
  hostname: string | null;
  vendor: string | null;
  status: string;
  last_seen: string | null;
  switch_ip: string | null;
  switch_port: string | null;
  source: string;
  notes: string | null;
};

type HotelRoom = {
  id: number;
  hotel_name: string;
  building: string;
  section: string | null;
  floor: string;
  room_number: string;
  zone: string | null;
  notes: string | null;
  devices: RoomDevice[];
};

export function HotelRoomsPage({
  apiKey,
  revision,
}: {
  apiKey: string;
  revision: number;
}) {
  const [rooms, setRooms] = useState<HotelRoom[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState('');
  const [floor, setFloor] = useState('');
  const [csvText, setCsvText] = useState('');
  const [busy, setBusy] = useState(true);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [localRev, setLocalRev] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    const params = new URLSearchParams({ limit: '100' });
    if (search.trim()) params.set('q', search.trim());
    if (floor.trim()) params.set('floor', floor.trim());
    fetch('/api/hotel/rooms?' + params, {
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      signal: c.signal,
      cache: 'no-store',
    })
      .then((r) => {
        if (!r.ok) throw new Error(`Failed to load rooms (${r.status})`);
        return r.json();
      })
      .then((d: { total: number; rooms: HotelRoom[] }) => {
        if (!c.signal.aborted) {
          setRooms(d.rooms);
          setTotal(d.total);
          setErr('');
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setErr(e instanceof Error ? e.message : 'Failed to load rooms');
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });
    return () => c.abort();
  }, [apiKey, revision, localRev, search, floor]);

  async function importCsv(e: React.FormEvent) {
    e.preventDefault();
    if (!csvText.trim()) return;
    setErr('');
    setMsg('');
    try {
      const resp = await fetch('/api/hotel/import', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({ csv_content: csvText }),
      });
      if (!resp.ok) throw new Error(`Import failed (${resp.status})`);
      const d = await resp.json();
      setMsg(
        `Imported ${d.rows_processed} rows across ${d.rooms_count} rooms (MAC bindings resolved: ${d.mac_bindings_resolved}).`
      );
      setCsvText('');
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Import failed');
    }
  }

  async function bindMacs() {
    setErr('');
    setMsg('');
    try {
      const resp = await fetch('/api/hotel/bind-macs', {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      if (!resp.ok) throw new Error(`Bind failed (${resp.status})`);
      const d = await resp.json();
      setMsg(`Resolved ${d.mac_bindings_resolved} pending MAC-to-room bindings.`);
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Bind failed');
    }
  }

  return (
    <section className="workspace-stack">
      <div className="hero">
        <span className="eyebrow">SITE / HOTEL ROOM MAPPING</span>
        <h1>Hotel Rooms</h1>
        <p>
          Hierarchy: Hotel / Building / Section / Floor / Room / Zone / Device. Bindings use
          confirmed MAC addresses and switch ports.
        </p>
      </div>
      {err && <p role="alert" className="notice">{err}</p>}
      {msg && <p role="status" className="panel">{msg}</p>}

      <div className="panel inventory-tools">
        <label>
          Room search
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="e.g. 305"
          />
        </label>
        <label>
          Floor
          <input value={floor} onChange={(e) => setFloor(e.target.value)} placeholder="e.g. 3" />
        </label>
        <button type="button" onClick={() => void bindMacs()}>
          <Check size={15} /> Bind MACs to rooms
        </button>
        <button type="button" onClick={() => setLocalRev((n) => n + 1)}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      <form className="panel settings hotel-import-panel" onSubmit={importCsv}>
        <h2>
          <Upload size={18} /> Import Room Equipment Registry (CSV)
        </h2>
        <p>
          Columns: <code className="csv-column-list">hotel,building,section,floor,room_number,zone,role,mac_address,switch_ip,switch_port,notes</code>
        </p>
        <textarea
          rows={4}
          value={csvText}
          onChange={(e) => setCsvText(e.target.value)}
          placeholder="Site-1,Main,A,3,305,Guest Room,tv,02:00:00:00:00:02,192.0.2.90,Gi1/0/6,Room TV"
        />
        <button type="submit" disabled={!csvText.trim()}>
          Import CSV Registry
        </button>
      </form>

      <section className="panel workspace-table">
        <h2>Mapped Rooms ({total})</h2>
        {busy && rooms.length === 0 ? (
          <p role="status">Loading rooms...</p>
        ) : rooms.length === 0 ? (
          <p className="empty">No rooms mapped yet. Import a CSV registry above.</p>
        ) : (
          <div className="device-grid">
            {rooms.map((r) => (
              <article className="panel device" key={r.id}>
                <Building2 size={22} />
                <strong>
                  Room {r.room_number} ({r.building})
                </strong>
                <span>
                  Floor {r.floor} {r.section ? `/ Sec ${r.section}` : ''} {r.zone ? `/ ${r.zone}` : ''}
                </span>
                {r.devices.length === 0 ? (
                  <small>No assigned equipment</small>
                ) : (
                  r.devices.map((d) => (
                    <small key={d.id}>
                      [{d.role}] {d.ip_address ?? d.mac_address ?? 'unlinked'} ({d.status})
                      {d.switch_port ? ` @ ${d.switch_ip ?? 'sw'}:${d.switch_port}` : ''}
                    </small>
                  ))
                )}
              </article>
            ))}
          </div>
        )}
      </section>
    </section>
  );
}

export function CategoryFleetPage({
  title,
  category,
  apiKey,
  revision,
  onChanged,
}: {
  title: string;
  category: string;
  apiKey: string;
  revision: number;
  onChanged: () => void;
}) {
  const [devices, setDevices] = useState<Array<Record<string, unknown>>>([]);
  const [tvCandidates, setTvCandidates] = useState<{
    confirmed: number;
    probable: number;
    unidentified: number;
    candidates: Array<{
      device_id: number;
      ip_address: string;
      mac_address: string | null;
      vendor: string | null;
      tv_state: string;
      confidence?: number;
      switch_ip?: string | null;
      switch_port?: string | null;
      room_number?: string | null;
      evidence: Array<{ signal: string; value: string; weight: string }>;
    }>;
  } | null>(null);
  const [busy, setBusy] = useState(true);
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');

  useEffect(() => {
    const c = new AbortController();
    const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
    const fetches: Array<Promise<void>> = [
      fetch('/api/devices?limit=500&category=' + encodeURIComponent(category), {
        headers,
        signal: c.signal,
        cache: 'no-store',
      })
        .then((r) => {
          if (!r.ok) throw new Error(`Failed to load ${title} (${r.status})`);
          return r.json();
        })
        .then((d: { devices: Array<Record<string, unknown>> }) => {
          if (!c.signal.aborted) {
            setDevices(d.devices);
            setErr('');
          }
        }),
    ];
    if (category === 'Smart TV') {
      fetches.push(
        fetch('/api/hotel/sber-tv-candidates', { headers, signal: c.signal, cache: 'no-store' })
          .then((r) => (r.ok ? r.json() : null))
          .then((d) => {
            if (!c.signal.aborted && d) setTvCandidates(d);
          })
      );
    } else {
      setTvCandidates(null);
    }
    Promise.all(fetches)
      .catch((e) => {
        if (!c.signal.aborted) setErr(e instanceof Error ? e.message : 'Load failed');
      })
      .finally(() => {
        if (!c.signal.aborted) setBusy(false);
      });
    return () => c.abort();
  }, [category, title, apiKey, revision]);

  async function runClassify() {
    setErr('');
    setMsg('');
    try {
      const resp = await fetch('/api/devices/classify', {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      if (!resp.ok) throw new Error(`Classification failed (${resp.status})`);
      const d = await resp.json();
      setMsg(`Classified inventory: ${d.updated} updated, ${d.skipped_manual} manual preserved.`);
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Classification failed');
    }
  }

  async function confirmSberTv(deviceId: number) {
    setErr('');
    setMsg('');
    try {
      const resp = await fetch(`/api/devices/${deviceId}/classification`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({ category: 'Smart TV', device_model: 'Sber TV' }),
      });
      if (!resp.ok) throw new Error(`Confirmation failed (${resp.status})`);
      setMsg(`Confirmed device #${deviceId} as Sber TV (manual override saved).`);
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Confirmation failed');
    }
  }

  const Icon =
    category === 'Managed Switch'
      ? Network
      : category === 'Access Point'
        ? Wifi
        : category === 'IP Phone'
          ? Phone
          : category === 'Smart TV'
            ? Tv
            : Server;

  return (
    <section className="workspace-stack">
      <div className="hero">
        <span className="eyebrow">INFRASTRUCTURE / FLEET INVENTORY</span>
        <h1>{title}</h1>
        <p>Filtered live view for category: {category}</p>
      </div>
      {err && <p role="alert" className="notice">{err}</p>}
      {msg && <p role="status" className="panel">{msg}</p>}
      <div className="panel inventory-tools">
        <button type="button" onClick={() => void runClassify()}>
          <Icon size={15} /> Run Device Intelligence Classifier
        </button>
      </div>
      <section className="panel workspace-table">
        <h2>
          {title} ({devices.length})
        </h2>
        {busy && devices.length === 0 ? (
          <p role="status">Loading {title}...</p>
        ) : devices.length === 0 ? (
          <p className="empty">No {title.toLowerCase()} matched yet. Run Device Intelligence Classifier to classify discovered OUI/hostnames.</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>IP</th>
                  <th>Hostname / Name</th>
                  <th>MAC</th>
                  <th>Vendor</th>
                  <th>Status</th>
                  <th>Location</th>
                </tr>
              </thead>
              <tbody>
                {devices.map((d) => (
                  <tr key={String(d.id)}>
                    <td>{String(d.ip_address ?? '-')}</td>
                    <td>{String(d.display_name || d.hostname || '-')}</td>
                    <td>{String(d.mac_address ?? '-')}</td>
                    <td>{String(d.vendor ?? '-')}</td>
                    <td>{String(d.status ?? '-')}</td>
                    <td>{String(d.location ?? '-')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {tvCandidates && (
        <section className="panel workspace-table">
          <h2>
            Sber TV Identification Evidence (Confirmed: {tvCandidates.confirmed} / Probable:{' '}
            {tvCandidates.probable} / Unidentified: {tvCandidates.unidentified})
          </h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>IP</th>
                  <th>MAC</th>
                  <th>Manufacturer</th>
                  <th>Switch</th>
                  <th>Port</th>
                  <th>Room</th>
                  <th>State</th>
                  <th>Confidence</th>
                  <th>Evidence</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {tvCandidates.candidates.slice(0, 50).map((c) => (
                  <tr key={c.device_id}>
                    <td>{c.ip_address}</td>
                    <td>{c.mac_address ?? '-'}</td>
                    <td>{c.vendor ?? '-'}</td>
                    <td>{c.switch_ip ?? '-'}</td>
                    <td>{c.switch_port ?? '-'}</td>
                    <td>{c.room_number ?? '-'}</td>
                    <td>{c.tv_state}</td>
                    <td>{c.confidence !== undefined ? `${Math.round(c.confidence * 100)}%` : '-'}</td>
                    <td>
                      {c.evidence.length
                        ? c.evidence.map((e) => `${e.signal}:${e.value}`).join(', ')
                        : 'No TV signals'}
                    </td>
                    <td>
                      {c.tv_state !== 'Confirmed TV' && (
                        <button type="button" onClick={() => void confirmSberTv(c.device_id)}>
                          Confirm TV
                        </button>
                      )}
                    </td>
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

export function IntegrationsPage({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [statusData, setStatusData] = useState<Record<string, unknown> | null>(null);
  const [chains, setChains] = useState<Array<Record<string, unknown>>>([]);
  const [findings, setFindings] = useState<Array<Record<string, unknown>>>([]);
  const [cudyJson, setCudyJson] = useState('');
  const [channels, setChannels] = useState<Array<Record<string, unknown>>>([]);
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [probeHost, setProbeHost] = useState('192.168.1.1');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [localRev, setLocalRev] = useState(0);

  useEffect(() => {
    const c = new AbortController();
    const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};
    Promise.all([
      fetch('/api/integrations/status', { headers, signal: c.signal }).then((r) => r.json()),
      fetch('/api/topology/chains', { headers, signal: c.signal }).then((r) => r.json()),
      fetch('/api/segmentation/findings', { headers, signal: c.signal }).then((r) => r.json()),
      fetch('/api/notifications/channels', { headers, signal: c.signal }).then((r) => r.json()),
      fetch('/api/notifications/history?limit=20', { headers, signal: c.signal }).then((r) => r.json()),
    ])
      .then(([st, chs, seg, ch, hi]) => {
        if (!c.signal.aborted) {
          setStatusData(st);
          setChains(chs.chains ?? []);
          setFindings(seg.findings ?? []);
          setChannels(ch.channels ?? []);
          setHistory(hi.notifications ?? []);
        }
      })
      .catch((e) => {
        if (!c.signal.aborted) setErr(e instanceof Error ? e.message : 'Failed to load integrations');
      });
    return () => c.abort();
  }, [apiKey, revision, localRev]);

  async function importCudyJson(e: React.FormEvent) {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const parsed = JSON.parse(cudyJson);
      const aps = Array.isArray(parsed) ? parsed : parsed.aps;
      if (!Array.isArray(aps)) throw new Error('Expected JSON array or {"aps": [...]}');
      const resp = await fetch('/api/integrations/cudy/import', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({ aps }),
      });
      if (!resp.ok) throw new Error(`Cudy import failed (${resp.status})`);
      const d = await resp.json();
      setMsg(`Imported ${d.imported_aps} Cudy APs (${d.matched_devices} matched by MAC).`);
      setCudyJson('');
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Cudy import failed');
    }
  }

  async function resolveFinding(findingId: string) {
    setErr('');
    try {
      const resp = await fetch(`/api/segmentation/findings/${encodeURIComponent(findingId)}/resolve`, {
        method: 'POST',
        headers: apiKey ? { 'X-API-Key': apiKey } : {},
      });
      if (!resp.ok) throw new Error(`Resolve failed (${resp.status})`);
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Resolve failed');
    }
  }

  async function testReadOnlyScope(e: React.FormEvent) {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      const resp = await fetch('/api/integrations/probe-readonly', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({ host: probeHost.trim() }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.detail || `Scope check failed (${resp.status})`);
      }
      const d = await resp.json();
      setMsg(`Read-only policy verified for ${d.host}: ${d.note}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Scope check failed');
    }
  }

  async function sendTestNotification() {
    setMsg('');
    setErr('');
    try {
      const resp = await fetch('/api/notifications/test', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(apiKey ? { 'X-API-Key': apiKey } : {}),
        },
        body: JSON.stringify({
          channel: 'internal',
          event_type: 'device_offline',
          title: 'InfraPulse NOC Dry-Run',
          message: 'Test notification verified',
          dry_run: true,
        }),
      });
      if (!resp.ok) throw new Error(`Test failed (${resp.status})`);
      const d = await resp.json();
      setMsg(`Test notification status: ${d.notification?.status}`);
      setLocalRev((n) => n + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Test failed');
    }
  }

  return (
    <section className="workspace-stack">
      <div className="hero">
        <span className="eyebrow">INFRASTRUCTURE / INTEGRATIONS &amp; NOTIFICATIONS</span>
        <h1>Integrations</h1>
        <p>Read-only MikroTik, ORIGO, SNMP/LLDP/FDB collectors, and Notifications Center.</p>
      </div>
      {err && <p role="alert" className="notice">{err}</p>}
      {msg && <p role="status" className="panel">{msg}</p>}
      <IntegrationCenterPanel apiKey={apiKey} revision={revision} />
      <MikroTikPanel apiKey={apiKey} revision={revision} />
      <SwitchCollectorsPanel apiKey={apiKey} revision={revision} />

      <div className="overview-grid">
        <section className="panel settings">
          <h2>
            <Router size={18} /> MikroTik & ORIGO Read-Only Status
          </h2>
          <form onSubmit={testReadOnlyScope}>
            <label>
              Verify read-only policy target IP
              <input value={probeHost} onChange={(e) => setProbeHost(e.target.value)} />
            </label>
            <button type="submit">Test Read-Only Scope</button>
          </form>
          <details className="raw-json-details" open>
            <summary>Raw Integration Status JSON</summary>
            <pre style={{ overflowX: 'auto' }}>{JSON.stringify(statusData ?? {}, null, 2)}</pre>
          </details>
          <h3>Confirmed Topology Chains ({chains.length})</h3>
          {chains.length === 0 ? (
            <p className="empty">No confirmed topology observations recorded yet.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Source</th>
                    <th>Destination</th>
                    <th>Port</th>
                    <th>Evidence</th>
                    <th>Confidence</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {chains.slice(0, 50).map((ch, idx) => (
                    <tr key={idx}>
                      <td>{String(ch.source_node ?? '-')}</td>
                      <td>{String(ch.target_node ?? '-')}</td>
                      <td>{String(ch.switch_port ?? '-')}</td>
                      <td>{String(ch.source ?? '-')}</td>
                      <td>{String(ch.confidence ?? '-')}</td>
                      <td>{String(ch.verification_status ?? '-')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <h3>Cudy C200P Export Import (JSON)</h3>
          <form onSubmit={importCudyJson}>
            <textarea
              rows={3}
              value={cudyJson}
              onChange={(e) => setCudyJson(e.target.value)}
              placeholder='[{"mac":"AA:BB:CC:DD:EE:10","name":"AP-1","model":"AP1300","ssids":["Guest"],"vlan_id":20}]'
            />
            <button type="submit" disabled={!cudyJson.trim()}>Import Cudy Export</button>
          </form>
          <h3>Network Segmentation Findings ({findings.length})</h3>
          {findings.length === 0 ? (
            <p className="empty">No segmentation findings recorded.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Severity</th>
                    <th>Type</th>
                    <th>Summary</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {findings.map((f) => (
                    <tr key={String(f.id)}>
                      <td>{String(f.severity ?? '-')}</td>
                      <td>{String(f.finding_type ?? '-')}</td>
                      <td>{String(f.summary ?? '-')}</td>
                      <td>{String(f.resolution_status ?? '-')}</td>
                      <td>
                        {f.resolution_status !== 'resolved' && (
                          <button type="button" onClick={() => void resolveFinding(String(f.id))}>
                            Resolve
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

        <section className="panel settings">
          <h2>
            <Bell size={18} /> Notifications Center
          </h2>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Channel</th>
                  <th>Enabled</th>
                  <th>Configured</th>
                </tr>
              </thead>
              <tbody>
                {channels.map((ch) => (
                  <tr key={String(ch.channel)}>
                    <td>{String(ch.channel)}</td>
                    <td>{ch.enabled ? 'Yes' : 'No'}</td>
                    <td>{ch.configured ? 'Yes' : 'No'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <button type="button" onClick={() => void sendTestNotification()}>
            Send Dry-Run Test Notification
          </button>
          <h3>Recent Notification Log ({history.length})</h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Event</th>
                  <th>Channel</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {history.map((h, i) => (
                  <tr key={i}>
                    <td>{String(h.timestamp ?? '-')}</td>
                    <td>{String(h.event_type ?? '-')}</td>
                    <td>{String(h.channel ?? '-')}</td>
                    <td>{String(h.status ?? '-')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <NotificationRulesPanel apiKey={apiKey} revision={revision} />
      </div>
    </section>
  );
}

export function ReportsPage({ apiKey, revision }: { apiKey: string; revision: number }) {
  const [report, setReport] = useState<Record<string, unknown> | null>(null);
  const [err, setErr] = useState('');

  useEffect(() => {
    const c = new AbortController();
    setErr('');
    setReport(null);
    fetch('/api/reports/hotel-summary', {
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      signal: c.signal,
    })
      .then((r) => {
        if (!r.ok) throw new Error(`Report failed (${r.status})`);
        return r.json();
      })
      .then((d) => {
        if (typeof d?.total_devices !== 'number' && typeof d?.devices?.total !== 'number') {
          throw new Error('Infrastructure summary unavailable');
        }
        if (!c.signal.aborted) setReport(d);
      })
      .catch((e) => {
        if (!c.signal.aborted) setErr(e instanceof Error ? e.message : 'Report failed');
      });
    return () => c.abort();
  }, [apiKey, revision]);

  return (
    <section className="panel" style={{ marginTop: 16 }} aria-label="Infrastructure summary">
      <div className="panel-head">
        <div>
          <h2>Infrastructure Summary</h2>
          <p>Recorded site inventory and room assignments.</p>
        </div>
        <FileText size={18} />
      </div>
      {err && <p role="alert" className="notice">{err}</p>}
      {!report && !err && <p role="status" className="muted">Loading infrastructure summary…</p>}
      {report && (
        <div className="metrics" style={{ marginTop: 16, marginBottom: 16 }}>
          <article className="metric panel">
            <div>
              <strong>{String(report.site_name ?? report.site ?? report.hotel ?? 'Unknown')}</strong>
              <span>Site Name</span>
              <small>Profile: {String(report.deployment_profile ?? 'generic')}</small>
            </div>
          </article>
          <article className="metric panel">
            <div>
              <strong>{String((report.devices as Record<string, unknown> | undefined)?.total ?? report.total_devices ?? '-')}</strong>
              <span>Total Devices</span>
              <small>Recorded inventory</small>
            </div>
          </article>
          <article className="metric panel">
            <div>
              <strong>{String((report.rooms as Record<string, unknown> | undefined)?.total ?? report.total_rooms ?? '-')}</strong>
              <span>Mapped Rooms</span>
              <small>Site room registry</small>
            </div>
          </article>
        </div>
      )}
      {report && (
        <details className="raw-json-details">
          <summary>Raw Report JSON</summary>
          <pre style={{ overflowX: 'auto' }}>{JSON.stringify(report, null, 2)}</pre>
        </details>
      )}
    </section>
  );
}
