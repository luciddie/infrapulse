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
  const [usersState, setUsersState] = useState<'loading'|'ready'|'error'>('loading');
  const [auditState, setAuditState] = useState<'loading'|'ready'|'error'>('loading');
  const [query, setQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [pendingUserId, setPendingUserId] = useState<number|null>(null);

  const isAdmin = !currentUser || currentUser.role === 'admin';
  const headers: Record<string, string> = apiKey ? { 'X-API-Key': apiKey } : {};

  useEffect(() => {
    if (!isAdmin) return;
    const c = new AbortController();
    setUsersState('loading');setAuditState('loading');setForbidden(false);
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
          const usersOk = !!uData && Array.isArray(uData.users);
          const auditOk = !!aData && Array.isArray(aData.entries);
          setUsers(usersOk ? uData.users : []); setUsersState(usersOk ? 'ready' : 'error');
          setAudit(auditOk ? aData.entries : []); setAuditState(auditOk ? 'ready' : 'error');
        }
      })
      .catch(() => { if (!c.signal.aborted) {setUsers([]);setAudit([]);setUsersState('error');setAuditState('error');} });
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

  async function updateUser(u: UserRow, changes: {role?: UserRow['role']; is_active?: boolean}) {
    if (pendingUserId !== null) return;
    setPendingUserId(u.id);
    setMsg('');
    try {
      const response = await fetch(`/api/users/${u.id}`, {method:'PATCH',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(changes)});
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `User update failed (${response.status})`);
      }
      setMsg(`Updated ${u.username}${changes.role ? ` role to ${changes.role}` : changes.is_active ? ' status to active' : ' status to disabled'}.`);
      setTick(n=>n+1);
    } catch (error) {setMsg(error instanceof Error?error.message:'User update failed');}
    finally {setPendingUserId(null);}
  }

  const visibleUsers = users.filter(u => `${u.username} ${u.display_name}`.toLowerCase().includes(query.trim().toLowerCase()) && (roleFilter==='all'||u.role===roleFilter) && (statusFilter==='all'||u.is_active===(statusFilter==='active')));
  const userStats = [{key:'all',label:'Local users',count:users.length},{key:'active',label:'Active',count:users.filter(u=>u.is_active).length},{key:'disabled',label:'Disabled',count:users.filter(u=>!u.is_active).length}];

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
    <section className="panel workspace-table user-management" aria-label="User & Role Management">
      <div className="panel-head">
        <div>
          <h2>
            <Users size={18} style={{ verticalAlign: 'middle', marginRight: 6 }} />
            User &amp; Role Management (RBAC)
          </h2>
          <p>Manage Administrator, Operator, and read-only Viewer accounts and review auth audit events</p>
        </div>
      </div>

      <div className="admin-kpi-grid user-kpis" aria-label="User summary">{userStats.map(stat=><button type="button" className={`admin-kpi ${statusFilter===stat.key?'active':''}`} aria-pressed={statusFilter===stat.key} key={stat.key} onClick={()=>setStatusFilter(stat.key)}><small>{stat.label}</small><strong>{usersState==='ready'?stat.count:'—'}</strong></button>)}</div>
      <details className="admin-create" open><summary>Create a local user</summary><form onSubmit={createUser} className="monitoring-fields-grid intelligence-filter-grid">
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
      </form></details>

      {msg && <p role="status" className="muted" style={{ marginTop: 10 }}>{msg}</p>}

      <div className="admin-list-filters"><label>Search users<input aria-label="Search users" placeholder="Name or username…" value={query} onChange={event=>setQuery(event.target.value)}/></label><label>Role<select aria-label="Filter user role" value={roleFilter} onChange={event=>setRoleFilter(event.target.value)}><option value="all">All roles</option><option value="admin">Administrator</option><option value="operator">Operator</option><option value="viewer">Viewer</option></select></label><label>Status<select aria-label="Filter user status" value={statusFilter} onChange={event=>setStatusFilter(event.target.value)}><option value="all">All statuses</option><option value="active">Active</option><option value="disabled">Disabled</option></select></label></div>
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
            {visibleUsers.length === 0 ? (
              <tr>
                <td colSpan={5}>{usersState==='loading'?'Loading users…':usersState==='error'?'User list unavailable.':users.length?'No matching users.':'No local users created yet.'}</td>
              </tr>
            ) : (
              visibleUsers.map((u) => (
                <tr key={u.id}>
                  <td>@{u.username}</td>
                  <td>{u.display_name}</td>
                  <td>
                    <select
                      aria-label={`Role for ${u.username}`}
                      value={u.role}
                      disabled={pendingUserId !== null}
                      onChange={(e) => void updateUser(u, { role: e.target.value as UserRow['role'] })}
                    >
                      <option value="admin">admin</option>
                      <option value="operator">operator</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </td>
                  <td><span className={`status-pill ${u.is_active ? 'online' : 'unknown'}`}>{u.is_active ? 'Active' : 'Disabled'}</span></td>
                  <td>
                    <button type="button" disabled={pendingUserId !== null} onClick={() => void updateUser(u,{is_active:!u.is_active})}>
                      {u.is_active ? 'Disable' : 'Enable'}
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {(audit.length > 0 || auditState !== 'ready') && (
        <div style={{ marginTop: 16 }}>
          <h3 style={{ fontSize: 14, marginBottom: 8 }}>Recent Authentication &amp; RBAC Audit</h3>
          {auditState !== 'ready' && <p role="status" className="muted">{auditState==='loading'?'Loading audit events…':'Audit history unavailable.'}</p>}
          {audit.length>0&&<div className="table-scroll">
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
          </div>}
        </div>
      )}
    </section>
  );
}
