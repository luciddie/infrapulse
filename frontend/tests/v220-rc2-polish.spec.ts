import { expect, test } from '@playwright/test';

test('v2.2.0-rc.2 UX polish: sidebar collapse, devices table & facets, tabbed inspector, session diagnostics', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({
        json: {
          api_auth_enabled: true,
          needs_setup: false,
          authenticated: true,
          user: { id: 1, username: 'admin', display_name: 'Lab Admin', role: 'admin' },
          remember_me: false,
        },
      });
    }
    if (url.includes('/api/devices/facets')) {
      return route.fulfill({
        json: {
          vendors: ['MikroTik', 'ORIGO'],
          categories: ['Router', 'Managed Switch'],
          sites: ['Lab Core'],
        },
      });
    }
    if (url.includes('/api/devices/1/details-bundle')) {
      return route.fulfill({
        json: {
          device_id: 1,
          interfaces: [{ id: 10, name: 'ether1', mac_address: 'aa:bb:cc:dd:ee:01', admin_status: 'up', oper_status: 'up', speed_bps: 1000000000 }],
          connections: [],
          incidents: [{ id: 5, reason: 'High latency', severity: 'warning', status: 'open', started_at: '2026-12-21T10:00:00Z' }],
        },
      });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 1, online: 1, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({
        json: {
          total: 1,
          devices: [
            {
              id: 1,
              device_uid: 'dev-uid-001',
              ip_address: '192.0.2.1',
              hostname: 'core-gw',
              display_name: 'Core Gateway',
              vendor: 'MikroTik',
              category: 'Router',
              site: 'Lab Core',
              mac_address: 'aa:bb:cc:dd:ee:01',
              status: 'online',
              last_seen: '2026-12-21T10:00:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({
        json: {
          version: '2.2.0-rc.2',
          build_sha: 'testsha',
          deployment_profile: 'lab',
          site_name: 'Lab Cluster',
          oui: { available: true, record_count: 38000, updated_at: '2026-12-21T00:00:00Z', error: null },
        },
      });
    }
    return route.fulfill({ json: { items: [], events: [], notifications: [], runs: [], dashboards: [], rules: [], policies: [], schedules: [] } });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // Compact sidebar toggle
  await page.getByRole('button', { name: 'Compact sidebar' }).click();
  await expect(page.locator('.shell.compact')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  const drawer = page.getByRole('dialog', { name: 'Workspace navigation' });
  await expect(drawer.getByRole('button', { name: 'Overview', exact: true })).toBeVisible();
  await drawer.getByRole('textbox', { name: 'Find a section' }).fill('nonexistent');
  await expect(drawer.getByText('No matching sections.')).toBeVisible();
  await drawer.getByRole('textbox', { name: 'Find a section' }).fill('reports');
  await expect(drawer.getByRole('button', { name: 'Reports', exact: true })).toBeVisible();
  await drawer.getByRole('button', { name: 'Reports', exact: true }).click();
  await expect(drawer).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Toggle navigation' })).toBeFocused();
  await page.getByRole('button', { name: 'Toggle navigation' }).click();
  await drawer.getByRole('button', { name: 'Devices', exact: true }).click();
  await expect(page.getByLabel('Filter device vendor')).toBeHidden();
  await page.getByRole('button', { name: 'Show filters' }).click();
  await expect(page.getByLabel('Filter device vendor')).toBeVisible();
  await page.getByRole('button', { name: 'Hide filters' }).click();
  await expect(page.getByLabel('Filter device vendor')).toBeHidden();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole('button', { name: 'Expand sidebar' }).click();
  await expect(page.locator('.shell.compact')).toHaveCount(0);

  // Devices facets + Table/Cards view + Tabbed Inspector
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Devices', exact: true }).click();
  await expect(page.getByLabel('Filter device vendor')).toContainText('MikroTik');
  await page.getByRole('checkbox', { name: 'Select 192.0.2.1' }).check();
  await expect(page.getByText('Selected: 1')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Device details' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Clear selection' }).click();
  await page.getByRole('button', { name: 'Table' }).click();
  await expect(page.locator('table.data-table')).toBeVisible();
  await page.getByRole('button', { name: 'Core Gateway', exact: true }).press('Enter');

  const inspector = page.getByRole('region', { name: 'Device details' });
  await expect(inspector).toBeVisible();
  await inspector.getByRole('tab', { name: 'Network' }).click();
  await expect(inspector.getByText('ether1')).toBeVisible();
  await inspector.getByRole('tab', { name: /Incidents/ }).click();
  await expect(inspector.getByText('High latency')).toBeVisible();

  // An unavailable bundle must never be shown as an empty incident history.
  await inspector.getByRole('button', { name: 'Close details' }).click();
  await page.route('**/api/devices/1/details-bundle', (route) => route.fulfill({ status: 503 }));
  await page.getByRole('row', { name: /Core Gateway/ }).click();
  await inspector.getByRole('tab', { name: 'Incidents' }).click();
  await expect(inspector.getByRole('alert')).toContainText('Device details are unavailable');
  await expect(inspector.getByText('No incidents recorded for this device.')).toHaveCount(0);

  // Diagnostics accessible via session without manual API key prompt
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Diagnostics', exact: true }).click();
  await expect(page.getByText('Enter an API key')).toHaveCount(0);
});
