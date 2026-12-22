import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 1A Multi-Site UI: site switcher, Sites overview, and site-scoped device query', async ({ page }) => {
  const seenDeviceUrls: string[] = [];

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
    if (url.includes('/api/sites/summary')) {
      return route.fulfill({
        json: {
          total: 2,
          sites: [
            {
              id: 10,
              site_uid: 'site-uid-10',
              code: 'north-campus',
              name: 'North Campus',
              timezone: 'UTC',
              cidr_blocks: ['192.0.2.0/24'],
              sla_target_pct: 99.9,
              contact_info: null,
              status: 'active',
              notes: null,
              devices_total: 12,
              devices_online: 11,
              devices_offline: 1,
              devices_unknown: 0,
              open_incidents: 1,
              agents_total: 1,
              agents_online: 1,
              integrations_total: 2,
            },
            {
              id: 20,
              site_uid: 'site-uid-20',
              code: 'south-hub',
              name: 'South Hub',
              timezone: 'UTC',
              cidr_blocks: ['192.0.2.0/24'],
              sla_target_pct: 99.5,
              contact_info: null,
              status: 'active',
              notes: null,
              devices_total: 8,
              devices_online: 8,
              devices_offline: 0,
              devices_unknown: 0,
              open_incidents: 0,
              agents_total: 1,
              agents_online: 1,
              integrations_total: 1,
            },
          ],
        },
      });
    }
    if (url.includes('/api/sites')) {
      return route.fulfill({
        json: {
          total: 2,
          sites: [
            { id: 10, code: 'north-campus', name: 'North Campus' },
            { id: 20, code: 'south-hub', name: 'South Hub' },
          ],
        },
      });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 12, online: 11, offline: 1, unknown: 0 } });
    }
    if (url.includes('/api/devices/facets')) {
      return route.fulfill({ json: { vendors: [], categories: [], sites: ['North Campus', 'South Hub'] } });
    }
    if (url.includes('/api/devices')) {
      seenDeviceUrls.push(url);
      return route.fulfill({ json: { total: 0, devices: [] } });
    }
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // Topbar site switcher lists All sites + North Campus + South Hub
  const switcher = page.getByLabel('Active site');
  await expect(switcher).toBeVisible();
  await switcher.selectOption('10');

  // Navigate to Sites overview and verify both site cards render cleanly
  await page.getByRole('button', { name: 'Sites', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'North Campus' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'South Hub' })).toBeVisible();

  // Navigate to Devices and verify site_id=10 is forwarded
  await page.getByRole('button', { name: 'Devices', exact: true }).click();
  await page.waitForTimeout(300);
  expect(seenDeviceUrls.some((u) => u.includes('site_id=10'))).toBe(true);
});
