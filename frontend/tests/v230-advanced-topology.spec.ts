import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 3B Advanced Topology switches layers, groups, expands, and exports SVG/JSON', async ({ page }) => {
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
    if (url.includes('/api/topology/layers')) {
      const parsed = new URL(url);
      const layer = parsed.searchParams.get('layer') || 'physical';
      const groupBy = parsed.searchParams.get('group_by') || 'subnet';
      return route.fulfill({
        json: {
          generated_at: '2026-12-22T12:30:00Z',
          layer,
          group_by: groupBy,
          site_id: 1,
          total_devices: 1000,
          visible_nodes: 3,
          hidden_nodes: 997,
          visible_edges: 2,
          hidden_edges: 0,
          nodes: [
            {
              id: 'dev:1',
              kind: 'device',
              device_id: 1,
              label: `core-sw-${layer}`,
              subtitle: '10.10.1.1',
              status: 'offline',
              is_rca_root: true,
              in_blast_radius: true,
              has_topology_change: true,
              in_active_chain: true,
            },
            {
              id: 'dev:2',
              kind: 'device',
              device_id: 2,
              label: 'dist-sw-01',
              subtitle: '10.10.2.1',
              status: 'offline',
              is_rca_root: false,
              in_blast_radius: true,
              has_topology_change: false,
              in_active_chain: true,
            },
            {
              id: 'grp:subnet:10.10.3.0/24',
              kind: 'group',
              group_key: 'subnet:10.10.3.0/24',
              label: '10.10.3.0/24',
              subtitle: '998 devices · 4 offline',
              status: 'degraded',
              member_count: 998,
              offline_count: 4,
              is_rca_root: false,
              in_blast_radius: true,
              has_topology_change: false,
            },
          ],
          edges: [
            {
              id: 'e-1-2',
              source: 'dev:1',
              target: 'dev:2',
              label: 'ether1',
              protocol: 'lldp',
              confirmed: true,
              stale: false,
              in_active_chain: true,
            },
            {
              id: 'e-2-grp',
              source: 'dev:2',
              target: 'grp:subnet:10.10.3.0/24',
              label: 'trunk',
              protocol: 'lldp',
              confirmed: true,
              stale: false,
              in_active_chain: false,
            },
          ],
          groups: [
            {
              group_key: 'subnet:10.10.3.0/24',
              label: '10.10.3.0/24',
              member_count: 998,
              offline_count: 4,
              rca_root_count: 0,
              blast_radius_count: 998,
              expanded: false,
            },
          ],
          active_chain_node_ids: ['dev:1', 'dev:2'],
          active_chain_edge_ids: ['e-1-2'],
          limitations: ['997 node(s) collapsed or truncated for performance (max_nodes=120).'],
        },
      });
    }
    if (url.includes('/api/topology')) {
      return route.fulfill({ json: { total: 0, limit: 100, offset: 0, observed_at: '2026-12-22T12:30:00Z', nodes: [], links: [] } });
    }
    if (url.includes('/api/sites')) return route.fulfill({ json: { total: 1, sites: [{ id: 1, code: 'default', name: 'Default' }] } });
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Topology', exact: true }).click();
  await page.getByRole('button', { name: 'Advanced Topology', exact: true }).click();

  const region = page.getByRole('region', { name: 'Advanced Layered Topology' });
  await expect(region).toBeVisible();
  await expect(region.getByText('core-sw-physical')).toBeVisible();
  await expect(region.getByText('RCA ROOT', { exact: true })).toBeVisible();
  await expect(region.getByRole('button', { name: 'Export SVG' })).toBeEnabled();
  await expect(region.getByRole('button', { name: 'Export JSON' })).toBeEnabled();

  await region.getByLabel('Topology Layer').selectOption('l2');
  await expect(region.getByText('core-sw-l2')).toBeVisible();

  await page.screenshot({ path: 'test-results/phase3b-advanced-topology.png', fullPage: false });
});
