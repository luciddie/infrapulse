import { Network, Phone, Router, Server, Tv, Wifi } from 'lucide-react';

type InventoryDevice = {
  id: number;
  ip_address: string;
  hostname: string | null;
  display_name?: string | null;
  vendor: string | null;
  category?: string | null;
  site?: string | null;
  location?: string | null;
  status: string;
  last_seen: string | null;
};

function nameOf(device: InventoryDevice) {
  return device.display_name || device.hostname || device.ip_address;
}

function DeviceIcon({ category }: { category?: string | null }) {
  const icons = { Router, 'Managed Switch': Network, 'Access Point': Wifi, 'IP Phone': Phone, 'Smart TV': Tv };
  const Icon = category && Object.hasOwn(icons, category) ? icons[category as keyof typeof icons] : Server;
  return <Icon size={20} aria-hidden="true" />;
}

function DeviceStatus({ status }: { status: string }) {
  const tone = status === 'online' ? 'online' : status === 'offline' ? 'offline' : 'unknown';
  return <span className={`status-pill ${tone}`}><span className="device-status-dot" aria-hidden="true" />{status.replaceAll('_', ' ')}</span>;
}

type Props<T extends InventoryDevice> = {
  devices: T[];
  selectedIds: number[];
  mode: 'cards' | 'table';
  onInspect: (device: T) => void;
  onToggleSelection: (id: number) => void;
};

export function DeviceInventoryView<T extends InventoryDevice>({ devices, selectedIds, mode, onInspect, onToggleSelection }: Props<T>) {
  if (mode === 'cards') {
    return (
      <div className="device-grid">
        {devices.map(device => {
          const selected = selectedIds.includes(device.id);
          return (
            <div className={`device-tile${selected ? ' selected' : ''}`} key={device.id}>
              <button type="button" className="panel device" onClick={() => onInspect(device)}>
                <div className="device-card-head">
                  <span className="device-card-icon"><DeviceIcon category={device.category} /></span>
                  <DeviceStatus status={device.status} />
                </div>
                <div className="device-card-title">
                  <strong>{nameOf(device)}</strong>
                  <span className="device-ip">{device.ip_address}</span>
                </div>
                <div className="device-card-meta">
                  <small>{device.vendor || 'Unknown vendor'}</small>
                  {device.category && <small>{device.category}</small>}
                  {device.location && <small>{device.location}</small>}
                </div>
              </button>
              <label className="device-select"><input type="checkbox" aria-label={`Select ${device.ip_address}`} checked={selected} onChange={() => onToggleSelection(device.id)} /></label>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="panel table-wrap device-table-scroll" role="region" aria-label="Device inventory table" tabIndex={0}>
      <table className="data-table" aria-label="Device inventory">
        <thead><tr><th scope="col" aria-label="Selection" /><th scope="col">Name</th><th scope="col">IP</th><th scope="col">Vendor</th><th scope="col">Category</th><th scope="col">Site</th><th scope="col">Status</th><th scope="col">Last seen</th></tr></thead>
        <tbody>
          {devices.map(device => {
            const selected = selectedIds.includes(device.id);
            return (
              <tr key={device.id} className={`clickable-row${selected ? ' selected' : ''}`} onClick={() => onInspect(device)}>
                <td onClick={event => event.stopPropagation()}><input className="inventory-checkbox" type="checkbox" aria-label={`Select ${device.ip_address}`} checked={selected} onChange={() => onToggleSelection(device.id)} /></td>
                <td><button type="button" className="device-table-name" onClick={event => { event.stopPropagation(); onInspect(device); }}>{nameOf(device)}</button></td>
                <td className="mono">{device.ip_address}</td>
                <td>{device.vendor ?? '-'}</td><td>{device.category ?? '-'}</td><td>{device.site ?? device.location ?? '-'}</td>
                <td><DeviceStatus status={device.status} /></td>
                <td>{device.last_seen ? new Date(device.last_seen).toLocaleString() : '-'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
