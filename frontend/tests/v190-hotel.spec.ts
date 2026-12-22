import { expect, test } from '@playwright/test';

test('v1.9.0 hotel pages render real API structures cleanly', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 1, online: 1, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/hotel/sber-tv-candidates')) {
      return route.fulfill({
        json: {
          total: 1,
          confirmed: 0,
          probable: 1,
          unidentified: 0,
          candidates: [
            {
              device_id: 1,
              ip_address: '192.168.6.10',
              mac_address: 'aa:bb:cc:dd:ee:02',
              vendor: 'Guangzhou Shiyuan Electronic Technology Company Limited',
              tv_state: 'Probable TV',
              evidence: [{ signal: 'mac_oui', value: 'Shiyuan', weight: 'probable' }],
            },
          ],
        },
      });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({
        json: {
          total: 1,
          devices: [
            {
              id: 1,
              ip_address: '192.168.4.90',
              hostname: 'origo-sw1',
              vendor: 'Guangdong UNIPOE IoT Technology Co.,Ltd.',
              mac_address: 'aa:bb:cc:dd:ee:90',
              category: 'Managed Switch',
              status: 'online',
              last_seen: '2026-12-08T10:00:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/agents/jobs')) {
      return route.fulfill({ json: { jobs: [] } });
    }
    if (url.includes('/api/agents')) {
      return route.fulfill({
        json: {
          agents: [
            {
              id: 1,
              agent_uid: '00000000-0000-0000-0000-000000000001',
              name: 'cosmos-windows-agent',
              hostname: 'WIN-NOC',
              platform: 'windows',
              agent_version: '1.9.0',
              status: 'online',
              allowed_cidrs: '192.168.0.0/20',
              interfaces: [],
              active_interface: { name: 'Wi-Fi', ip: '192.168.3.223', prefix: 20 },
              capabilities: {},
              last_heartbeat_at: '2026-12-08T10:00:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/hotel/rooms')) {
      return route.fulfill({
        json: {
          total: 1,
          rooms: [
            {
              id: 1,
              hotel_name: 'Cosmos Stay',
              building: 'Main',
              section: 'A',
              floor: '3',
              room_number: '305',
              zone: 'Guest',
              notes: null,
              devices: [],
            },
          ],
        },
      });
    }
    if (url.includes('/api/topology/chains')) {
      return route.fulfill({ json: { total: 0, chains: [] } });
    }
    if (url.includes('/api/segmentation/findings')) {
      return route.fulfill({
        json: {
          total: 1,
          findings: [
            {
              id: 'seg-1',
              severity: 'high',
              finding_type: 'missing_vlan',
              summary: 'Expected VLAN 30 is missing',
              resolution_status: 'open',
            },
          ],
        },
      });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({
        json: {
          name: 'InfraPulse',
          version: '1.9.0',
          build_sha: 'testsha',
          deployment_profile: 'generic',
          site_name: 'Local Infrastructure',
          oui: { available: true, record_count: 38000, updated_at: '2026-12-09T00:00:00Z', error: null },
        },
      });
    }
    if (url.includes('/api/integrations/status')) {
      return route.fulfill({
        json: {
          mikrotik: { mode: 'read_only', profiles_configured: 0, detected_routers: [] },
          origo: { mode: 'read_only_probe_required', detected_switches: [] },
        },
      });
    }
    if (url.includes('/api/notifications/channels')) {
      return route.fulfill({
        json: { channels: [{ channel: 'internal', enabled: true, configured: true }], supported_events: [] },
      });
    }
    if (url.includes('/api/notifications/history')) {
      return route.fulfill({ json: { notifications: [] } });
    }
    if (url.includes('/api/reports/hotel-summary')) {
      return route.fulfill({ json: { hotel: 'Cosmos Stay', total_devices: 1, categories: {} } });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('button', { name: 'Network Agents' }).click();
  await expect(page.getByRole('cell', { name: 'cosmos-windows-agent' })).toBeVisible();

  await page.getByRole('button', { name: 'Hotel Rooms' }).click();
  await expect(page.getByText('Room 305 (Main)')).toBeVisible();
  await page.setViewportSize({ width: 360, height: 800 });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });

  await page.getByRole('button', { name: 'Televisions' }).click();
  await expect(page.getByText('Probable TV')).toBeVisible();

  await page.getByRole('button', { name: 'Integrations' }).click();
  await expect(page.getByText('read_only_probe_required')).toBeVisible();
  await expect(page.getByText('Expected VLAN 30 is missing')).toBeVisible();

  await page.getByRole('button', { name: 'Reports' }).click();
  await expect(page.getByRole('region', { name: 'Infrastructure summary' }).getByText('Cosmos Stay', { exact: true })).toBeVisible();
  await page.getByText('Raw Report JSON').click();
  await expect(page.locator('pre').getByText('Cosmos Stay')).toBeVisible();

  await page.getByRole('button', { name: 'Settings' }).first().click();
  await expect(page.getByText('1.9.0')).toBeVisible();
  await expect(page.getByText('38000 records')).toBeVisible();
});
