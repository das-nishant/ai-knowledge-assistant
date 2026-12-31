import { expect, test } from '@playwright/test';

for (const action of ['reset-password', 'verify-email']) {
  test(action + ' clears the token and keeps the form usable', async ({ page }) => {
    await page.route('**/auth/' + action, route => route.fulfill({
      json: { message: 'Done', email: 'demo@example.com', is_verified: true },
    }));
    const submitted = page.waitForRequest('**/auth/' + action);
    await page.goto('/' + action + '?source=mail&token=example%2Bvalue#section');
    await expect(page).toHaveURL('/' + action + '?source=mail#section');
    if (action === 'reset-password') {
      for (const field of await page.locator('input[type=password]').all()) {
        await field.fill('winter orchard meadow river');
      }
      await page.locator('button[type=submit]').click();
    }
    expect((await submitted).postDataJSON().token).toBe('example+value');
  });
}
