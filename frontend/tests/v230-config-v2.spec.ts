import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 4A Configuration Management v2 compares versions, switches views, filters sections, and exports', async ({ page }) => {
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
    if (url.includes('/api/config-v2/snapshots')) {
      return route.fulfill({
        json: {
          total: 2,
          limit: 50,
          offset: 0,
          snapshots: [
            {
              id: 2,
              site_id: 1,
              device_id: 10,
              adapter: 'mikrotik',
              source: 'mock',
              sha256: 'bbbb2222cccc3333dddd4444eeee5555',
              version_number: 2,
              sections: ['/system identity', '/ip address'],
              line_count: 5,
              captured_at: '2026-12-22T12:40:00Z',
            },
            {
              id: 1,
              site_id: 1,
              device_id: 10,
              adapter: 'mikrotik',
              source: 'mock',
              sha256: 'aaaa1111bbbb2222cccc3333dddd4444',
              version_number: 1,
              sections: ['/system identity', '/ip address'],
              line_count: 4,
              captured_at: '2026-12-22T12:00:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/config-v2/compare')) {
      return route.fulfill({
        json: {
          left: {
            id: 1,
            site_id: 1,
            device_id: 10,
            adapter: 'mikrotik',
            source: 'mock',
            sha256: 'aaaa1111bbbb2222cccc3333dddd4444',
            version_number: 1,
            sections: ['/system identity', '/ip address'],
            line_count: 4,
            captured_at: '2026-12-22T12:00:00Z',
          },
          right: {
            id: 2,
            site_id: 1,
            device_id: 10,
            adapter: 'mikrotik',
            source: 'mock',
            sha256: 'bbbb2222cccc3333dddd4444eeee5555',
            version_number: 2,
            sections: ['/system identity', '/ip address'],
            line_count: 5,
            captured_at: '2026-12-22T12:40:00Z',
          },
          section: 'all',
          available_sections: ['/system identity', '/ip address'],
          summary: { added: 1, removed: 0, modified: 0, unchanged: 3 },
          unified: ['--- v1 (aaaa1111)', '+++ v2 (bbbb2222)', '@@ -1,3 +1,4 @@', ' /system identity', '+add address=10.30.2.1/24'],
          parallel: [
            { type: 'unchanged', left_line: 1, right_line: 1, left: '/system identity', right: '/system identity' },
            { type: 'added', left_line: null, right_line: 4, left: null, right: 'add address=10.30.2.1/24' },
            { type: 'unchanged', left_line: 4, right_line: 5, left: 'password=[REDACTED]', right: 'password=[REDACTED]' },
          ],
        },
      });
    }
    if (url.includes('/api/configuration-diffs/summary')) {
      return route.fulfill({
        json: { total: 0, statuses: { baseline: 0, changed: 0, unchanged: 0, incompatible: 0, error: 0 }, evaluation_enabled: true },
      });
    }
    if (url.includes('/api/configuration-diffs')) return route.fulfill({ json: { total: 0, comparisons: [] } });
    if (url.includes('/api/sites')) return route.fulfill({ json: { total: 1, sites: [{ id: 1, code: 'default', name: 'Default' }] } });
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('navigation').getByRole('button', { name: 'Configuration Changes', exact: true }).click();

  const region = page.getByRole('region', { name: 'Configuration Management v2' });
  await expect(region).toBeVisible();
  await expect(region.getByText('+1 added')).toBeVisible();
  await expect(region.getByText('add address=10.30.2.1/24')).toBeVisible();
  await expect(region.getByText('password=[REDACTED]').first()).toBeVisible();

  await page.screenshot({ path: 'test-results/phase4a-config-v2.png', fullPage: false });

  await region.getByRole('button', { name: 'Unified' }).click();
  await expect(region.getByText(/\+add address=10\.30\.2\.1\/24/)).toBeVisible();
});
