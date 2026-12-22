import { expect, test } from '@playwright/test';

test('v2.2.0 layout audit: responsive discovery grid, non-clipped panel header buttons, full-width hotel import, zero mobile overflow', async ({ page }) => {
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
    if (url.includes('/api/devices/summary')) {
      return route.fulfill({ json: { total: 0, online: 0, offline: 0, unknown: 0 } });
    }
    if (url.includes('/api/hotel/rooms')) {
      return route.fulfill({ json: { total: 0, rooms: [] } });
    }
    if (url.includes('/api/integrations/mikrotik')) {
      return route.fulfill({ json: { connections: [], snapshot: null } });
    }
    return route.fulfill({ json: {} });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');

  // 1. Discovery: Network profiles & Network discovery sit in .discovery-grid with >= 16px separation and zero 0px touching
  await page.getByRole('button', { name: 'Discovery', exact: true }).click();
  const profilesBox = await page.locator('.discovery-grid > section').boundingBox();
  const discoveryBox = await page.locator('.discovery-grid > form').boundingBox();
  expect(profilesBox).toBeTruthy();
  expect(discoveryBox).toBeTruthy();
  if (profilesBox && discoveryBox) {
    const hGap = Math.max(discoveryBox.x - (profilesBox.x + profilesBox.width), profilesBox.x - (discoveryBox.x + discoveryBox.width));
    const vGap = Math.max(discoveryBox.y - (profilesBox.y + profilesBox.height), profilesBox.y - (discoveryBox.y + discoveryBox.height));
    expect(Math.max(hGap, vGap)).toBeGreaterThanOrEqual(16);
  }

  // 2. Integrations: "Add MikroTik connection" button must never be horizontally clipped
  await page.getByRole('button', { name: 'Integrations', exact: true }).click();
  const addBtn = page.getByRole('button', { name: /Add MikroTik connection/i });
  await expect(addBtn).toBeVisible();
  const clipped = await addBtn.evaluate((el) => el.scrollWidth > el.clientWidth + 2);
  expect(clipped).toBe(false);

  // 3. Hotel Rooms: import panel uses full desktop width instead of 540px narrow lock
  await page.getByRole('button', { name: 'Hotel Rooms', exact: true }).click();
  const importBox = await page.locator('.hotel-import-panel').boundingBox();
  expect(importBox).toBeTruthy();
  expect(importBox!.width).toBeGreaterThan(800);

  // 4. Mobile 390x844: Discovery has zero horizontal page overflow and clean vertical gap
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('.mobile-nav-btn').click();
  await page.getByRole('button', { name: 'Discovery', exact: true }).click();
  const mobileOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(mobileOverflow).toBeLessThanOrEqual(2);
  const mProf = await page.locator('.discovery-grid > section').boundingBox();
  const mDisc = await page.locator('.discovery-grid > form').boundingBox();
  const mobileVGap = Math.max(mDisc!.y - (mProf!.y + mProf!.height), mProf!.y - (mDisc!.y + mDisc!.height));
  expect(mobileVGap).toBeGreaterThanOrEqual(16);
});
