import { test, expect } from '@playwright/test';

test('a failed history search hides previous matches and recovers on retry', async ({ page }) => {
  let offline = true;
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (url.pathname !== '/conversations') return route.fulfill({ json: [] });
    const query = url.searchParams.get('search');
    if (query && offline) return route.fulfill({ status: 503, json: {} });
    return route.fulfill({ json: [{ id: 1, title: query || 'Original', updated_at: '2026-01-01T00:00:00Z' }] });
  });
  await page.goto('/history');
  const old = page.getByRole('heading', { name: 'Original' });
  await expect(old).toBeVisible();
  await page.getByPlaceholder(/Search conversation history/).fill('Target');
  await expect(page.getByRole('alert')).toContainText('Could not load');
  await expect(old).toHaveCount(0);
  await expect(page.getByText('No conversation history found.')).toHaveCount(0);
  offline = false;
  await page.getByText('Retry search').click();
  await expect(page.getByRole('heading', { name: 'Target' })).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});
