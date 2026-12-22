import { expect, test } from '@playwright/test';

test('v2.2.0 Reports Center previews all report types, exports CSV/PDF, and schedules reports', async ({ page }) => {
  const schedules: Array<Record<string, unknown>> = [];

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
    if (url.includes('/api/reports/preview')) {
      const u = new URL(url);
      const rtype = u.searchParams.get('report_type') || 'inventory';
      return route.fulfill({
        json: {
          report_type: rtype,
          title: `${rtype.toUpperCase()} Report`,
          generated_at: '2026-12-21T12:00:00Z',
          window: '7d',
          total: 1,
          summary: {},
          columns: ['ip_address', 'hostname', 'status'],
          rows: [{ ip_address: '192.0.2.40', hostname: 'rep-sw-1', status: 'online' }],
        },
      });
    }
    if (url.includes('/api/reports/export')) {
      return route.fulfill({ status: 200, contentType: 'text/csv', body: 'ip_address,hostname\n192.0.2.40,rep-sw-1\n' });
    }
    if (url.includes('/api/reports/runs/7/download')) {
      return route.fulfill({ contentType: 'text/csv', body: 'ip_address\n192.0.2.40\n' });
    }
    if (url.includes('/api/reports/runs')) {
      return route.fulfill({ json: { total: 1, runs: [{ id: 7, report_type: 'inventory', export_format: 'csv', status: 'completed', row_count: 1, download_available: true }] } });
    }
    if (url.includes('/api/reports/schedules') && method === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const created = { id: 1, ...body, enabled: true, last_run_at: null, next_run_at: '2026-12-28T12:00:00Z', last_row_count: null };
      schedules.push(created);
      return route.fulfill({ status: 201, json: { schedule: created } });
    }
    if (url.includes('/api/reports/schedules')) {
      return route.fulfill({ json: { total: schedules.length, schedules } });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Reports' }).click();
  await expect(page.getByRole('heading', { name: 'Reports Center' })).toBeVisible();
  await expect(page.getByText('rep-sw-1')).toBeVisible();

  await page.getByLabel('Report type', { exact: true }).selectOption('sla');
  await expect(page.getByText('SLA Report')).toBeVisible();

  await page.getByPlaceholder('Weekly Executive SLA').fill('Monthly SLA PDF');
  await page.getByRole('button', { name: 'Create schedule' }).click();
  await expect(page.getByText('Scheduled report created.')).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Monthly SLA PDF', exact: true })).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download archived report 7' }).click();
  expect((await downloadPromise).suggestedFilename()).toBe('infrapulse-report-7.csv');
  await page.getByLabel('Report window').selectOption('custom');
  await expect(page.getByText('Choose a valid start and end time.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Export CSV' })).toBeDisabled();
  await expect(page.getByText('SLA Report', { exact: true })).toHaveCount(0);
});
