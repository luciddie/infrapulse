import { expect, test } from '@playwright/test';

test('v2.2.0 SprutHub-style Connection Map renders device hierarchy, confirmed links, and click-to-inspect', async ({ page }) => {
  const devices = [
    { id: 1, ip_address: '192.168.1.1', hostname: 'Core-CCR2004', vendor: 'MikroTik', category: 'Router', status: 'online', last_seen: '2026-12-21T08:00:00Z' },
    { id: 2, ip_address: '192.168.4.90', hostname: 'ORIGO-SW-1', vendor: 'ORIGO', category: 'Managed Switch', status: 'online', last_seen: '2026-12-21T08:00:00Z' },
    { id: 3, ip_address: '192.168.2.50', hostname: 'AP-101', vendor: 'Cudy', category: 'Access Point', status: 'online', last_seen: '2026-12-21T08:00:00Z' },
    { id: 4, ip_address: '192.168.10.22', hostname: 'Offline-Phone', vendor: 'Fanvil', category: 'IP Phone', status: 'offline', last_seen: '2026-12-20T08:00:00Z' },
  ];

  await page.route('**/ready', (r) => r.fulfill({ json: { status: 'ready' } }));
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 4, online: 3, offline: 1, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 4, devices } });
    }
    if (url.includes('/api/topology/chains')) {
      return route.fulfill({
        json: {
          chains: [
            { source_node: '192.168.1.1', target_node: '192.168.4.90', switch_port: 'ether1', source: 'lldp', confidence: 'confirmed' },
            { source_node: '192.168.4.90', target_node: '192.168.2.50', switch_port: 'Gi1/0/5', source: 'fdb', confidence: 'observed' },
          ],
        },
      });
    }
    if (url.includes('/api/topology')) {
      return route.fulfill({ json: { total: 0, observed_at: '2026-12-21T08:00:00Z', nodes: [], links: [] } });
    }
    if (url.includes('/api/integration-sdk/l2/latest')) {
      return route.fulfill({
        json: {
          available: true,
          snapshot: {
            source_host: '192.168.4.90',
            access_port_bindings: [{ switch_host: '192.168.4.90', port: 'Gi1/0/8', vlan_id: 10, ip_address: '192.168.10.22' }],
          },
        },
      });
    }
    if (url.includes('/api/integration-sdk/mikrotik/latest')) {
      return route.fulfill({ json: { available: false, snapshot: null } });
    }
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { auth_enabled: false, setup_required: false, authenticated: true } });
    }
    return route.fulfill({ json: { services: [], incidents: [], scans: [], checks: [] } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  await expect(page.getByRole('heading', { name: 'Network Canvas' })).toBeVisible();
  const mapSvg = page.getByRole('img', { name: 'Device connection map' });
  await expect(mapSvg).toBeVisible();
  await expect(mapSvg.getByText('[1] Core-CCR2004')).toBeVisible();
  await expect(mapSvg.getByText('[2] ORIGO-SW-1')).toBeVisible();
  await expect(mapSvg.getByText('[3] AP-101')).toBeVisible();
  await expect(mapSvg.getByText('ether1', { exact: true })).toBeVisible();

  await page.getByLabel('Filter map subnet').selectOption('192.168.4.0/24');
  await expect(mapSvg.getByText('[2] ORIGO-SW-1')).toBeVisible();
  await page.getByLabel('Filter map subnet').selectOption('all');

  await mapSvg.getByRole('button', { name: /AP-101/ }).click();
  await expect(page.getByRole('region', { name: 'Device details' })).toBeVisible();

  await page.getByRole('button', { name: 'Topology', exact: true }).click();
  await page.getByRole('button', { name: 'Connection Map (Mesh View)' }).click();
  await expect(page.getByRole('img', { name: 'Device connection map' })).toBeVisible();
});
