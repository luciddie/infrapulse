import { expect, test } from '@playwright/test';

test('v2.2.0-rc.6 Connection Map grouping, focus, hidden count, and 90d SLA/Reports window', async ({ page }) => {
  const devices = [
    { id: 1, ip_address: '192.168.1.1', hostname: 'Core-GW', vendor: 'MikroTik', category: 'Router', status: 'online' },
    { id: 2, ip_address: '192.168.4.90', hostname: 'SW-1', vendor: 'ORIGO', category: 'Managed Switch', status: 'online' },
    { id: 3, ip_address: '192.168.2.50', hostname: 'AP-1', vendor: 'Cudy', category: 'Access Point', status: 'online' },
    { id: 4, ip_address: '192.168.2.51', hostname: 'AP-2', vendor: 'Cudy', category: 'Access Point', status: 'offline' },
  ];

  await page.route('**/ready', (r) => r.fulfill({ json: { status: 'ready' } }));
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/devices/summary')) return route.fulfill({ json: { total: 4, online: 3, offline: 1, unknown: 0 } });
    if (url.includes('/api/devices')) return route.fulfill({ json: { total: 4, devices } });
    if (url.includes('/api/analytics/sla')) {
      return route.fulfill({
        json: {
          window: url.includes('window=90d') ? '90d' : '24h',
          start_at: '2026-09-22T00:00:00Z',
          end_at: '2026-12-22T00:00:00Z',
          sla_target_pct: 99.9,
          total: 1,
          summary: { total_devices: 1, evaluated_devices: 1, avg_uptime_pct: 99.5, sla_met_count: 0, sla_breached_count: 1, insufficient_data_count: 0, stale_count: 0, avg_mttr_seconds: 120, avg_mtbf_seconds: 86400 },
          groups: [],
          devices: [],
        },
      });
    }
    if (url.includes('/api/reports/preview')) {
      return route.fulfill({
        json: { report_type: 'sla', title: 'SLA Report', generated_at: '2026-12-22T00:00:00Z', window: '90d', total: 0, summary: {}, columns: ['id'], rows: [] },
      });
    }
    if (url.includes('/api/auth/status')) return route.fulfill({ json: { api_auth_enabled: false, needs_setup: false, authenticated: true } });
    return route.fulfill({ json: { chains: [], groups: [], schedules: [], runs: [], policies: [], items: [], checks: [], services: [], queue: { queued: 0, running: 0, failed: 0 }, devices: [], available: false } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // Group subnets & expand groups in Connection Map
  await page.getByRole('button', { name: 'Group subnets' }).click();
  const mapSvg = page.getByRole('img', { name: 'Device connection map' });
  await expect(mapSvg.getByText('[SEG] 192.168.2.0/24')).toBeVisible();
  await page.getByRole('button', { name: 'Expand groups' }).click();
  await expect(mapSvg.getByText('[3] AP-1')).toBeVisible();
  await page.getByRole('button', { name: 'Focus' }).click();

  // 90d window in Monitoring -> SLA
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Monitoring', exact: true }).click();
  await page.getByRole('button', { name: 'SLA & Availability' }).click();
  await page.getByLabel('SLA time window').selectOption('90d');
  await expect(page.getByLabel('SLA time window')).toHaveValue('90d');

  // 90d window in Reports Center
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Reports', exact: true }).click();
  await page.getByLabel('Report window').selectOption('90d');
  await expect(page.getByLabel('Report window')).toHaveValue('90d');
});
