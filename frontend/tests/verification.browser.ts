import { expect, test } from '@playwright/test';

test('verifying a different email keeps the signed-in profile', async ({ page }) => {
  const owner = { id: 1, email: 'owner@example.com', name: 'Owner' };
  await page.addInitScript((profile) => {
    localStorage.setItem('sessionId', 'session');
    localStorage.setItem('user', JSON.stringify(profile));
  }, owner);
  await page.route('**/auth/me', route => route.fulfill({ json: owner }));
  await page.route('**/auth/verify-email', route => route.fulfill({
    json: { id: 2, name: 'Other', email: 'other@example.com', is_verified: true },
  }));
  await page.goto('/verify-email?token=fixture');
  await expect(page.getByText(/other@example.com/)).toBeVisible();
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('user')!))).toEqual(owner);
});

test('verification updates only the verified flag', async ({ page }) => {
  const owner = { id: 1, email: 'owner@example.com', name: 'Owner' };
  await page.addInitScript((profile) => {
    localStorage.setItem('sessionId', 'session');
    localStorage.setItem('user', JSON.stringify(profile));
  }, owner);
  await page.route('**/auth/me', route => route.fulfill({ json: owner }));
  await page.route('**/auth/verify-email', route => route.fulfill({
    json: { ...owner, name: 'Old name', is_verified: true },
  }));
  await page.goto('/verify-email?token=fixture');
  await expect(page.getByText(/owner@example.com/)).toBeVisible();
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('user')!))).toEqual({ ...owner, is_verified: true });
});
