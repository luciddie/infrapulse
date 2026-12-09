import React, { useState } from 'react';
import { Activity, CircleAlert, Lock, ShieldCheck } from 'lucide-react';
import { AuthUser, loginWithPassword, setupInitialAdmin } from './api';

type AuthGateProps = {
  needsSetup: boolean;
  setupRequiresToken?: boolean;
  notice?: string;
  onAuthenticated: (payload: {
    user: AuthUser;
    csrf_token: string;
    session_expires_at: string;
    remember_me: boolean;
  }) => void;
};

export function AuthGate({ needsSetup, setupRequiresToken, notice, onAuthenticated }: AuthGateProps) {
  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [setupToken, setSetupToken] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError('');

    if (needsSetup) {
      if (password !== confirmPassword) {
        setError('Passwords do not match.');
        return;
      }
      setBusy(true);
      try {
        const res = await setupInitialAdmin({
          username: username.trim(),
          password,
          display_name: displayName.trim() || undefined,
          setup_token: setupToken.trim() || undefined,
        });
        onAuthenticated({ ...res, remember_me: false });
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Initial setup failed.');
      } finally {
        setBusy(false);
      }
      return;
    }

    setBusy(true);
    try {
      const res = await loginWithPassword({
        username: username.trim(),
        password,
        remember_me: rememberMe,
      });
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-screen">
      <div className="panel auth-card">
        <div className="auth-brand">
          <div className="mark">
            <Activity size={26} />
          </div>
          <div>
            <strong>InfraPulse</strong>
            <small>Infrastructure Intelligence</small>
          </div>
        </div>

        <span className="eyebrow">
          {needsSetup ? 'INITIAL SETUP / ADMINISTRATOR' : 'AUTHENTICATION / SIGN IN'}
        </span>
        <h1>{needsSetup ? 'Create administrator account' : 'Sign in to InfraPulse'}</h1>
        <p className="muted">
          {needsSetup
            ? 'Set up the initial local administrator account. No default password is used.'
            : 'Use your InfraPulse operator credentials. Sessions are stored securely on the server.'}
        </p>

        {notice && !error && (
          <div role="status" className="auth-notice">
            <CircleAlert size={18} />
            <span>{notice}</span>
          </div>
        )}

        {error && (
          <div role="alert" className="notice">
            <CircleAlert size={18} />
            <span>{error}</span>
          </div>
        )}

        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)}>
          <label>
            Username
            <input
              name="username"
              autoComplete="username"
              required
              minLength={3}
              maxLength={64}
              placeholder="admin"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>

          {needsSetup && (
            <label>
              Display name (optional)
              <input
                name="display_name"
                maxLength={120}
                placeholder="Infrastructure Admin"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </label>
          )}

          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete={needsSetup ? 'new-password' : 'current-password'}
              required
              minLength={needsSetup ? 10 : 1}
              maxLength={128}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>

          {needsSetup && setupRequiresToken && (
            <label>
              Bootstrap setup token or API key
              <input
                name="setup_token"
                type="password"
                autoComplete="off"
                required
                placeholder="Paste AUTH_BOOTSTRAP_TOKEN or API_KEY"
                value={setupToken}
                onChange={(e) => setSetupToken(e.target.value)}
              />
            </label>
          )}

          {needsSetup && (
            <>
              <label>
                Confirm password
                <input
                  name="confirm_password"
                  type="password"
                  autoComplete="new-password"
                  required
                  minLength={10}
                  maxLength={128}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                />
              </label>
              <small>
                Use at least 10 characters including a letter and a digit or symbol.
              </small>
            </>
          )}

          {!needsSetup && (
            <label className="consent">
              <input
                type="checkbox"
                checked={rememberMe}
                onChange={(e) => setRememberMe(e.target.checked)}
              />
              Remember me for 30 days
            </label>
          )}

          <button type="submit" className="auth-submit" disabled={busy}>
            {needsSetup ? <ShieldCheck size={18} /> : <Lock size={18} />}
            {busy
              ? needsSetup
                ? 'Creating account...'
                : 'Signing in...'
              : needsSetup
                ? 'Create administrator'
                : 'Sign in'}
          </button>
        </form>
      </div>
    </div>
  );
}
