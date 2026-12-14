import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

test('registration survives a FastAPI validation error and allows a correction', async ({ page }) => {
  await page.goto('/register');
  const name = page.getByPlaceholder('Alex Mercer');
  await name.fill('  ');
  await page.locator('input[type=email]').fill(randomUUID() + '@example.com');
  const passwords = page.locator('input[type=password]');
  await passwords.first().fill('example123');
  await passwords.last().fill('example123');
  const submit = page.locator('button[type=submit]');
  const [invalid] = await Promise.all([
    page.waitForResponse(response => response.status() === 422),
    submit.click(),
  ]);
  expect((await invalid.json()).detail[0]).not.toHaveProperty('input');
  await expect(page.getByText(/non-whitespace characters/)).toBeVisible();
  await name.fill('Valid Name');
  await submit.click();
  await expect(page).toHaveURL(/\/dashboard$/);
});
