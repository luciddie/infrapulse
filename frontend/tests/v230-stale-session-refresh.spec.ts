import { expect, test } from '@playwright/test';

type MockDevice = {
  id: number;
  device_uid: string;
  ip_address: string;
  hostname: string;
  vendor: string;
  category: string;
  site: string | null;
  site_id: number | null;
  mac_address: string;
  status: string;
  last_seen: string;
};

const SITE_A = { id: 1, code: 'site-a', name: 'Site A' };
const SITE_B = { id: 2, code: 'site-b', name: 'Site B' };

const DEV_A: MockDevice = {
  id: 101,
  device_uid: 'uid-site-a',
  ip_address: '10.10.1.10',
  hostname: 'sw-site-a',
  vendor: 'MikroTik',
  category: 'Managed Switch',
  site: 'Site A',
  site_id: 1,
  mac_address: '00:11:22:33:44:01',
  status: 'online',
  last_seen: '2026-12-27T08:00:00Z',
};

const DEV_B: MockDevice = {
  id: 102,
  device_uid: 'uid-site-b',
  ip_address: '10.20.2.20',
  hostname: 'ap-site-b',
  vendor: 'Cudy',
  category: 'Access Point',
  site: 'Site B',
  site_id: 2,
  mac_address: '00:11:22:33:44:02',
  status: 'online',
  last_seen: '2026-12-27T08:01:00Z',
};

const DEV_NULL: MockDevice = {
  id: 103,
  device_uid: 'uid-nosite',
  ip_address: '10.99.0.1',
  hostname: 'gw-nosite',
  vendor: 'MikroTik',
  category: 'Router',
  site: null,
  site_id: null,
  mac_address: '00:11:22:33:44:03',
  status: 'online',
  last_seen: '2026-12-27T08:02:00Z',
};

