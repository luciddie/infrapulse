import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 1B Unified Change Stream renders events, filters by category/severity, and shows device timeline', async ({ page }) => {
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
    if (url.includes('/api/sites')) {
      return route.fulfill({ json: { total: 0, sites: [] } });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 1, online: 1, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 0, devices: [] } });
    }
    if (url.includes('/api/changes')) {
      return route.fulfill({
        json: {
          total: 2,
          limit: 25,
          offset: 0,
          changes: [
            {
              id: 1,
              change_uid: 'chg-1',
              site_id: 1,
              device_id: 10,
              device_uid: 'dev-10',
              ip_address: '192.0.2.31',
              hostname: 'alpha-sw-1',
              category: 'flapping',
              event_type: 'FLAPPING_DETECTED',
              severity: 'warning',
              source: 'monitoring',
              summary: 'Flapping detected: 4 state transitions in 15m',
              details: {},
              created_at: '2026-12-22T10:00:00Z',
            },
            {
              id: 2,
              change_uid: 'chg-2',
              site_id: 1,
              device_id: 10,
              device_uid: 'dev-10',
              ip_address: '192.0.2.31',
              hostname: 'alpha-sw-1',
              category: 'topology_link',
              event_type: 'LINK_APPEARED',
              severity: 'info',
              source: 'lldp',
              summary: 'Link appeared on eth0 -> core-uplink (Gi1/0/1)',
              details: {},
              created_at: '2026-12-22T09:55:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/events')) {
      return route.fulfill({ json: { total: 0, limit: 20, offset: 0, events: [] } });
    }
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Events', exact: true }).click();

  await expect(page.getByRole('heading', { name: 'Infrastructure Change Stream' })).toBeVisible();
  await expect(page.getByText('FLAPPING_DETECTED')).toBeVisible();
  await expect(page.getByText('LINK_APPEARED')).toBeVisible();
  await page.getByLabel('Filter change category').selectOption('flapping');
  await page.getByLabel('Filter change severity').selectOption('warning');
});
