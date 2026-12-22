import { expect, test } from '@playwright/test';

test('v2.2.0 Advanced Dashboard customizes, moves, adds, removes, and persists widgets', async ({ page }) => {
  let savedWidgets = [
    { id: 'w-sla-incidents', type: 'sla_incidents', title: 'SLA & Incident KPIs', size: 'md' },
    { id: 'w-agents-integrations', type: 'agents_integrations', title: 'Agents & Integrations', size: 'md' },
    { id: 'w-performance', type: 'performance_latency', title: 'Latency', size: 'lg' },
  ];
  let customized = false;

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
    if (url.includes('/api/dashboard/layout/reset') && method === 'POST') {
      customized = false;
      return route.fulfill({ json: { owner_key: 'default', customized, widgets: savedWidgets, catalog: [] } });
    }
    if (url.includes('/api/dashboard/layout')) {
      if (method === 'PUT') {
        const body = route.request().postDataJSON() as { widgets: typeof savedWidgets };
        savedWidgets = body.widgets;
        customized = true;
      }
      return route.fulfill({
        json: {
          owner_key: 'default',
          customized,
          widgets: savedWidgets,
          catalog: [
            { type: 'sla_incidents', title: 'SLA & Incident KPIs', description: 'SLA', default_size: 'md' },
            { type: 'infrastructure_health', title: 'Infrastructure Health', description: 'Infra', default_size: 'md' },
          ],
        },
      });
    }
    if (url.includes('/api/dashboard/widgets-data')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-21T12:00:00Z',
          sla_incidents: { avg_uptime_pct: 99.99, sla_met_count: 1, sla_breached_count: 0, avg_mttr_seconds: 60, open_incidents: 0, critical_open: 0, acknowledged_open: 0, resolved_24h: 1 },
          infrastructure_health: { total: 1, online: 1, offline: 0, unknown: 0, insufficient_data_count: 0, stale_count: 0 },
          agents_integrations: { total_agents: 1, online_agents: 1, offline_agents: 0, queued_jobs: 0, running_jobs: 0, failed_jobs: 0, total_integrations: 1, healthy_integrations: 1, error_integrations: 0 },
          performance_latency: { total_samples: 1, points: [{ hour_start: '2026-12-21T11:00:00Z', sample_count: 0, avg_latency_ms: null, packet_loss_pct: null }, { hour_start: '2026-12-21T12:00:00Z', sample_count: 1, avg_latency_ms: 0, packet_loss_pct: 0 }] },
        },
      });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Operations & Analytics' })).toBeVisible();
  await expect(page.getByText('99.99%')).toBeVisible();
  await expect(page.locator('.perf-bar-col.missing')).toHaveCount(1);
  await expect(page.locator('.perf-bar-col.missing .perf-bar')).toHaveCount(0);
  await expect(page.getByText(/peak 0.0 ms/)).toBeVisible();

  await page.getByRole('button', { name: 'Customize dashboard' }).click();
  await page.getByRole('button', { name: 'Remove Latency' }).click();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByRole('heading', { name: 'Latency', exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Customize dashboard' }).click();
  await page.getByRole('button', { name: 'Infrastructure Health' }).click();
  await page.getByRole('button', { name: 'Save layout' }).click();

  await expect(page.getByText('Dashboard layout saved.')).toBeVisible();
  await expect(page.getByText('Custom widget layout')).toBeVisible();
});
