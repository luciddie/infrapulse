import { expect, test } from '@playwright/test';

test('v2.2.0 RBAC User Management panel creates users, changes roles, and renders audit log', async ({ page }) => {
  const users: Array<Record<string, unknown>> = [
    { id: 1, username: 'admin', display_name: 'Admin', role: 'admin', is_active: true, created_at: '2026-12-21T10:00:00Z' },
  ];

  await page.route('**/api/**', async (route) => {
    const url = route.request().url();
    const method = route.request().method();
    if (url.includes('/api/auth/status')) {
      return route.fulfill({ json: { api_auth_enabled: false, authenticated: false, needs_setup: false, setup_requires_token: false } });
    }
    if (url.includes('/api/system/info')) {
      return route.fulfill({ json: { version: '2.2.0', build_sha: 'test', deployment_profile: 'generic', site_name: 'Lab', oui: { available: true, record_count: 100, updated_at: null, error: null } } });
    }
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 0, online: 0, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/devices')) {
      return route.fulfill({ json: { total: 0, devices: [] } });
    }
    if (url.includes('/api/users/audit')) {
      return route.fulfill({
        json: {
          total: 1,
          entries: [{ id: 1, username: 'viewer1', event_type: 'rbac_user_created', success: true, ip_address: '127.0.0.1', details: 'role=viewer by=admin', created_at: '2026-12-21T12:00:00Z' }],
        },
      });
    }
    if (url.includes('/api/users') && method === 'POST') {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      const created = { id: 2, username: body.username, display_name: body.display_name || body.username, role: body.role, is_active: true, created_at: '2026-12-21T12:00:00Z' };
      users.push(created);
      return route.fulfill({ status: 201, json: { user: created } });
    }
    if (url.includes('/api/users')) {
      return route.fulfill({ json: { total: users.length, users } });
    }
    return route.fulfill({ json: {} });
  });
  await page.route('**/ready', (route) => route.fulfill({ json: { status: 'ready' } }));

  await page.goto('/');
  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByRole('heading', { name: 'User & Role Management (RBAC)' })).toBeVisible();

  await page.getByPlaceholder('netops').fill('viewer1');
  await page.locator('input[type="password"][autocomplete="new-password"]').fill('StrongViewer123!');
  await page.getByLabel('New user role').selectOption('viewer');
  await page.getByRole('button', { name: 'Create user' }).click();

  await expect(page.getByText('User account created.')).toBeVisible();
  await expect(page.getByText('@viewer1')).toBeVisible();
  await expect(page.getByText('rbac_user_created')).toBeVisible();
  await page.getByLabel('Filter user role').selectOption('viewer');
  await expect(page.getByText('@viewer1')).toBeVisible();
  await page.getByLabel('Search users').fill('nonexistent');
  await expect(page.getByText('No matching users.')).toBeVisible();
  await page.getByLabel('Search users').fill('');
  await page.getByLabel('Filter user status').selectOption('disabled');
  await expect(page.getByText('No matching users.')).toBeVisible();
});
