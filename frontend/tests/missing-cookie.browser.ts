import { expect, test } from '@playwright/test';

for (const route of ['login', 'register']) {
  test(route + ' stays on the form when the cookie is missing', async ({ page }) => {
    await page.route('**/auth/' + route, request => request.fulfill({
      json: { session_id: 'new-id', user: { id: 1 } },
    }));
    await page.route('**/auth/me', request => request.fulfill({ status: 401, json: {} }));
    await page.goto('/' + route);
    if (route === 'register') await page.getByPlaceholder('Alex Mercer').fill('Demo User');
    await page.locator('input[type=email]').fill('demo@example.com');
    for (const input of await page.locator('input[type=password]').all()) {
      await input.fill('example demo forest path');
    }
    const check = page.waitForRequest('**/auth/me');
    await page.locator('button[type=submit]').click();
    expect((await check).headers()['x-session-id']).toBe('new-id');
    await expect(page.getByText(/allow cookies/)).toBeVisible();
    await expect(page).toHaveURL('/' + route);
    expect(await page.evaluate(() => localStorage.getItem('sessionId'))).toBeNull();
  });
}
