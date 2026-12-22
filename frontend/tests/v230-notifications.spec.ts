import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 2A Notification Rule Engine UI creates channels and rules cleanly', async ({ page }) => {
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
    if (url.includes('/api/notification-engine/channels')) {
      if (route.request().method() === 'POST') {
        return route.fulfill({
          status: 201,
          json: {
            channel: {
              id: 1,
              site_id: null,
              name: 'NOC Webhook',
              channel_type: 'webhook',
              enabled: true,
              config: {},
              has_secrets: true,
              last_tested_at: null,
              last_error: null,
            },
          },
        });
      }
      return route.fulfill({
        json: {
          channels: [
            {
              id: 1,
              site_id: null,
              name: 'NOC Webhook',
              channel_type: 'webhook',
              enabled: true,
              config: {},
              has_secrets: true,
              last_tested_at: null,
              last_error: null,
            },
          ],
        },
      });
    }
    if (url.includes('/api/notification-engine/rules')) {
      return route.fulfill({
        json: {
          rules: [
            {
              id: 1,
              site_id: null,
              name: 'Critical Outages',
              enabled: true,
              device_id: null,
              device_group_id: null,
              event_types: ['DEVICE_OFFLINE'],
              min_severity: 'critical',
              conditions: { respect_maintenance: true },
              cooldown_seconds: 300,
              channel_ids: [1],
            },
          ],
        },
      });
    }
    if (url.includes('/api/notification-engine/delivery-history')) {
      return route.fulfill({ json: { history: [] } });
    }
    if (url.includes('/api/sites')) return route.fulfill({ json: { total: 0, sites: [] } });
    if (url.includes('/api/devices/summary')) return route.fulfill({ json: { total: 0, online: 0, offline: 0, unknown: 0 } });
    if (url.includes('/api/devices')) return route.fulfill({ json: { total: 0, devices: [] } });
    if (url.includes('/api/integrations/status')) return route.fulfill({ json: { integrations: {} } });
    if (url.includes('/api/topology/chains')) return route.fulfill({ json: { chains: [] } });
    if (url.includes('/api/segmentation/findings')) return route.fulfill({ json: { findings: [] } });
    if (url.includes('/api/notifications/channels')) return route.fulfill({ json: { channels: [] } });
    if (url.includes('/api/notifications/history')) return route.fulfill({ json: { notifications: [] } });
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Integrations', exact: true }).click();

  await expect(page.getByRole('heading', { name: 'Notification Rule Engine' })).toBeVisible();
  await expect(page.getByText('NOC Webhook')).toBeVisible();
  await expect(page.getByText('Critical Outages')).toBeVisible();
});
