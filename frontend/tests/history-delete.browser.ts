import { test, expect } from '@playwright/test';

test('history reports a failed deletion and retries the same conversation', async ({ page }) => {
  let attempts = 0;
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    const row = { id: 42, title: 'Original', created_at: '2026-01-01T00:00:00Z', message_count: 1 };
    if (path === '/conversations/42' && route.request().method() === 'DELETE') {
      if (++attempts === 1) return route.fulfill({ status: 503, json: { detail: 'Operation failed' } });
      return route.fulfill({ status: 204 });
    }
    if (path === '/conversations') {
      return route.fulfill({ json: attempts < 2 ? [row] : [] });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('/history');
  const original = page.getByRole('heading', { name: 'Original' });
  await original.hover();
  await page.getByTitle('Delete', { exact: true }).last().click();
  await expect(page.getByRole('alert')).toContainText('Operation failed');
  await expect(original).toBeVisible();
  await page.getByText('Retry deletion').click();
  await expect(page.getByText('No conversation history found.')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
  expect(attempts).toBe(2);
});
