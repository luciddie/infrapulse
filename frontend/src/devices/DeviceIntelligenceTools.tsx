import React, { useEffect, useState } from 'react';
import { Layers, Tag, Upload } from 'lucide-react';

type IntelligenceResponse = {
  tags: string[];
  groups: Array<{ id: number; name: string }>;
  provenance: {
    auto_fields: Record<string, unknown>;
    manual_fields: Record<string, unknown>;
    manual_override_active: boolean;
  };
  discovery_summary: {
    ip_history_entries: number;
    audit_entries: number;
    health_checks: number;
    scan_observations: number;
  };
};

export function DeviceIntelligenceSection({
  deviceId,
  apiKey,
  revision,
  onChanged,
}: {
  deviceId: number;
  apiKey: string;
  revision: number;
  onChanged: () => void;
}) {
  const [intel, setIntel] = useState<IntelligenceResponse | null>(null);
  const [newTag, setNewTag] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const c = new AbortController();
    fetch(`/api/devices/${deviceId}/intelligence`, {
      signal: c.signal,
      headers: apiKey ? { 'X-API-Key': apiKey } : {},
      cache: 'no-store',
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!c.signal.aborted && d && d.provenance) setIntel(d as IntelligenceResponse);
      })
      .catch(() => {
        if (!c.signal.aborted) setIntel(null);
      });
    return () => c.abort();
  }, [deviceId, apiKey, revision]);

  async function mutateTag(tag: string, mode: 'add' | 'remove') {
    if (!tag.trim() || busy) return;
    setBusy(true);
    try {
      const resp = await fetch('/api/devices/bulk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({
          device_ids: [deviceId],
          confirm: true,
          ...(mode === 'add' ? { add_tags: [tag.trim()] } : { remove_tags: [tag.trim()] }),
        }),
      });
      if (resp.ok) {
        if (mode === 'add') setNewTag('');
        onChanged();
      }
    } finally {
      setBusy(false);
    }
  }

  if (!intel) return null;

  return (
    <div className="device-audit">
      <h3>
        <Layers size={15} /> Intelligence &amp; Provenance
      </h3>
      <p>
        Auto-discovered: {Object.keys(intel.provenance.auto_fields).length} fields · Manual overrides:{' '}
        {Object.keys(intel.provenance.manual_fields).length} fields
      </p>
      {intel.provenance.manual_override_active && (
        <small>
          Manual fields preserved on rediscovery:{' '}
          {Object.keys(intel.provenance.manual_fields).join(', ')}
        </small>
      )}
      <small style={{ marginTop: 6 }}>
        Scans: {intel.discovery_summary.scan_observations} · Health checks:{' '}
        {intel.discovery_summary.health_checks} · IP history:{' '}
        {intel.discovery_summary.ip_history_entries} · Audit:{' '}
        {intel.discovery_summary.audit_entries}
      </small>
      {intel.groups.length > 0 && (
        <small style={{ marginTop: 6 }}>
          Groups: {intel.groups.map((g) => g.name).join(', ')}
        </small>
      )}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
        {intel.tags.map((t) => (
          <button
            key={t}
            type="button"
            className="status-pill unknown"
            disabled={busy}
            title="Remove tag"
            onClick={() => void mutateTag(t, 'remove')}
          >
            <Tag size={11} /> {t} ×
          </button>
        ))}
      </div>
      <div className="actions" style={{ marginTop: 8 }}>
        <input
          aria-label="Add device tag"
          placeholder="Add tag..."
          value={newTag}
          onChange={(e) => setNewTag(e.target.value)}
          style={{ background: '#09090b', border: '1px solid #ffffff22', borderRadius: 8, padding: '6px 10px' }}
        />
        <button type="button" disabled={busy || !newTag.trim()} onClick={() => void mutateTag(newTag, 'add')}>
          Add tag
        </button>
      </div>
    </div>
  );
}

