import { expect, test } from '@playwright/test';

test('login displays the server wait time and handles a missing header', async ({ page }) => {
  let first = true;
  await page.route('**/auth/login', route => {
    const headers: Record<string, string> = first
      ? { 'Retry-After': '45', 'Access-Control-Expose-Headers': 'Retry-After' } : {};
    first = false;
    return route.fulfill({ status: 429, headers, json: { detail: 'Please wait.' } });
  });
  await page.goto('/login');
  await page.locator('input[type=email]').fill('demo@example.com');
  await page.locator('input[type=password]').fill('example demo password');
  const submit = page.locator('button[type=submit]');
  await submit.click();
  await expect(page.getByText(/Try again in 45 seconds/)).toBeVisible();
  await submit.click();
  await expect(page.getByText('Please wait.')).toBeVisible();
});