for (const role of ['operator', 'viewer'] as const) {
  test(`v2.3.0-rc.12 ${role}: A+B -> A -> [] tab return & Devices -> Overview clears revoked data and keeps Site A`, async ({ page }) => {
    let phase: 'ab' | 'a_only' | 'empty' = 'ab';
    let devicesCallsSinceReset = 0;

    await page.route('**/api/**', async (route) => {
      const url = route.request().url();
      const allowedSites = phase === 'ab' ? [SITE_A, SITE_B] : phase === 'a_only' ? [SITE_A] : [];
      const allowedDevices = phase === 'ab' ? [DEV_A, DEV_B] : phase === 'a_only' ? [DEV_A] : [];

      if (url.includes('/api/auth/status')) {
        return route.fulfill({
          json: {
            api_auth_enabled: true,
            needs_setup: false,
            authenticated: true,
            user: { id: 10, username: `${role}-user`, display_name: `Lab ${role}`, role },
            remember_me: false,
          },
        });
      }
      if (url.includes('/api/system/info')) {
        return route.fulfill({ json: { site_name: 'Lab Workspace', deployment_profile: 'lab' } });
      }
      if (url.includes('/api/sites')) {
        return route.fulfill({ json: { total: allowedSites.length, sites: allowedSites } });
      }
      if (url.includes('/api/devices/summary')) {
        return route.fulfill({
          json: { total: allowedDevices.length, online: allowedDevices.length, offline: 0, unknown: 0 },
        });
      }
      if (url.includes('/api/devices/facets')) {
        return route.fulfill({
          json: { vendors: [], categories: [], sites: allowedSites.map((s) => s.name) },
        });
      }
      if (url.includes('/api/devices/') && url.includes('/health')) {
        return route.fulfill({ json: { checks: [] } });
      }
      if (url.includes('/api/devices/') && (url.includes('/audit') || url.includes('/history') || url.includes('/intelligence'))) {
        return route.fulfill({ json: { entries: [], events: [], links: [] } });
      }
      if (url.includes('/api/devices')) {
        if (url.includes('/api/devices?')) devicesCallsSinceReset += 1;
        return route.fulfill({ json: { total: allowedDevices.length, devices: allowedDevices } });
      }
      if (url.includes('/api/monitoring-policies/freshness')) {
        return route.fulfill({ json: { queue: { queued: 0, running: 0, failed: 0 }, devices: [] } });
      }
      if (url.includes('/api/dashboard/layout')) {
        return route.fulfill({ json: { owner_key: role, customized: false, widgets: [], catalog: [] } });
      }
      if (url.includes('/api/dashboard/widgets-data')) {
        return route.fulfill({
          json: {
            generated_at: '2026-12-27T08:00:00Z',
            sla_incidents: { avg_uptime_pct: 100, sla_met_count: allowedDevices.length, sla_breached_count: 0, avg_mttr_seconds: null, open_incidents: 0, critical_open: 0, acknowledged_open: 0, resolved_24h: 0 },
            infrastructure_health: { total: allowedDevices.length, online: allowedDevices.length, offline: 0, unknown: 0, insufficient_data_count: 0, stale_count: 0 },
            agents_integrations: { total_agents: 0, online_agents: 0, offline_agents: 0, queued_jobs: 0, running_jobs: 0, failed_jobs: 0, total_integrations: 0, healthy_integrations: 0, error_integrations: 0 },
            performance_latency: { total_samples: 0, points: [] },
          },
        });
      }
      if (url.includes('/api/topology/chains')) {
        return route.fulfill({ json: { chains: [] } });
      }
      if (url.includes('/api/integration-sdk/')) {
        return route.fulfill({ json: { available: false } });
      }
      return route.fulfill({ json: {} });
    });

    await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');

    // 1. Initially A+B are visible on Overview
    await expect(page.getByText('sw-site-a', { exact: true }).first()).toBeVisible();
    await expect(page.getByText('ap-site-b', { exact: true }).first()).toBeVisible();

    // 2. Navigate to Devices, select Site B device & open its inspector
    await page.getByRole('button', { name: 'Devices', exact: true }).first().click();
    await expect(page.getByText('ap-site-b', { exact: true }).first()).toBeVisible();
    await page.getByRole('checkbox', { name: 'Select 10.20.2.20' }).check();
    await expect(page.getByText('Selected: 1')).toBeVisible();
    await page.getByRole('button', { name: /ap-site-b/i }).click();
    await expect(page.getByLabel('Device details')).toBeVisible();

    // 3. Revoke Site B (leaving Site A) and fire simultaneous focus + visibilitychange
    phase = 'a_only';
    devicesCallsSinceReset = 0;
    await page.evaluate(() => {
      window.dispatchEvent(new Event('focus'));
      document.dispatchEvent(new Event('visibilitychange'));
    });

    // Site B disappears, inspector closes, bulk selection clears, Site A remains visible
    await expect(page.getByText('ap-site-b', { exact: true })).toHaveCount(0);
    await expect(page.getByLabel('Device details')).toHaveCount(0);
    await expect(page.getByText('Selected: 1')).toHaveCount(0);
    await expect(page.getByText('sw-site-a', { exact: true }).first()).toBeVisible();
    // Both Overview data + Devices inventory fetched once (coalesced focus + visibilitychange = 2 device calls, not 4)
    expect(devicesCallsSinceReset).toBeLessThanOrEqual(2);

    // 4. Revoke all Sites ([]) and navigate Devices -> Overview without clicking Refresh data
    phase = 'empty';
    await page.getByRole('button', { name: 'Overview', exact: true }).first().click();
    await expect(page.getByText('sw-site-a', { exact: true })).toHaveCount(0);
    await expect(page.getByText('No records to display.')).toBeVisible();
  });

  test(`v2.3.0-rc.12 ${role}: global_access -> [] clears all devices and ignores stale delayed responses`, async ({ page }) => {
    let phase: 'global' | 'empty' = 'global';
    let delayFirstEmptyBatch = false;
    let releaseDelayedResponse: (() => void) | null = null;

    await page.route('**/api/**', async (route) => {
      const url = route.request().url();
      const allowedSites = phase === 'global' ? [SITE_A, SITE_B] : [];
      const allowedDevices = phase === 'global' ? [DEV_A, DEV_B, DEV_NULL] : [];

      if (url.includes('/api/auth/status')) {
        return route.fulfill({
          json: {
            api_auth_enabled: true,
            needs_setup: false,
            authenticated: true,
            user: { id: 11, username: `${role}-global`, display_name: `Global ${role}`, role },
            remember_me: false,
          },
        });
      }
      if (url.includes('/api/system/info')) {
        return route.fulfill({ json: { site_name: 'Lab Workspace', deployment_profile: 'lab' } });
      }
      if (url.includes('/api/sites')) {
        return route.fulfill({ json: { total: allowedSites.length, sites: allowedSites } });
      }
      if (url.includes('/api/devices/summary')) {
        return route.fulfill({
          json: { total: allowedDevices.length, online: allowedDevices.length, offline: 0, unknown: 0 },
        });
      }
      if (url.includes('/api/devices')) {
        if (delayFirstEmptyBatch) {
          delayFirstEmptyBatch = false;
          await new Promise<void>((resolve) => {
            releaseDelayedResponse = resolve;
          });
          return route.fulfill({ json: { total: 3, devices: [DEV_A, DEV_B, DEV_NULL] } });
        }
        return route.fulfill({ json: { total: allowedDevices.length, devices: allowedDevices } });
      }
      if (url.includes('/api/monitoring-policies/freshness')) {
        return route.fulfill({ json: { queue: { queued: 0, running: 0, failed: 0 }, devices: [] } });
      }
      if (url.includes('/api/dashboard/layout')) {
        return route.fulfill({ json: { owner_key: role, customized: false, widgets: [], catalog: [] } });
      }
      if (url.includes('/api/dashboard/widgets-data')) {
        return route.fulfill({
          json: {
            generated_at: '2026-12-27T08:00:00Z',
            sla_incidents: { avg_uptime_pct: 100, sla_met_count: allowedDevices.length, sla_breached_count: 0, avg_mttr_seconds: null, open_incidents: 0, critical_open: 0, acknowledged_open: 0, resolved_24h: 0 },
            infrastructure_health: { total: allowedDevices.length, online: allowedDevices.length, offline: 0, unknown: 0, insufficient_data_count: 0, stale_count: 0 },
            agents_integrations: { total_agents: 0, online_agents: 0, offline_agents: 0, queued_jobs: 0, running_jobs: 0, failed_jobs: 0, total_integrations: 0, healthy_integrations: 0, error_integrations: 0 },
            performance_latency: { total_samples: 0, points: [] },
          },
        });
      }
      if (url.includes('/api/topology/chains')) {
        return route.fulfill({ json: { chains: [] } });
      }
      if (url.includes('/api/integration-sdk/')) {
        return route.fulfill({ json: { available: false } });
      }
      return route.fulfill({ json: {} });
    });

    await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');

    await expect(page.getByText('gw-nosite', { exact: true }).first()).toBeVisible();

    // Trigger a slow stale request, then immediately revoke all sites and refresh
    delayFirstEmptyBatch = true;
    await page.getByRole('button', { name: 'Refresh data' }).click();
    phase = 'empty';
    await page.evaluate(() => {
      window.dispatchEvent(new Event('focus'));
    });

    await expect(page.getByText('No records to display.')).toBeVisible();
    // Release the delayed old response and verify stale hidden devices do NOT return
    if (releaseDelayedResponse) {
      releaseDelayedResponse();
    }
    await page.waitForTimeout(150);
    await expect(page.getByText('gw-nosite', { exact: true })).toHaveCount(0);
    await expect(page.getByText('ap-site-b', { exact: true })).toHaveCount(0);
    await expect(page.getByText('No records to display.')).toBeVisible();
  });
}

