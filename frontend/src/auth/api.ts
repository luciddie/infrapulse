export type AuthUser = {
  id: number;
  username: string;
  display_name: string;
  role: string;
  password_changed_at: string;
};

export type AuthStatus = {
  api_auth_enabled: boolean;
  needs_setup: boolean;
  setup_requires_token?: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  csrf_token: string | null;
  session_expires_at?: string;
  remember_me?: boolean;
};

export type AuthStatusResult = {
  status: AuthStatus | null;
  backendUnavailable: boolean;
};

export type SessionInfo = {
  id: string;
  ip_address: string | null;
  user_agent: string | null;
  remember_me: boolean;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  is_current: boolean;
};

let inMemoryCsrfToken: string | null = null;
let interceptorInstalled = false;
let unauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  inMemoryCsrfToken = token;
}

export function readCsrfCookie(): string | null {
  if (typeof document === 'undefined') return inMemoryCsrfToken;
  const match = document.cookie.match(/(?:^|;\s*)infrapulse_csrf=([^;]+)/);
  if (match && match[1]) {
    try {
      return decodeURIComponent(match[1]);
    } catch {
      return match[1];
    }
  }
  return inMemoryCsrfToken;
}

export function installAuthFetchInterceptor(onUnauthorized: () => void): void {
  unauthorizedHandler = onUnauthorized;
  if (interceptorInstalled || typeof window === 'undefined') return;
  interceptorInstalled = true;
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const isApiCall = url.startsWith('/api/');
    const method = (init?.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();

    let nextInit: RequestInit | undefined = init;
    if (isApiCall) {
      const headers = new Headers(init?.headers || (input instanceof Request ? input.headers : undefined));
      if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && !headers.has('X-CSRF-Token')) {
        const csrf = readCsrfCookie();
        if (csrf) headers.set('X-CSRF-Token', csrf);
      }
      nextInit = { ...init, headers, credentials: init?.credentials ?? 'same-origin' };
    }

    const response = await nativeFetch(input, nextInit);
    if (isApiCall && response.status === 401 && !url.startsWith('/api/auth/')) {
      const reqHeaders = new Headers(nextInit?.headers);
      if (!reqHeaders.has('X-API-Key')) {
        unauthorizedHandler?.();
      }
    }
    return response;
  };
}

async function parseError(response: Response, fallback: string): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string' && body.detail.trim()) return body.detail;
  } catch {
    // ignore non-JSON errors
  }
  return `${fallback} (${response.status})`;
}

export async function fetchAuthStatus(signal?: AbortSignal): Promise<AuthStatusResult> {
  try {
    const response = await fetch('/api/auth/status', {
      signal: signal ?? AbortSignal.timeout(10000),
      cache: 'no-store',
      credentials: 'same-origin',
    });
    if (response.status >= 500) {
      return { status: null, backendUnavailable: true };
    }
    if (!response.ok) return { status: null, backendUnavailable: false };
    const data = (await response.json()) as Partial<AuthStatus>;
    if (typeof data.api_auth_enabled !== 'boolean') {
      return { status: null, backendUnavailable: false };
    }
    setCsrfToken(data.csrf_token ?? null);
    return {
      status: {
        api_auth_enabled: data.api_auth_enabled,
        needs_setup: Boolean(data.needs_setup),
        setup_requires_token: Boolean(data.setup_requires_token),
        authenticated: Boolean(data.authenticated),
        user: data.user ?? null,
        csrf_token: data.csrf_token ?? null,
        session_expires_at: data.session_expires_at,
        remember_me: data.remember_me,
      },
      backendUnavailable: false,
    };
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      return { status: null, backendUnavailable: false };
    }
    return { status: null, backendUnavailable: true };
  }
}

export async function setupInitialAdmin(payload: {
  username: string;
  password: string;
  display_name?: string;
  setup_token?: string;
}): Promise<{ user: AuthUser; csrf_token: string; session_expires_at: string }> {
  const response = await fetch('/api/auth/setup', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(await parseError(response, 'Setup failed'));
  const data = (await response.json()) as { user: AuthUser; csrf_token: string; session_expires_at: string };
  setCsrfToken(data.csrf_token);
  return data;
}

export async function loginWithPassword(payload: {
  username: string;
  password: string;
  remember_me: boolean;
}): Promise<{ user: AuthUser; csrf_token: string; session_expires_at: string; remember_me: boolean }> {
  const response = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(await parseError(response, 'Sign in failed'));
  const data = (await response.json()) as {
    user: AuthUser;
    csrf_token: string;
    session_expires_at: string;
    remember_me: boolean;
  };
  setCsrfToken(data.csrf_token);
  return data;
}

export async function logoutSession(): Promise<void> {
  const csrf = readCsrfCookie();
  try {
    const res = await fetch('/api/auth/logout', {
      method: 'POST',
      credentials: 'same-origin',
      headers: csrf ? { 'X-CSRF-Token': csrf } : {},
    });
    if (res.ok) {
      const data = (await res.json()) as { csrf_token?: string };
      setCsrfToken(data.csrf_token ?? null);
      return;
    }
  } catch {
    // ignore network error on logout
  }
  setCsrfToken(null);
}

export async function changePassword(payload: {
  current_password: string;
  new_password: string;
}): Promise<{ status: string; revoked_other_sessions: number }> {
  const response = await fetch('/api/auth/change-password', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(await parseError(response, 'Password change failed'));
  return (await response.json()) as { status: string; revoked_other_sessions: number };
}

export async function fetchSessions(signal?: AbortSignal): Promise<SessionInfo[]> {
  const response = await fetch('/api/auth/sessions', {
    signal,
    cache: 'no-store',
    credentials: 'same-origin',
  });
  if (!response.ok) throw new Error(await parseError(response, 'Failed to load sessions'));
  const data = (await response.json()) as { sessions: SessionInfo[] };
  return data.sessions;
}

export async function revokeSession(sessionId: string): Promise<{ revoked_current: boolean }> {
  const response = await fetch(`/api/auth/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
    credentials: 'same-origin',
  });
  if (!response.ok) throw new Error(await parseError(response, 'Failed to revoke session'));
  return (await response.json()) as { revoked_current: boolean };
}

export async function revokeOtherSessions(): Promise<{ revoked_count: number }> {
  const response = await fetch('/api/auth/sessions/revoke-others', {
    method: 'POST',
    credentials: 'same-origin',
  });
  if (!response.ok) throw new Error(await parseError(response, 'Failed to revoke sessions'));
  return (await response.json()) as { revoked_count: number };
}