export function BulkDeviceBar({
  selectedIds,
  apiKey,
  onClear,
  onApplied,
}: {
  selectedIds: number[];
  apiKey: string;
  onClear: () => void;
  onApplied: () => void;
}) {
  const [category, setCategory] = useState('');
  const [location, setLocation] = useState('');
  const [floor, setFloor] = useState('');
  const [tag, setTag] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');

  if (selectedIds.length === 0) return null;

  async function applyBulk(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setMsg('');
    try {
      const payload: Record<string, unknown> = {
        device_ids: selectedIds,
        confirm: true,
      };
      if (category.trim()) payload.category = category.trim();
      if (location.trim()) payload.location = location.trim();
      if (floor.trim()) payload.floor = floor.trim();
      if (tag.trim()) payload.add_tags = [tag.trim()];
      const resp = await fetch('/api/devices/bulk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) throw new Error(`Bulk update failed (${resp.status})`);
      setMsg(`Updated ${selectedIds.length} device(s).`);
      setCategory('');
      setLocation('');
      setFloor('');
      setTag('');
      onApplied();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Bulk update failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="panel inventory-tools" style={{ marginBottom: 16 }} onSubmit={(e) => void applyBulk(e)}>
      <strong>Selected: {selectedIds.length}</strong>
      <label>
        Category
        <input placeholder="Access Point" value={category} onChange={(e) => setCategory(e.target.value)} style={{ background: '#09090b', border: '1px solid #ffffff22', borderRadius: 8, padding: 8 }} />
      </label>
      <label>
        Location / Room
        <input placeholder="Building A" value={location} onChange={(e) => setLocation(e.target.value)} style={{ background: '#09090b', border: '1px solid #ffffff22', borderRadius: 8, padding: 8 }} />
      </label>
      <label>
        Floor
        <input placeholder="Floor 2" value={floor} onChange={(e) => setFloor(e.target.value)} style={{ background: '#09090b', border: '1px solid #ffffff22', borderRadius: 8, padding: 8 }} />
      </label>
      <label>
        Add Tag
        <input placeholder="core" value={tag} onChange={(e) => setTag(e.target.value)} style={{ background: '#09090b', border: '1px solid #ffffff22', borderRadius: 8, padding: 8 }} />
      </label>
      <div className="actions" style={{ marginTop: 0 }}>
        <button type="submit" disabled={busy}>
          Apply bulk
        </button>
        <button type="button" onClick={onClear}>
          Clear selection
        </button>
      </div>
      {msg && <small>{msg}</small>}
    </form>
  );
}

export function CsvImportPanel({ apiKey, onImported }: { apiKey: string; onImported: () => void }) {
  const [open, setOpen] = useState(false);
  const [csvText, setCsvText] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');

  async function submitCsv(e: React.FormEvent) {
    e.preventDefault();
    if (!csvText.trim() || busy) return;
    setBusy(true);
    setStatus('');
    try {
      const resp = await fetch('/api/devices/import-csv', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(apiKey ? { 'X-API-Key': apiKey } : {}) },
        body: JSON.stringify({ csv: csvText }),
      });
      if (!resp.ok) throw new Error(`Import failed (${resp.status})`);
      const res = await resp.json();
      setStatus(`Processed ${res.processed}: updated ${res.updated}, skipped ${res.skipped}.`);
      setCsvText('');
      onImported();
    } catch (err) {
      setStatus(err instanceof Error ? err.message : 'Import failed');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="inventory-csv-import">
      <button type="button" onClick={() => setOpen((v) => !v)}>
        <Upload size={15} /> {open ? 'Close CSV import' : 'Import CSV metadata'}
      </button>
      {open && (
        <form className="panel" style={{ marginTop: 10 }} onSubmit={(e) => void submitCsv(e)}>
          <p className="muted" style={{ marginBottom: 8 }}>
            Columns: ip_address, mac_address, display_name, category, site, location, floor, zone, asset_tag, notes, tags, group
          </p>
          <textarea
            aria-label="CSV metadata content"
            rows={4}
            placeholder="ip_address,display_name,category,location,floor,tags&#10;192.0.2.10,Core Switch,Managed Switch,Rack 1,Floor 1,core;uplink"
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
            style={{ width: '100%', background: '#09090b', border: '1px solid #ffffff22', borderRadius: 10, padding: 10, color: 'inherit', fontFamily: 'monospace', fontSize: 12 }}
          />
          <div className="actions" style={{ marginTop: 10 }}>
            <button type="submit" disabled={busy || !csvText.trim()}>
              Run CSV import
            </button>
          </div>
          {status && <p role="status" style={{ marginTop: 8 }}>{status}</p>}
        </form>
      )}
    </div>
  );
}
