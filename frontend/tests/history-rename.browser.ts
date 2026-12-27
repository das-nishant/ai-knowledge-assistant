import { test, expect } from '@playwright/test';

test('history keeps the edited title after failure and retries', async ({ page }) => {
  let attempts = 0;
  let offline = false;
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    const row = { id: 42, title: 'Original', created_at: '2026-01-01T00:00:00Z', message_count: 1 };
    if (path === '/conversations/42' && route.request().method() === 'PATCH') {
      if (++attempts === 1) return route.fulfill({ status: 503, json: { detail: 'Operation failed' } });
      return route.fulfill({ json: { ...row, title: 'Updated' } });
    }
    if (path === '/conversations') {
      if (offline) return route.fulfill({ status: 503, json: {} });
      return route.fulfill({ json: attempts < 2 ? [row] : [{ ...row, title: 'Updated' }] });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('/history');
  const original = page.getByRole('heading', { name: 'Original' });
  await original.hover();
  await page.getByTitle('Rename', { exact: true }).click();
  const input = page.getByLabel('Conversation title');
  await input.fill('Updated');
  await input.press('Enter');
  await expect(page.getByRole('alert')).toContainText('Operation failed');
  await expect(input).toHaveValue('Updated');
  offline = true;
  await page.getByPlaceholder(/Search conversation history/).fill('Original');
  await expect(page.getByText('Retry search')).toBeVisible();
  offline = false;
  await page.getByText('Retry search').click();
  await expect(input).toHaveValue('Updated');
  await page.getByText('Retry rename').click();
  await expect(page.getByRole('heading', { name: 'Updated' })).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
  expect(attempts).toBe(2);
});
