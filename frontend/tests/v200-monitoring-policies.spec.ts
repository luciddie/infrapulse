import { expect, test } from '@playwright/test';

test('v2.0.0 monitoring policies, data freshness, and agent job lifecycle columns', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const url = req.url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 2, online: 1, offline: 0, unknown: 1 } });
    }
    if (url.includes('/api/devices/1/health')) {
      return route.fulfill({ json: { checks: [{ id: 1, status: 'no_response', latency_ms: null, checked_at: '2026-12-09T12:00:00Z' }, { id: 2, status: 'online', latency_ms: 0, checked_at: '2026-12-09T12:01:00Z' }] } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 2, devices: [] } });
    }
    if (url.includes('/api/services')) {
      return route.fulfill({ json: { services: [] } });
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
    if (url.includes('/api/monitoring-policies/freshness')) {
      return route.fulfill({
        json: {
          queue: { queued: 1, running: 1, failed: 1 },
          devices: [
            {
              device_id: 1,
              ip_address: '192.0.2.10',
              hostname: 'pilot-1',
              state: 'online',
              last_checked_at: '2026-12-09T12:00:00Z',
              age_seconds: 12,
              policy_name: 'Core 60s',
              agent_name: 'v200-agent',
            },
          ],
        },
      });
    }
    if (url.includes('/api/monitoring-policies') && req.method() === 'GET') {
      return route.fulfill({
        json: {
          policies: [
            {
              id: 1,
              name: 'Core 60s',
              enabled: true,
              paused: false,
              interval_seconds: 60,
              priority: 10,
              agent_id: 1,
              device_group_id: null,
              device_ids: [1],
              max_concurrent_jobs: 4,
              timeout_seconds: 45,
              last_run_at: '2026-12-09T12:00:00Z',
              next_run_at: '2026-12-09T12:01:00Z',
              last_success_at: '2026-12-09T12:00:05Z',
              last_error: null,
            },
          ],
        },
      });
    }
    if (url.includes('/api/agents/jobs')) {
      return route.fulfill({
        json: {
          jobs: [
            {
              id: 47,
              job_uid: '00000000-0000-0000-0000-000000000047',
              agent_id: 1,
              job_type: 'ping_batch',
              target_cidr: '192.0.2.47/32',
              interface_ip: null,
              workers: 1,
              resolve_dns: false,
              segment_prefix: 32,
              status: 'failed',
              attempt_count: 3,
              max_attempts: 3,
              execution_timeout: 45,
              failure_reason: 'max_attempts_exceeded',
              cancel_requested: false,
              progress_done: 0,
              progress_total: 1,
              progress_percent: 0,
              current_segment: null,
              completed_segments: [],
              result_summary: null,
              error_message: 'Job failed after 3/3 attempts',
              created_at: '2026-12-09T12:00:00Z',
              started_at: '2026-12-09T12:00:05Z',
              completed_at: '2026-12-09T12:03:00Z',
            },
          ],
        },
      });
    }
    if (url.includes('/api/agents')) {
      return route.fulfill({
        json: {
          agents: [
            {
              id: 1,
              agent_uid: '00000000-0000-0000-0000-000000000001',
              name: 'v200-agent',
              hostname: 'WIN-NOC',
              platform: 'windows',
              agent_version: '2.0.0-dev',
              status: 'online',
              allowed_cidrs: '192.0.2.0/24',
              interfaces: [],
              active_interface: null,
              capabilities: {},
              last_heartbeat_at: '2026-12-09T12:00:00Z',
            },
          ],
        },
      });
    }
    return route.fulfill({ json: {} });
  });

  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready', database: 'connected' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Monitoring', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Monitoring Policies & Queue Status' })).toBeVisible();
  await expect(page.getByText('Core 60s').first()).toBeVisible();
  await expect(page.getByText('Queued: 1 · Running: 1 · Failed: 1')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Data Freshness (1)' })).toBeVisible();
  await expect(page.getByText('pilot-1 (192.0.2.10)')).toBeVisible();
  await page.getByRole('button', { name: 'Chart', exact: true }).click();
  await expect(page.locator('.monitoring-latency-sample.missing')).toHaveCount(1);
  await expect(page.locator('.monitoring-latency-sample.missing span')).toHaveCount(0);
  await expect(page.locator('.monitoring-latency-sample.zero')).toHaveCount(1);
  await page.getByLabel('Filter monitoring jobs').selectOption('running');
  await expect(page.getByText('No matching monitoring jobs recorded.')).toBeVisible();
  await page.getByLabel('Filter monitoring jobs').selectOption('failed');
  await expect(page.getByText('max_attempts_exceeded')).toBeVisible();
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Network Agents' }).click();
  await expect(page.getByText('3/3')).toBeVisible();
  await expect(page.getByText('45s')).toBeVisible();
  await expect(page.getByText('max_attempts_exceeded')).toBeVisible();
  await page.getByLabel('Filter agent jobs').selectOption('running');
  await expect(page.getByText('No matching jobs.')).toBeVisible();
  await page.getByLabel('Filter agent jobs').selectOption('failed');
  await expect(page.getByText('max_attempts_exceeded')).toBeVisible();
  await page.getByLabel('Target IPv4 CIDR').fill('192.0.2.0/24');
  await page.getByRole('checkbox', {name:'I am authorized to scan this configured network segment.'}).check();
  await expect(page.getByRole('button',{name:'Start Agent Scan'})).toBeEnabled();
  await page.getByLabel('Target IPv4 CIDR').fill('198.51.100.0/24');
  await expect(page.getByRole('button',{name:'Start Agent Scan'})).toBeDisabled();

});
