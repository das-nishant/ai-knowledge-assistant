import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';

test('register, reload, log out and sign back in against FastAPI', async ({ page }) => {
  const email = randomUUID() + '@example.com';
  const password = randomUUID();
  await page.goto('/register');
  await page.getByPlaceholder('Alex Mercer').fill('Browser Test');
  await page.locator('input[type=email]').fill(email);
  const passwords = page.locator('input[type=password]');
  await passwords.first().fill(password);
  await passwords.last().fill(password);
  await page.locator('button[type=submit]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await page.reload();
  await expect(page.getByText(email, { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Logout' }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.goto('/documents');
  await expect(page).toHaveURL(/\/login$/);
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill(password);
  await page.locator('button[type=submit]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
});