test('v2.3.0-rc.12 clears cached data on 403 and 401 responses', async ({ page }) => {
  let mode: 'ok' | 'forbidden' | 'unauthorized' = 'ok';

  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({
        json: {
          api_auth_enabled: true,
          needs_setup: false,
          authenticated: true,
          user: { id: 12, username: 'operator-401', display_name: 'Op', role: 'operator' },
          remember_me: false,
        },
      });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({ json: { site_name: 'Lab Workspace', deployment_profile: 'lab' } });
    }
    if (url.includes('/api/sites')) {
      if (mode === 'unauthorized') return route.fulfill({ status: 401, json: { detail: 'Session expired' } });
      return route.fulfill({ json: { total: 1, sites: [SITE_A] } });
    }
    if (url.includes('/api/devices')) {
      if (mode === 'forbidden') return route.fulfill({ status: 403, json: { detail: 'Forbidden' } });
      if (mode === 'unauthorized') return route.fulfill({ status: 401, json: { detail: 'Unauthorized' } });
      return route.fulfill({ json: { total: 1, devices: [DEV_A] } });
    }
    if (url.includes('/api/monitoring-policies/freshness')) {
      return route.fulfill({ json: { queue: { queued: 0, running: 0, failed: 0 }, devices: [] } });
    }
    if (url.includes('/api/dashboard/layout')) {
      return route.fulfill({ json: { owner_key: 'operator', customized: false, widgets: [], catalog: [] } });
    }
    if (url.includes('/api/dashboard/widgets-data')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-27T08:00:00Z',
          sla_incidents: { avg_uptime_pct: 100, sla_met_count: 1, sla_breached_count: 0, avg_mttr_seconds: null, open_incidents: 0, critical_open: 0, acknowledged_open: 0, resolved_24h: 0 },
          infrastructure_health: { total: 1, online: 1, offline: 0, unknown: 0, insufficient_data_count: 0, stale_count: 0 },
          agents_integrations: { total_agents: 0, online_agents: 0, offline_agents: 0, queued_jobs: 0, running_jobs: 0, failed_jobs: 0, total_integrations: 0, healthy_integrations: 0, error_integrations: 0 },
          performance_latency: { total_samples: 0, points: [] },
        },
      });
    }
    if (url.includes('/api/topology/chains')) {
      return route.fulfill({ json: { chains: [] } });
    }
    if (url.includes('/api/integration-sdk/')) {
      return route.fulfill({ json: { available: false } });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  await expect(page.getByText('sw-site-a', { exact: true }).first()).toBeVisible();

  // 403 clears data
  mode = 'forbidden';
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.getByText('sw-site-a', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('alert')).toContainText('403');

  // 401 signs out and clears data
  mode = 'unauthorized';
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.getByText('Your session expired or was revoked. Sign in again to continue.')).toBeVisible();
  await expect(page.getByText('sw-site-a', { exact: true })).toHaveCount(0);
});
