# InfraPulse Authentication & Session Management (v1.9.1)

InfraPulse v1.9.1 provides PostgreSQL-backed Web UI authentication and session management while preserving full backward compatibility for `X-API-Key` automation and `X-Agent-Token` Windows Network Agent access.

## Initial Administrator Setup

InfraPulse never ships with a default administrator password.

1. When no users exist in PostgreSQL (`users` table is empty), `GET /api/auth/status` reports `needs_setup: true`.
2. When `API_AUTH_ENABLED=true` (or `AUTH_BOOTSTRAP_TOKEN` is set), creating the first administrator via `POST /api/auth/setup` or the Web UI **Initial Setup** screen requires either:
   - `AUTH_BOOTSTRAP_TOKEN` (configured in `.env` / container environment), **or**
   - the deployment `API_KEY` (`X-API-Key` header or entered in the setup authorization field).
3. Setup is serialized using a PostgreSQL transaction advisory lock (`pg_advisory_xact_lock`) so concurrent requests cannot create multiple initial administrators. Once the first administrator exists, `POST /api/auth/setup` returns `409 Conflict`.
4. Passwords must be 10–128 characters and include at least one letter and one digit or symbol. Passwords are hashed with **Argon2id**.

## Login and Remember Me

- Sign in using your username and password on the Obsidian Login screen (`POST /api/auth/login`).
- **Standard session**: expires after `SESSION_TTL_HOURS` (default `24` hours).
- **Remember me**: expires after `SESSION_REMEMBER_DAYS` (default `30` days), persisting across browser restarts and Backend/Docker restarts.
- **Brute-force protection**:
  - Sliding-window rate limiting per client IP and `(IP, username)` (`AUTH_LOGIN_RATE_LIMIT_REQUESTS`, default `10` per `60s`, returning `429 Too Many Requests`).
  - Per-account lockout (`AUTH_LOCKOUT_THRESHOLD`, default `5` failures locks for `AUTH_LOCKOUT_MINUTES`, default `15` minutes, returning `423 Locked`).
- **Session fixation prevention**: every login revokes any prior session cookie carried by the client and issues a fresh session ID, session token, and CSRF token.

## Account Recovery

If an administrator forgets their password or locks their account, **do not** disable authentication. Use the local CLI inside the backend container or host environment:

```bash
# Reset password, unlock account, and revoke all active sessions
docker compose exec app python -m app.cli.recover_admin --username admin --reset-password

# Unlock a locked account without changing the password
docker compose exec app python -m app.cli.recover_admin --username admin --unlock

# Remove expired and old revoked sessions from PostgreSQL
docker compose exec app python -m app.cli.recover_admin --cleanup-sessions
```

All recovery actions are recorded in `auth_audit_logs`.

## Password Change

- Open **Settings → Account & Security** in the Web UI (or call `POST /api/auth/change-password` with a valid session and `X-CSRF-Token`).
- Requires your current password and a valid new password.
- Changing the password automatically revokes all **other** active sessions for that user while keeping the current session active.

## Session Management

- Sessions are stored server-side in PostgreSQL (`user_sessions`) using SHA-256 hashes of cryptographically random tokens (`secrets.token_urlsafe(32)`). Raw session tokens are never stored in the database or `localStorage`/`sessionStorage`.
- View active sessions (IP address, User-Agent, lifetime, last seen, expiration) and revoke individual sessions or all other sessions in **Settings → Account & Security** (`GET /api/auth/sessions`, `DELETE /api/auth/sessions/{id}`, `POST /api/auth/sessions/revoke-others`).
- **Logout** (`POST /api/auth/logout` or sidebar button) revokes the current session in PostgreSQL and clears cookies.

## API Key Compatibility

- External scripts, CI checks, and integrations continue to authenticate with `X-API-Key: <API_KEY>` without needing cookies or `X-CSRF-Token`.
- `API_AUTH_ENABLED=true` remains enforced for `ENVIRONMENT=production` and active diagnostics/maintenance.
- No API keys are embedded in frontend JavaScript, HTML, or `localStorage`/`sessionStorage`.

## Windows Agent Authentication

- Windows Network Agent (`agent/windows_agent.py`) continues to authenticate exclusively via `X-Agent-Token` on `/api/agent-runtime/*`.
- Agent tokens are stored hashed in `network_agents.token_hash` and are unaffected by Web UI user sessions.

## HTTPS Deployment

- Session cookies are always `HttpOnly` and `SameSite=Lax`.
- `Secure` cookie attribute is enabled automatically when:
  - the request scheme is `https`, **or**
  - `SESSION_COOKIE_SECURE=true` is explicitly configured, **or**
  - the immediate peer IP is listed in `TRUSTED_PROXIES` (comma-separated IPs/CIDRs, e.g. `127.0.0.1/32,172.16.0.0/12`) and sends `X-Forwarded-Proto: https`.
- Untrusted clients cannot spoof `X-Forwarded-Proto` to manipulate cookie attributes.
