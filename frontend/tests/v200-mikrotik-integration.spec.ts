import { expect, test } from '@playwright/test';

test('v2.0.0 MikroTik Live Integration panel supports connection creation, test, collect, and inventory tabs', async ({ page }) => {
  const connections: Array<Record<string, unknown>> = [];

  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const url = req.url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 2, online: 2, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 0, devices: [] } });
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
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { auth_enabled: false, setup_required: false, authenticated: true } });
    }
    if (url.includes('/api/integrations/status')) {
      return route.fulfill({
        json: {
          integrations: [
            { name: 'mikrotik', state: 'configured', configured: true, details: {} },
            { name: 'origo', state: 'not_configured', configured: false, details: {} },
            { name: 'cudy', state: 'import_only', configured: false, details: {} },
          ],
        },
      });
    }
    if (url.includes('/api/cudy/status') || url.includes('/api/notifications/channels') || url.includes('/api/notifications/history')) {
      return route.fulfill({ json: { items: [], channels: [], history: [], groups: [], aps: [], ssids: [] } });
    }
    if (url.includes('/api/agents')) {
      return route.fulfill({
        json: {
          agents: [{ id: 1, name: 'cosmos-windows-agent', status: 'online' }],
        },
      });
    }
    if (url.includes('/api/integration-sdk/connections') && req.method() === 'GET') {
      return route.fulfill({ json: { connections } });
    }
    if (url.includes('/api/integration-sdk/connections') && req.method() === 'POST') {
      if (url.endsWith('/validate')) {
        return route.fulfill({ json: { valid: true, error: null } });
      }
      if (url.endsWith('/collect')) {
        return route.fulfill({
          json: {
            run: { id: 101, status: 'queued', observations_count: 4 },
            job: { job_uid: 'job-1' },
          },
        });
      }
      const body = req.postDataJSON() as Record<string, unknown>;
      const created = {
        id: 7,
        name: body.name,
        vendor: 'mikrotik',
        host: body.host,
        port: body.port ?? 443,
        protocol: body.protocol ?? 'rest_api',
        enabled: true,
        has_credentials: false,
        config: body.config ?? {},
        capabilities: ['system_identity', 'dhcp_lease', 'arp_entry', 'vlan'],
        freshness: 'fresh',
        last_collected_at: '2026-12-09T12:00:00Z',
        last_error: null,
      };
      connections.push(created);
      return route.fulfill({ status: 201, json: { connection: created } });
    }
    if (url.includes('/api/integration-sdk/connections/7/runs')) {
      return route.fulfill({
        json: {
          runs: [{ id: 101, status: 'completed', observations_count: 4, structured_error: null }],
        },
      });
    }
    if (url.includes('/api/integration-sdk/mikrotik/latest')) {
      return route.fulfill({
        json: {
          available: true,
          snapshot: {
            source_host: '192.0.2.1',
            collected_at: '2026-12-09T12:00:00Z',
            counts: {
              dhcp_lease: 1,
              arp_entry: 1,
              interface: 1,
              vlan: 1,
              bridge_host: 1,
              hotspot_active: 1,
            },
            sections: {
              dhcp_lease: [{ address: '192.0.2.50', 'mac-address': '00:11:22:33:44:55', 'host-name': 'ap-101' }],
              arp_entry: [{ address: '192.0.2.50', 'mac-address': '00:11:22:33:44:55', interface: 'bridge' }],
              interface: [{ name: 'ether1', type: 'ether', 'mac-address': '00:11:22:33:44:01' }],
              vlan: [{ name: 'vlan20', 'vlan-id': '20', interface: 'ether1' }],
              bridge_host: [{ 'mac-address': '00:11:22:33:44:55', vid: '20', interface: 'ether2' }],
              hotspot_active: [{ user: 'guest-101', address: '192.0.2.99' }],
            },
            correlation: { matched_devices: 1, created_devices: 0, ip_changes: 0 },
            segmentation_findings: [
              {
                kind: 'vlan_configuration_mismatch',
                severity: 'medium',
                message: 'Observed bridge VLANs [30] not present in configured VLAN interfaces',
              },
            ],
          },
        },
      });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Integrations' }).click();

  await expect(page.getByRole('heading', { name: 'MikroTik Live Integration (Read-Only)' })).toBeVisible();
  await page.getByRole('button', { name: 'Add MikroTik connection' }).click();
  await page.getByPlaceholder('Core CCR2004').fill('Lab CCR2004');
  await page.getByLabel('Host', { exact: true }).fill('192.0.2.1');
  await page.getByLabel('Agent assignment').selectOption('1');
  await page.getByPlaceholder('mikrotik_ro').fill('mikrotik_lab');
  await page.getByPlaceholder('sha256:...').fill('SHA256:testfingerprint');
  await page.getByRole('button', { name: 'Save MikroTik connection' }).click();

  await expect(page.getByText('Lab CCR2004')).toBeVisible();
  await page.getByRole('button', { name: 'Test Connection' }).click();
  await expect(page.getByText('Connection configuration valid.')).toBeVisible();

  await page.getByRole('button', { name: 'Collect Now' }).click();
  await expect(page.getByText('Queued collector job on agent #1.')).toBeVisible();

  await expect(page.getByText('192.0.2.50')).toBeVisible();
  await page.getByRole('button', { name: /ARP \(1\)/ }).click();
  await page.getByRole('button', { name: /VLANs \(1\)/ }).click();
  await expect(page.getByText('vlan20')).toBeVisible();
  await page.getByRole('button', { name: /HotSpot \(1\)/ }).click();
  await expect(page.getByText('guest-101')).toBeVisible();
  await expect(page.getByText(/vlan_configuration_mismatch/)).toBeVisible();
});
