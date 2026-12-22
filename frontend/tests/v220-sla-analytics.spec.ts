import { expect, test } from '@playwright/test';

test('v2.2.0 SLA & Availability Analytics renders KPIs, groups, data quality, and latency history', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { api_auth_enabled: false, authenticated: false, needs_setup: false, setup_requires_token: false } });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({ json: { version: '2.2.0', build_sha: 'test', deployment_profile: 'generic', site_name: 'Lab' } });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 2, online: 1, offline: 0, unknown: 1 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 2, devices: [] } });
    }
    if (url.includes('/api/services')) {
      return route.fulfill({ json: { services: [] } });
    }
    if (url.includes('/api/asset-groups')) {
      return route.fulfill({ json: [{ id: 1, name: 'Core Switches' }] });
    }
    if (url.includes('/api/analytics/sla/devices/10/timeseries')) {
      return route.fulfill({
        json: {
          device_id: 10,
          ip_address: '192.0.2.10',
          hostname: 'core-sw-1',
          bucket_minutes: 60,
          total_samples: 36,
          points: [
            {
              bucket_start: '2026-12-21T10:00:00Z',
              sample_count: 12,
              online_count: 12,
              packet_loss_pct: 0,
              avg_latency_ms: 4.2,
              min_latency_ms: 2.1,
              max_latency_ms: 8.5,
            },
            { bucket_start: '2026-12-21T11:00:00Z', sample_count: 12, online_count: 9, packet_loss_pct: 25, avg_latency_ms: 8.1, min_latency_ms: 4, max_latency_ms: 12 },
            { bucket_start: '2026-12-21T12:00:00Z', sample_count: 0, online_count: 0, packet_loss_pct: null, avg_latency_ms: null, min_latency_ms: null, max_latency_ms: null },
            { bucket_start: '2026-12-21T13:00:00Z', sample_count: 12, online_count: 12, packet_loss_pct: 0, avg_latency_ms: 2.4, min_latency_ms: 1, max_latency_ms: 4.2 },
          ],
        },
      });
    }
    if (url.includes('/api/analytics/sla')) {
      return route.fulfill({
        json: {
          window: '24h',
          start_at: '2026-12-20T12:00:00Z',
          end_at: '2026-12-21T12:00:00Z',
          sla_target_pct: 99.9,
          total: 2,
          summary: {
            total_devices: 2,
            evaluated_devices: 2,
            avg_uptime_pct: 99.95,
            sla_met_count: 1,
            sla_breached_count: 0,
            insufficient_data_count: 1,
            stale_count: 0,
            avg_mttr_seconds: 180,
            avg_mtbf_seconds: 43200,
          },
          groups: [
            {
              group_id: 1,
              group_name: 'Core Switches',
              device_count: 1,
              avg_uptime_pct: 99.95,
              effective_downtime_seconds: 0,
              sla_breached_count: 0,
              insufficient_data_count: 0,
            },
          ],
          devices: [
            {
              device_id: 10,
              ip_address: '192.0.2.10',
              hostname: 'core-sw-1',
              display_name: null,
              category: 'Managed Switch',
              status: 'online',
              groups: [{ id: 1, name: 'Core Switches' }],
              uptime_pct: 99.95,
              sla_met: true,
              raw_downtime_seconds: 300,
              maintenance_excluded_seconds: 300,
              effective_downtime_seconds: 0,
              incident_count: 1,
              mttr_seconds: 180,
              mtbf_seconds: 43200,
              total_checks: 12,
              online_checks: 12,
              packet_loss_pct: 0,
              avg_latency_ms: 4.2,
              min_latency_ms: 2.1,
              max_latency_ms: 8.5,
              latest_checked_at: '2026-12-21T12:00:00Z',
              data_quality: 'ok',
            },
            {
              device_id: 11,
              ip_address: '192.0.2.11',
              hostname: 'ap-empty',
              display_name: null,
              category: 'Access Point',
              status: 'unknown',
              groups: [],
              uptime_pct: null,
              sla_met: null,
              raw_downtime_seconds: 0,
              maintenance_excluded_seconds: 0,
              effective_downtime_seconds: 0,
              incident_count: 0,
              mttr_seconds: null,
              mtbf_seconds: null,
              total_checks: 0,
              online_checks: 0,
              packet_loss_pct: null,
              avg_latency_ms: null,
              min_latency_ms: null,
              max_latency_ms: null,
              latest_checked_at: null,
              data_quality: 'insufficient_data',
            },
          ],
        },
      });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Monitoring', exact: true }).click();
  await page.getByRole('button', { name: 'SLA & Availability' }).click();
  await expect(page.getByRole('heading', { name: 'Availability & SLA Analytics' })).toBeVisible();
  await expect(page.getByText('99.95%').first()).toBeVisible();
  await expect(page.getByText('insufficient data').first()).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Core Switches' })).toBeVisible();

  await page.getByRole('button', { name: 'Latency' }).first().click();
  await expect(page.getByText('36 samples, 60m buckets')).toBeVisible();
  await expect(page.locator('.analytics-chart')).toHaveCount(2);
  await expect(page.locator('.analytics-chart').first().getByText('Average latency')).toBeVisible();
  await expect(page.locator('.analytics-bar.missing')).toHaveCount(2);
  await expect(page.locator('.analytics-bar.missing span')).toHaveCount(0);
});
