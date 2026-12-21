import { expect, test } from '@playwright/test';

test('v2.1.0 universal UI groups navigation cleanly and avoids hardcoded site branding', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 10, online: 8, offline: 1, unknown: 1 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 0, devices: [] } });
    }
    if (url.includes('/api/services') || url.includes('/api/cudy/status')) {
      return route.fulfill({ json: { services: [], groups: [], aps: [], ssids: [] } });
    }
    if (url.includes('/api/notifications/channels') || url.includes('/api/notifications/history')) {
      return route.fulfill({ json: { channels: [], history: [] } });
    }
    if (url.includes('/api/reports/hotel-summary')) {
      return route.fulfill({
        json: {
          site_name: 'Lab Cluster',
          deployment_profile: 'generic',
          total_devices: 10,
          total_rooms: 0,
        },
      });
    }
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { auth_enabled: false, setup_required: false, authenticated: true } });
    }
    if (url.includes('/api/monitoring/config')) {
      return route.fulfill({
        json: {
          enabled: false,
          interval_seconds: 60,
          workers: 4,
          device_failure_threshold: 3,
          service_failure_threshold: 3,
          scheduler_running: false,
          configuration_source: 'environment',
          network_policy_enabled: true,
          telegram_enabled: false,
        },
      });
    }
    return route.fulfill({ json: { connections: [], agents: [], chains: [], findings: [], available: false } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(nav.getByText('Core', { exact: true })).toBeVisible();
  await expect(nav.getByText('Discovery & Agents', { exact: true })).toBeVisible();
  await expect(nav.getByText('Monitoring & Health', { exact: true })).toBeVisible();
  await expect(nav.getByText('Network & Config', { exact: true })).toBeVisible();
  await expect(nav.getByText('Fleet & Site', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Reports' }).click();
  await expect(page.getByRole('heading', { name: 'Reports Center', exact: true })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Infrastructure summary' })).toBeVisible();
  await expect(page.getByText('Lab Cluster', { exact: true })).toBeVisible();
  await expect(page.getByText('Total Devices')).toBeVisible();
  await expect(page.getByText('COSMOS STAY')).toHaveCount(0);

  await page.getByRole('button', { name: 'Integrations' }).click();
  await expect(page.getByText('INFRASTRUCTURE / INTEGRATIONS & NOTIFICATIONS')).toBeVisible();
  await expect(page.getByText('COSMOS STAY')).toHaveCount(0);
});
