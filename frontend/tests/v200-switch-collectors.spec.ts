import { expect, test } from '@playwright/test';

test('v2.0.0 Switch & L2 Collectors panel supports ORIGO/SNMP/LLDP/FDB creation, test, collect, and tabs', async ({ page }) => {
  const connections: Array<Record<string, unknown>> = [];

  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const url = req.url();
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 1, online: 1, offline: 0, unknown: 0 } });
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
      return route.fulfill({ json: { integrations: [] } });
    }
    if (url.includes('/api/agents')) {
      return route.fulfill({ json: { agents: [{ id: 2, name: 'switch-agent', status: 'online' }] } });
    }
    if (url.includes('/api/integration-sdk/connections') && req.method() === 'GET') {
      return route.fulfill({ json: { connections } });
    }
    if (url.includes('/api/integration-sdk/connections') && req.method() === 'POST') {
      if (url.endsWith('/validate')) {
        return route.fulfill({ json: { valid: true, error: null } });
      }
      if (url.endsWith('/collect')) {
        return route.fulfill({ json: { run: { id: 201, status: 'queued', observations_count: 3 }, job: { job_uid: 'job-l2' } } });
      }
      const body = req.postDataJSON() as Record<string, unknown>;
      const created = {
        id: 12,
        name: body.name,
        vendor: body.vendor,
        host: body.host,
        port: body.port ?? 161,
        protocol: body.protocol ?? 'snmp',
        freshness: 'fresh',
        capabilities: ['fdb', 'lldp_neighbors'],
        config: body.config ?? {},
        last_collected_at: '2026-12-21T07:00:00Z',
        last_error: null,
      };
      connections.push(created);
      return route.fulfill({ status: 201, json: { connection: created } });
    }
    if (url.includes('/api/integration-sdk/l2/latest')) {
      return route.fulfill({
        json: {
          available: true,
          snapshot: {
            source_vendor: 'origo',
            source_host: '192.168.4.90',
            collected_at: '2026-12-21T07:00:00Z',
            counts: { fdb_entry: 1, lldp_neighbor: 1, interface: 1, vlan: 1, poe_port: 1 },
            sections: {
              fdb_entry: [{ mac: '00:11:22:33:44:55', port: 'Gi1/0/5', vlan_id: 10 }],
              lldp_neighbor: [{ local_port: 'Gi1/0/24', remote_sys_name: 'Cosmos-CCR2004' }],
              interface: [{ if_index: 1, ifDescr: 'Gi1/0/1' }],
              vlan: [{ vlan_id: 10, name: 'Management' }],
              poe_port: [{ port: 'Gi1/0/5', status: 'delivering' }],
            },
            correlation: { unique_macs: 1, matched_devices: 1, access_port_bindings: 1, uplink_ports: 1 },
            findings: [{ kind: 'multi_mac_uplink_ports', severity: 'info', message: 'Detected 1 multi-MAC trunk/uplink port(s)' }],
          },
        },
      });
    }
    return route.fulfill({ json: {} });
  });

  await page.goto('/');
  await page.getByRole('button', { name: 'Integrations' }).click();

  await expect(page.getByRole('heading', { name: /Switch & L2 Collectors/ })).toBeVisible();
  await page.getByRole('button', { name: 'Add L2 collector' }).click();
  await page.getByPlaceholder('ORIGO Switch 01').fill('ORIGO Floor 4');
  await page.getByLabel('Switch IP / Host').fill('192.168.4.90');
  await page.getByPlaceholder('origo_snmp_ro').fill('origo_ro');
  await page.getByRole('button', { name: 'Save L2 collector' }).click();

  await expect(page.getByText('ORIGO Floor 4')).toBeVisible();
  await page.getByRole('button', { name: 'Test L2' }).click();
  await expect(page.getByText('L2 connection configuration valid.')).toBeVisible();

  await page.getByRole('button', { name: 'Collect L2' }).click();
  await expect(page.getByText('00:11:22:33:44:55')).toBeVisible();
  await page.getByRole('button', { name: /LLDP Neighbors \(1\)/ }).click();
  await expect(page.getByText('Cosmos-CCR2004')).toBeVisible();
  await page.getByRole('button', { name: /PoE Ports \(1\)/ }).click();
  await expect(page.getByText('delivering')).toBeVisible();
});
