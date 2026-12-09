import React, { useEffect, useState } from 'react';
import { KeyRound, LogOut, Shield, Trash2 } from 'lucide-react';
import {
  AuthUser,
  SessionInfo,
  changePassword,
  fetchSessions,
  revokeOtherSessions,
  revokeSession,
} from './api';

type AccountSecurityPanelProps = {
  user: AuthUser | null;
  sessionExpiresAt?: string;
  rememberMe?: boolean;
  onLogout: () => void;
  onSessionRevokedCurrent: () => void;
};

export function AccountSecurityPanel({
  user,
  sessionExpiresAt,
  rememberMe,
  onLogout,
  onSessionRevokedCurrent,
}: AccountSecurityPanelProps) {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [sessionsBusy, setSessionsBusy] = useState(false);
  const [sessionsError, setSessionsError] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [pwError, setPwError] = useState('');
  const [pwMessage, setPwMessage] = useState('');
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!user) return;
    const c = new AbortController();
    setSessionsBusy(true);
    setSessionsError('');
    fetchSessions(c.signal)
      .then((list) => {
        if (!c.signal.aborted) setSessions(list);
      })
      .catch((err) => {
        if (!c.signal.aborted) setSessionsError(err instanceof Error ? err.message : 'Failed to load sessions');
      })
      .finally(() => {
        if (!c.signal.aborted) setSessionsBusy(false);
      });
    return () => c.abort();
  }, [user, revision]);

  if (!user) return null;

  async function handleChangePassword(e: React.FormEvent) {
    e.preventDefault();
    if (pwBusy) return;
    setPwError('');
    setPwMessage('');
    if (newPassword !== confirmPassword) {
      setPwError('New passwords do not match.');
      return;
    }
    setPwBusy(true);
    try {
      const res = await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPwMessage(
        `Password updated. ${res.revoked_other_sessions} other session(s) revoked.`,
      );
      setRevision((n) => n + 1);
    } catch (err) {
      setPwError(err instanceof Error ? err.message : 'Password change failed.');
    } finally {
      setPwBusy(false);
    }
  }

  async function handleRevoke(id: string) {
    setSessionsError('');
    try {
      const res = await revokeSession(id);
      if (res.revoked_current) {
        onSessionRevokedCurrent();
        return;
      }
      setRevision((n) => n + 1);
    } catch (err) {
      setSessionsError(err instanceof Error ? err.message : 'Failed to revoke session');
    }
  }

  async function handleRevokeOthers() {
    setSessionsError('');
    try {
      await revokeOtherSessions();
      setRevision((n) => n + 1);
    } catch (err) {
      setSessionsError(err instanceof Error ? err.message : 'Failed to revoke other sessions');
    }
  }

  return (
    <div className="account-security-grid">
      <section className="panel settings">
        <div className="panel-head">
          <div>
            <h2>Account &amp; Security</h2>
            <p>Signed in via server-side HttpOnly session cookie.</p>
          </div>
          <Shield size={18} />
        </div>
        <dl>
          <dt>User</dt>
          <dd>
            {user.display_name} (@{user.username})
          </dd>
          <dt>Role</dt>
          <dd>{user.role}</dd>
          <dt>Session lifetime</dt>
          <dd>
            {rememberMe ? 'Remember me (up to 30 days)' : 'Standard (up to 24 hours)'}
            {sessionExpiresAt ? ` — expires ${new Date(sessionExpiresAt).toLocaleString()}` : ''}
          </dd>
        </dl>
        <div className="actions">
          <button type="button" onClick={onLogout}>
            <LogOut size={16} />
            Log out
          </button>
        </div>

        <form className="auth-subform" onSubmit={(e) => void handleChangePassword(e)}>
          <h3>Change password</h3>
          <label>
            Current password
            <input
              type="password"
              autoComplete="current-password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </label>
          <label>
            New password
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={128}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </label>
          <label>
            Confirm new password
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={10}
              maxLength={128}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
            />
          </label>
          {pwError && <p role="alert" className="notice">{pwError}</p>}
          {pwMessage && <p role="status" className="auth-success">{pwMessage}</p>}
          <div className="actions">
            <button type="submit" disabled={pwBusy}>
              <KeyRound size={16} />
              {pwBusy ? 'Updating...' : 'Update password'}
            </button>
          </div>
        </form>
      </section>

      <section className="panel workspace-table">
        <div className="panel-head">
          <div>
            <h2>Active sessions</h2>
            <p>Review and revoke active browser sessions.</p>
          </div>
          {sessions.length > 1 && (
            <button type="button" onClick={() => void handleRevokeOthers()}>
              Revoke other sessions
            </button>
          )}
        </div>
        {sessionsError && <p role="alert" className="notice">{sessionsError}</p>}
        {sessionsBusy ? (
          <p role="status">Loading sessions...</p>
        ) : sessions.length === 0 ? (
          <p className="empty">No active sessions found.</p>
        ) : (
          <div className="session-list">
            {sessions.map((s) => (
              <div key={s.id} className="audit-entry session-row">
                <div>
                  <strong>
                    {s.is_current ? 'Current session' : 'Session'}{' '}
                    <span className="muted">({s.remember_me ? '30d' : '24h'})</span>
                  </strong>
                  <small>IP: {s.ip_address || 'unknown'}</small>
                  <small>Agent: {s.user_agent || 'unknown'}</small>
                  <small>
                    Last seen: {new Date(s.last_seen_at).toLocaleString()} · Expires:{' '}
                    {new Date(s.expires_at).toLocaleString()}
                  </small>
                </div>
                <button
                  type="button"
                  aria-label={`Revoke session ${s.id}`}
                  onClick={() => void handleRevoke(s.id)}
                >
                  <Trash2 size={15} />
                  Revoke
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
