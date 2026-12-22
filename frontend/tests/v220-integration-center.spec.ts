import { expect, test } from '@playwright/test';

test('v2.2.0 Integration Center manages mock connections, diagnostics, schedules, and run history', async ({ page }) => {
  const connections: Array<Record<string, unknown>> = [];

  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    const method = route.request().method();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { api_auth_enabled: false, authenticated: false, needs_setup: false, setup_requires_token: false } });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({ json: { version: '2.2.0', build_sha: 'test', deployment_profile: 'generic', site_name: 'Lab' } });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 1, online: 1, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 1, devices: [] } });
    }
    if (url.includes('/api/integration-sdk/connections/1/diagnose') && method === 'POST') {
      return route.fulfill({
        json: {
          connection_id: 1,
          vendor: 'mikrotik',
          mock_mode: true,
          healthy: true,
          checks: [{ check: 'transport', ok: true, detail: 'Mock collector ready for mikrotik' }],
          recommendations: [],
        },
      });
    }
    if (url.includes('/api/integration-sdk/connections/1/collect') && method === 'POST') {
      return route.fulfill({
        json: {
          run: { id: 10, connection_id: 1, status: 'completed', observations_count: 3, structured_error: null, completed_at: '2026-12-21T12:00:00Z' },
          connection: connections[0],
        },
      });
    }
    if (url.includes('/api/integration-sdk/connections/1/runs')) {
      return route.fulfill({
        json: {
          runs: [{ id: 10, connection_id: 1, status: 'completed', observations_count: 3, structured_error: null, completed_at: '2026-12-21T12:00:00Z' }],
        },
      });
    }
    if (url.includes('/api/integration-sdk/connections') && method === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const created = {
        id: 1,
        name: body.name,
        vendor: body.vendor,
        host: body.host,
        port: null,
        protocol: 'readonly',
        enabled: true,
        has_credentials: false,
        capabilities: ['system_info', 'arp_entry', 'dhcp_lease'],
        freshness_ttl_seconds: 300,
        freshness: 'fresh',
        schedule_interval_seconds: body.schedule_interval_seconds ?? 300,
        next_run_at: '2026-12-21T12:05:00Z',
        mock_mode: Boolean(body.mock_mode),
        last_validated_at: null,
        last_collected_at: null,
        last_error: null,
      };
      connections.push(created);
      return route.fulfill({ status: 201, json: { connection: created } });
    }
    if (url.includes('/api/integration-sdk/connections')) {
      return route.fulfill({ json: { connections } });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Integrations' }).click();
  await expect(page.getByRole('heading', { name: 'Integration Center' })).toBeVisible();

  await page.getByPlaceholder('Lab MikroTik Mock').fill('Lab MikroTik Mock');
  await page.getByRole('button', { name: 'Add connection' }).click();
  await expect(page.getByText('Integration connection created.')).toBeVisible();
  await page.getByLabel('Search connections').fill('missing collector');
  await expect(page.getByText('No matching connections.')).toBeVisible();
  await page.getByLabel('Search connections').fill('');
  await page.getByLabel('Filter connections').selectOption('mock');
  await expect(page.getByText('Lab MikroTik Mock', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Diagnose' }).first().click();
  await expect(page.getByText('Mock collector ready for mikrotik')).toBeVisible();

  await page.getByRole('button', { name: 'Collect' }).first().click();
  await expect(page.getByText('Collection completed: 3 observations.')).toBeVisible();
  await page.route('**/api/integration-sdk/connections/1', route => route.fulfill({ status: 503 }));
  await page.getByRole('button', { name: 'Creds', exact: true }).click();
  await page.getByPlaceholder('New secret / password').fill('fictional-test-value');
  await page.getByRole('button', { name: 'Save encrypted' }).click();
  await expect(page.getByText('Connection update failed (503)')).toBeVisible();
  await expect(page.getByText('Encrypted credentials updated.')).toHaveCount(0);
});
