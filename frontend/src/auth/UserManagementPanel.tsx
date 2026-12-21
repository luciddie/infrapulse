import React, { useEffect, useState } from 'react';
import { Shield, UserPlus, Users } from 'lucide-react';
import { AuthUser } from './api';

type UserRow = {
  id: number;
  username: string;
  display_name: string;
  role: 'admin' | 'operator' | 'viewer';
  is_active: boolean;
  created_at: string | null;
};

type AuditEntry = {
  id: number;
  username: string | null;
  event_type: string;
  success: boolean;
  ip_address: string | null;
  details: string | null;
  created_at: string | null;
};

export function UserManagementPanel({
  currentUser,
  apiKey,
  revision,
}: {
  currentUser: AuthUser | null;
  apiKey: string;
  revision: number;
}) {
  const [users, setUsers] = useState<UserRow[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [forbidden, setForbidden] = useState(false);
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'admin' | 'operator' | 'viewer'>('operator');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [tick, setTick] = useState(0);

  const isAdmin = !currentUser || currentUser.role === 'admin';
  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    if (!isAdmin) return;
    const c = new AbortController();
    Promise.all([
      fetch('/api/users', { signal: c.signal, headers, cache: 'no-store' }),
      fetch('/api/users/audit?limit=20', { signal: c.signal, headers, cache: 'no-store' }),
    ])
      .then(async ([uRes, aRes]) => {
        if (uRes.status === 403 || aRes.status === 403) {
          if (!c.signal.aborted) setForbidden(true);
          return;
        }
        const uData = uRes.ok ? await uRes.json() : null;
        const aData = aRes.ok ? await aRes.json() : null;
        if (!c.signal.aborted) {
          if (uData && Array.isArray(uData.users)) setUsers(uData.users);
          if (aData && Array.isArray(aData.entries)) setAudit(aData.entries);
        }
      })
      .catch(() => {});
    return () => c.abort();
  }, [isAdmin, apiKey, revision, tick]);

  async function createUser(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !username.trim() || !password) return;
    setBusy(true);
    setMsg('');
    try {
      const r = await fetch('/api/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...headers },
        body: JSON.stringify({
          username: username.trim(),
          display_name: displayName.trim() || undefined,
          password,
          role,
        }),
      });
      if (!r.ok) {
        const b = await r.json().catch(() => ({}));
        throw new Error(b.detail || `Failed (${r.status})`);
      }
      setUsername('');
      setDisplayName('');
      setPassword('');
      setMsg('User account created.');
      setTick((n) => n + 1);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Failed to create user');
    } finally {
      setBusy(false);
    }
  }

  async function updateRole(u: UserRow, nextRole: 'admin' | 'operator' | 'viewer') {
    setMsg('');
    const r = await fetch(`/api/users/${u.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify({ role: nextRole }),
    });
    if (!r.ok) {
      const b = await r.json().catch(() => ({}));
      setMsg(b.detail || `Role update failed (${r.status})`);
      return;
    }
    setMsg(`Updated ${u.username} role to ${nextRole}.`);
    setTick((n) => n + 1);
  }

  async function toggleActive(u: UserRow) {
    setMsg('');
    const r = await fetch(`/api/users/${u.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify({ is_active: !u.is_active }),
    });
    if (!r.ok) {
      const b = await r.json().catch(() => ({}));
      setMsg(b.detail || `Status update failed (${r.status})`);
      return;
    }
    setTick((n) => n + 1);
  }

  if (!isAdmin || forbidden) {
    return (
      <section className="panel settings" aria-label="Role & Permissions">
        <h2>
          <Shield size={17} style={{ verticalAlign: 'middle', marginRight: 6 }} />
          Role &amp; Permissions (RBAC)
        </h2>
        <p>
          Current role: <strong>{currentUser?.role ?? 'unknown'}</strong>. User and role administration requires Administrator permissions.
        </p>
      </section>
    );
  }

  return (
    <section className="panel workspace-table" style={{ gridColumn: '1 / -1' }} aria-label="User & Role Management">
      <div className="panel-head">
        <div>
          <h2>
            <Users size={18} style={{ verticalAlign: 'middle', marginRight: 6 }} />
            User &amp; Role Management (RBAC)
          </h2>
          <p>Manage Administrator, Operator, and read-only Viewer accounts and review auth audit events</p>
        </div>
      </div>

      <form onSubmit={createUser} className="monitoring-fields-grid" style={{ marginTop: 14 }}>
        <label>
          Username
          <input required minLength={3} placeholder="netops" value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label>
          Display Name
          <input placeholder="NOC Operator" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </label>
        <label>
          Password (10+ chars)
          <input required type="password" minLength={10} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <label>
          Role
          <select aria-label="New user role" value={role} onChange={(e) => setRole(e.target.value as 'admin' | 'operator' | 'viewer')}>
            <option value="admin">Administrator</option>
            <option value="operator">Operator</option>
            <option value="viewer">Viewer (read-only)</option>
          </select>
        </label>
        <div style={{ display: 'flex', alignItems: 'flex-end' }}>
          <button type="submit" disabled={busy}>
            <UserPlus size={15} /> Create user
          </button>
        </div>
      </form>

      {msg && <p role="status" className="muted" style={{ marginTop: 10 }}>{msg}</p>}

      <div className="table-scroll" style={{ marginTop: 14 }}>
        <table>
          <thead>
            <tr>
              <th>Username</th>
              <th>Display Name</th>
              <th>Role</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {users.length === 0 ? (
              <tr>
                <td colSpan={5}>No local users created yet.</td>
              </tr>
            ) : (
              users.map((u) => (
                <tr key={u.id}>
                  <td>@{u.username}</td>
                  <td>{u.display_name}</td>
                  <td>
                    <select
                      aria-label={`Role for ${u.username}`}
                      value={u.role}
                      onChange={(e) => void updateRole(u, e.target.value as 'admin' | 'operator' | 'viewer')}
                    >
                      <option value="admin">admin</option>
                      <option value="operator">operator</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </td>
                  <td>{u.is_active ? 'Active' : 'Disabled'}</td>
                  <td>
                    <button type="button" onClick={() => void toggleActive(u)}>
                      {u.is_active ? 'Disable' : 'Enable'}
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {audit.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <h3 style={{ fontSize: 14, marginBottom: 8 }}>Recent Authentication &amp; RBAC Audit</h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Event</th>
                  <th>User</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td>{a.created_at ? new Date(a.created_at).toLocaleString() : '-'}</td>
                    <td>{a.event_type}</td>
                    <td>{a.username || '-'}</td>
                    <td>{a.details || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
