import { expect, test } from '@playwright/test';

test('initial admin setup, session persistence, page preservation, and account security UI', async ({ page }) => {
  let needsSetup = true;
  let authenticated = false;
  let csrfToken = 'csrf-token-123';
  let sessionExpired = false;

  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const url = req.url();
    const method = req.method();

    if (url.endsWith('/api/auth/status')) {
      return route.fulfill({
        json: {
          api_auth_enabled: true,
          needs_setup: needsSetup,
          setup_requires_token: needsSetup,
          authenticated,
          user: authenticated
            ? {
                id: 1,
                username: 'admin',
                display_name: 'Ops Admin',
                role: 'admin',
                password_changed_at: '2026-12-09T05:00:00Z',
              }
            : null,
          csrf_token: authenticated ? csrfToken : null,
          session_expires_at: authenticated ? '2026-12-10T05:00:00Z' : undefined,
          remember_me: false,
        },
      });
    }

    if (url.endsWith('/api/auth/setup') && method === 'POST') {
      needsSetup = false;
      authenticated = true;
      return route.fulfill({
        status: 201,
        json: {
          user: {
            id: 1,
            username: 'admin',
            display_name: 'Ops Admin',
            role: 'admin',
            password_changed_at: '2026-12-09T05:00:00Z',
          },
          csrf_token: csrfToken,
          session_expires_at: '2026-12-10T05:00:00Z',
        },
      });
    }

    if (url.endsWith('/api/auth/login') && method === 'POST') {
      authenticated = true;
      sessionExpired = false;
      return route.fulfill({
        json: {
          user: {
            id: 1,
            username: 'admin',
            display_name: 'Ops Admin',
            role: 'admin',
            password_changed_at: '2026-12-09T05:00:00Z',
          },
          csrf_token: csrfToken,
          session_expires_at: '2027-01-08T05:00:00Z',
          remember_me: true,
        },
      });
    }

    if (url.endsWith('/api/auth/logout') && method === 'POST') {
      expect(req.headers()['x-csrf-token']).toBe(csrfToken);
      authenticated = false;
      return route.fulfill({ json: { status: 'logged_out' } });
    }

    if (url.endsWith('/api/auth/sessions')) {
      return route.fulfill({
        json: {
          sessions: [
            {
              id: '00000000-0000-0000-0000-000000000001',
              ip_address: '127.0.0.1',
              user_agent: 'Playwright',
              remember_me: true,
              created_at: '2026-12-09T05:00:00Z',
              last_seen_at: '2026-12-09T05:01:00Z',
              expires_at: '2027-01-08T05:00:00Z',
              is_current: true,
            },
          ],
        },
      });
    }

    if (url.endsWith('/api/auth/change-password') && method === 'POST') {
      expect(req.headers()['x-csrf-token']).toBe(csrfToken);
      return route.fulfill({ json: { status: 'password_updated', revoked_other_sessions: 0 } });
    }

    if (!authenticated || sessionExpired) {
      return route.fulfill({ status: 401, json: { detail: 'Invalid or missing API key' } });
    }

    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 437, online: 430, offline: 7, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 437, devices: [] } });
    }
    if (url.includes('/api/services')) {
      return route.fulfill({ json: { services: [] } });
    }
    if (url.includes('/api/monitoring/config')) {
      return route.fulfill({
        json: {
          enabled: false,
          interval_seconds: 60,
          workers: 4,
          device_failure_threshold: 3,
          service_failure_threshold: 3,
          scheduler_running: false,
          configuration_source: 'environment',
          network_policy_enabled: true,
          telegram_enabled: false,
        },
      });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({
        json: {
          name: 'InfraPulse',
          version: '1.9.0',
          build_sha: '94b8a9c',
          deployment_profile: 'hotel',
          site_name: 'Cosmos Stay',
          oui: { available: true, record_count: 40562, updated_at: null, error: null },
        },
      });
    }
    return route.fulfill({ json: {} });
  });

  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready', database: 'connected' } }));

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Create administrator account' })).toBeVisible();

  await page.getByLabel('Username').fill('admin');
  await page.getByLabel('Display name (optional)').fill('Ops Admin');
  await page.getByLabel('Bootstrap setup token or API key').fill('bootstrap-token-1234567890');
  await page.getByLabel('Password', { exact: true }).fill('StrongPassword123!');
  await page.getByLabel('Confirm password').fill('StrongPassword123!');
  await page.getByRole('button', { name: 'Create administrator' }).click();

  await expect(page.getByRole('heading', { name: 'Your infrastructure.' })).toBeVisible();
  await expect(page.locator('.side-user')).toContainText('Ops Admin');

  // Navigate to Settings -> Account & Security
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByRole('heading', { name: 'Account & Security' })).toBeVisible();
  await expect(page.getByText('Current session')).toBeVisible();
  await expect(page.getByLabel('Current password')).toBeHidden();
  await page.getByText('Change password', { exact: true }).click();
  await expect(page.getByLabel('Current password')).toBeVisible();
  await page.getByText('Change password', { exact: true }).click();

  // Simulate session expiration and verify redirect to Login + page preservation after re-login
  sessionExpired = true;
  await page.getByRole('button', { name: 'Refresh data' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in to InfraPulse' })).toBeVisible();

  await page.getByLabel('Username').fill('admin');
  await page.getByLabel('Password', { exact: true }).fill('StrongPassword123!');
  await page.getByLabel('Remember me for 30 days').check();
  await page.getByRole('button', { name: 'Sign in' }).click();

  // Preserved Settings page restored after sign-in
  await expect(page.getByRole('heading', { name: 'Account & Security' })).toBeVisible();

  // Logout returns to Login screen
  await page.getByRole('button', { name: 'Log out' }).first().click();
  await expect(page.getByRole('heading', { name: 'Sign in to InfraPulse' })).toBeVisible();
});

test('shows backend unavailable screen with retry when API returns 503', async ({ page }) => {
  let down = true;
  await page.route('**/api/auth/status', async (route) => {
    if (down) {
      return route.fulfill({ status: 503, json: { detail: 'Service unavailable' } });
    }
    return route.fulfill({
      json: {
        api_auth_enabled: true,
        needs_setup: false,
        setup_requires_token: false,
        authenticated: false,
        user: null,
        csrf_token: 'csrf-123',
      },
    });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Backend unavailable' })).toBeVisible();
  down = false;
  await page.getByRole('button', { name: 'Retry connection' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in to InfraPulse' })).toBeVisible();
});
