import { expect, test } from '@playwright/test';

test('v2.2.0 Network Diagnostics renders topology correlations, dependencies, and event timeline', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { api_auth_enabled: false, authenticated: false, needs_setup: false, setup_requires_token: false } });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({ json: { version: '2.2.0', build_sha: 'test', deployment_profile: 'generic', site_name: 'Lab' } });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 2, online: 0, offline: 2, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 2, devices: [] } });
    }
    if (url.includes('/api/diagnostics/topology-analysis')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-21T12:00:00Z',
          window_hours: 24,
          dependencies_count: 1,
          dependencies: [
            {
              upstream_ip: '192.0.2.90',
              upstream_hostname: 'core-sw',
              upstream_status: 'offline',
              downstream_ip: '192.0.2.91',
              downstream_hostname: 'ap-floor1',
              downstream_status: 'offline',
              port: 'Gi1/0/1',
              protocol: 'lldp',
              confirmed: true,
              last_seen: '2026-12-21T11:55:00Z',
            },
          ],
          correlations: [
            {
              incident_id: 2,
              device_id: 2,
              ip_address: '192.0.2.91',
              hostname: 'ap-floor1',
              severity: 'warning',
              hypothesis: 'Likely downstream impact of upstream outage (core-sw)',
              confidence: 'high',
              evidence: ['Confirmed upstream dependency offline/in-incident: core-sw'],
              limitations: [],
            },
          ],
          timeline: [
            {
              timestamp: '2026-12-21T11:50:00Z',
              kind: 'event',
              title: 'DEVICE OFFLINE',
              device: 'core-sw',
              source: 'monitor',
              details: {},
            },
          ],
          limitations: [],
        },
      });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Diagnostics' }).click();
  await expect(page.getByRole('heading', { name: 'Network Topology Diagnostics & Event Timeline' })).toBeVisible();
  await expect(page.getByText('Likely downstream impact of upstream outage (core-sw)')).toBeVisible();
  await expect(page.getByText('Confidence: high')).toBeVisible();
  await expect(page.getByText('DEVICE OFFLINE')).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(async () => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);
});
