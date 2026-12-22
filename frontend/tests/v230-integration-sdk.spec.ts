import { expect, test } from '@playwright/test';

test('v2.3.0 Phase 2B Integration SDK v2 renders dynamic JSON Schema fields', async ({ page }) => {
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
    if (url.includes('/api/integration-sdk/connectors')) {
      return route.fulfill({
        json: {
          connectors: [
            {
              vendor: 'mikrotik',
              display_name: 'MikroTik RouterOS',
              contract_version: '2.0.0',
              min_agent_version: '2.0.0',
              capabilities: ['system_info', 'arp', 'dhcp_leases'],
              supported_transports: ['rest_api', 'ssh'],
              config_schema: {
                type: 'object',
                properties: {
                  transport: { type: 'string', enum: ['rest_api', 'ssh'], default: 'rest_api', title: 'Transport' },
                  verify_tls: { type: 'boolean', default: true, title: 'Verify TLS' },
                },
              },
              credential_schema: { type: 'object', properties: {} },
              deprecated: false,
            },
            {
              vendor: 'snmp',
              display_name: 'SNMP Read-Only',
              contract_version: '2.0.0',
              min_agent_version: '2.0.0',
              capabilities: ['sys_info', 'if_mib'],
              supported_transports: ['snmpv2c', 'snmpv3'],
              config_schema: {
                type: 'object',
                properties: {
                  snmp_version: { type: 'string', enum: ['v2c', 'v3'], default: 'v2c', title: 'SNMP Version' },
                  snmp_port: { type: 'integer', default: 161, minimum: 1, maximum: 65535, title: 'SNMP Port' },
                },
              },
              credential_schema: { type: 'object', properties: {} },
              deprecated: false,
            },
          ],
        },
      });
    }
    if (url.includes('/api/integration-sdk/connections')) {
      return route.fulfill({
        json: {
          connections: [
            {
              id: 10,
              name: 'Lab MikroTik SDKv2',
              vendor: 'mikrotik',
              host: '192.0.2.10',
              port: null,
              protocol: 'rest_api',
              enabled: true,
              has_credentials: true,
              capabilities: ['system_info', 'arp'],
              contract_version: '2.0.0',
              circuit_breaker: { state: 'closed', failures: 0, open_until: null },
              freshness_ttl_seconds: 300,
              freshness: 'fresh',
              schedule_interval_seconds: 300,
              next_run_at: null,
              mock_mode: true,
              last_validated_at: null,
              last_collected_at: null,
              last_error: null,
            },
          ],
        },
      });
    }
    if (url.includes('/api/sites')) {
      return route.fulfill({ json: { total: 1, sites: [{ id: 1, code: 'default', name: 'Default Site', is_default: true }] } });
    }
    if (url.includes('/api/devices/summary')) return route.fulfill({ json: { total: 0, online: 0, offline: 0, unknown: 0 } });
    if (url.includes('/api/devices')) return route.fulfill({ json: { total: 0, devices: [] } });
    if (url.includes('/api/integrations/status')) return route.fulfill({ json: { integrations: {} } });
    if (url.includes('/api/topology/chains')) return route.fulfill({ json: { chains: [] } });
    if (url.includes('/api/segmentation/findings')) return route.fulfill({ json: { findings: [] } });
    if (url.includes('/api/notifications/channels')) return route.fulfill({ json: { channels: [] } });
    if (url.includes('/api/notifications/history')) return route.fulfill({ json: { notifications: [] } });
    if (url.includes('/api/notification-engine/channels')) return route.fulfill({ json: { channels: [] } });
    if (url.includes('/api/notification-engine/rules')) return route.fulfill({ json: { rules: [] } });
    if (url.includes('/api/notification-engine/delivery-history')) return route.fulfill({ json: { history: [] } });
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await page.getByRole('button', { name: 'Integrations', exact: true }).click();
  const region = page.getByRole('region', { name: 'Integration Center' });
  await expect(region).toBeVisible();
  await expect(region.getByText('Lab MikroTik SDKv2')).toBeVisible();
  await expect(region.getByText(/SDK v2\.0\.0/)).toBeVisible();
  await expect(region.getByLabel(/Transport/)).toBeVisible();

  // Switch vendor to SNMP and verify dynamic schema fields update
  await region.getByLabel(/Vendor/).selectOption('snmp');
  await expect(region.getByLabel(/SNMP Version/)).toBeVisible();
  await expect(region.getByLabel(/SNMP Port/)).toHaveValue('161');
});
