import { expect, test } from '@playwright/test';

const VIEWPORTS = [
  { name: '1920x1080', width: 1920, height: 1080 },
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1280x800', width: 1280, height: 800 },
  { name: '1024x768', width: 1024, height: 768 },
  { name: '768x1024', width: 768, height: 1024 },
  { name: '390x844', width: 390, height: 844 },
];

test('v2.3.0 Phase 4B visual audit across 6 viewports and 80%-200% zoom', async ({ page }) => {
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
    if (url.includes('/api/sites')) {
      return route.fulfill({ json: { total: 1, sites: [{ id: 1, code: 'default', name: 'Default Site', is_default: true }] } });
    }
    if (url.includes('/api/rca/analysis')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-22T13:00:00Z',
          site_id: 1,
          window_hours: 24,
          summary: { total_open_incidents: 0, rca_groups: 0, confirmed_root_causes: 0, unconfirmed_hypotheses: 0, total_blast_radius_devices: 0 },
          groups: [],
          limitations: [],
        },
      });
    }
    if (url.includes('/api/topology/layers')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-22T13:00:00Z',
          layer: 'physical',
          group_by: 'subnet',
          site_id: 1,
          total_devices: 0,
          visible_nodes: 0,
          hidden_nodes: 0,
          visible_edges: 0,
          hidden_edges: 0,
          nodes: [],
          edges: [],
          groups: [],
          active_chain_node_ids: [],
          active_chain_edge_ids: [],
          limitations: [],
        },
      });
    }
    if (url.includes('/api/config-v2/snapshots')) return route.fulfill({ json: { total: 0, limit: 50, offset: 0, snapshots: [] } });
    if (url.includes('/api/devices/summary')) return route.fulfill({ json: { total: 0, online: 0, offline: 0, unknown: 0 } });
    if (url.includes('/api/devices')) return route.fulfill({ json: { total: 0, devices: [] } });
    return route.fulfill({ json: {} });
  });

  for (const vp of VIEWPORTS) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.goto('/');
    await expect(page.locator('h1').first()).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `Overflow at ${vp.name}`).toBeLessThanOrEqual(2);
  }

  // Simulate browser zoom 80% to 200% (1440x900 / zoomFactor) so CSS media queries respond accurately
  for (const zoomPct of [0.8, 1.0, 1.25, 1.5, 2.0]) {
    await page.setViewportSize({
      width: Math.round(1440 / zoomPct),
      height: Math.round(900 / zoomPct),
    });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `Overflow at zoom ${Math.round(zoomPct * 100)}%`).toBeLessThanOrEqual(4);
  }
});
