import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

test('new passwords count Unicode characters and display server policy errors', async ({ page }) => {
  await page.goto('/register');
  await page.getByPlaceholder('Alex Mercer').fill('Policy Test');
  await page.locator('input[type=email]').fill(randomUUID() + '@example.com');
  const passwords = page.locator('input[type=password]');
  for (const value of ['oak blue nigh🌙', 'Password123456!', 'oak blue night🌙']) {
    await passwords.first().fill(value);
    await passwords.last().fill(value);
    await page.locator('button[type=submit]').click();
    if (value === 'oak blue nigh🌙') await expect(page.getByText(/Leading and trailing/)).toBeVisible();
    else if (value === 'Password123456!') await expect(page.getByText(/less predictable/)).toBeVisible();
    else await expect(page).toHaveURL(/\/dashboard$/);
  }
});

test('registration survives a FastAPI validation error and allows a correction', async ({ page }) => {
  await page.goto('/register');
  const name = page.getByPlaceholder('Alex Mercer');
  await name.fill('  ');
  await page.locator('input[type=email]').fill(randomUUID() + '@example.com');
  const passwords = page.locator('input[type=password]');
  await passwords.first().fill('orchard sparrow blue trail');
  await passwords.last().fill('orchard sparrow blue trail');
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
