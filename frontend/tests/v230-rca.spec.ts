import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 3A Root Cause Analysis Engine renders blast radius, confidence, and caveats', async ({ page }) => {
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
    if (url.includes('/api/rca/analysis')) {
      return route.fulfill({
        json: {
          generated_at: '2026-12-22T12:00:00Z',
          site_id: 1,
          window_hours: 24,
          summary: {
            total_open_incidents: 4,
            rca_groups: 2,
            confirmed_root_causes: 1,
            unconfirmed_hypotheses: 1,
            total_blast_radius_devices: 5,
          },
          limitations: ['Excluded 1 stale neighbor observation(s) (expired TTL).'],
          groups: [
            {
              group_id: 'rca-site1-dev10',
              site_id: 1,
              root_device: { device_id: 10, hostname: 'core-sw-01', ip_address: '10.10.1.1', category: 'switch', status: 'offline' },
              hypothesis: 'Probable upstream outage at core-sw-01 impacting 3 open incident(s) across 4 reachable device(s)',
              root_cause_confirmed: true,
              confidence: 'high',
              confidence_score: 88,
              incident_count: 3,
              incident_ids: [101, 102, 103],
              blast_radius: {
                total_devices: 4,
                switches: 2,
                access_points: 1,
                ip_phones: 1,
                other_devices: 0,
                services_count: 2,
                subnets: ['10.10.1.0/24', '10.10.2.0/24'],
                affected_devices: [],
                affected_services: [],
              },
              correlated_changes: [
                {
                  id: 11,
                  device_id: 10,
                  category: 'config_change',
                  event_type: 'CONFIG_DRIFT',
                  severity: 'warning',
                  summary: 'VLAN 100 trunk modified',
                  created_at: '2026-12-22T11:55:00Z',
                },
              ],
              evidence: [
                'Open critical incident #101 on core-sw-01: ICMP timeout',
                'Multi-hop topology confirms 4 downstream device(s) depend on core-sw-01',
              ],
              limitations: [],
            },
            {
              group_id: 'rca-site1-dev99',
              site_id: 1,
              root_device: { device_id: 99, hostname: 'edge-printer', ip_address: '10.10.9.99', category: 'other', status: 'offline' },
              hypothesis: 'Unconfirmed outage hypothesis for edge-printer (insufficient topology corroboration)',
              root_cause_confirmed: false,
              confidence: 'low',
              confidence_score: 35,
              incident_count: 1,
              incident_ids: [104],
              blast_radius: {
                total_devices: 1,
                switches: 0,
                access_points: 0,
                ip_phones: 0,
                other_devices: 1,
                services_count: 0,
                subnets: ['10.10.9.0/24'],
                affected_devices: [],
                affected_services: [],
              },
              correlated_changes: [],
              evidence: ['Open warning incident #104 on edge-printer: ICMP timeout'],
              limitations: ['No fresh LLDP/FDB/assignment links connect this device to a verified topology tree'],
            },
          ],
        },
      });
    }
    if (url.includes('/api/incidents/summary')) {
      return route.fulfill({ json: { total_incidents: 4, open_incidents: 4, resolved_incidents: 0, critical_open: 3 } });
    }
    if (url.includes('/api/incidents')) return route.fulfill({ json: { total: 0, incidents: [] } });
    if (url.includes('/api/service-incidents')) return route.fulfill({ json: { total: 0, incidents: [] } });
    if (url.includes('/api/notifications/channels')) return route.fulfill({ json: { channels: [] } });
    if (url.includes('/api/notifications/history')) return route.fulfill({ json: { notifications: [] } });
    if (url.includes('/api/sites')) return route.fulfill({ json: { total: 1, sites: [{ id: 1, code: 'default', name: 'Default' }] } });
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Incidents', exact: true }).click();

  const region = page.getByRole('region', { name: 'Root Cause Analysis Engine' });
  await expect(region).toBeVisible();
  await expect(region.getByText('core-sw-01', { exact: true })).toBeVisible();
  await expect(region.getByText('Confirmed Root Cause')).toBeVisible();
  await expect(region.getByText('Unconfirmed Hypothesis')).toBeVisible();
  await expect(region.getByText(/Confidence: high \(88%\)/)).toBeVisible();
  await expect(region.getByText(/CONFIG_DRIFT/)).toBeVisible();

  await page.screenshot({ path: 'test-results/phase3a-rca-panel.png', fullPage: false });
});
