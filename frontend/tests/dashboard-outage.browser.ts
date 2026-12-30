import { test, expect } from '@playwright/test';

test('dashboard distinguishes unavailable lists and totals from an empty account', async ({ page }) => {
  let offline = true;
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (offline) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } });
    if (path === '/documents/stats') {
      return route.fulfill({ json: { total_documents: 0, total_pages: 0, total_file_size_bytes: 0, indexed_count: 0 } });
    }
    if (path === '/auth/usage') {
      return route.fulfill({ json: { storage_bytes_limit: 1048576, queries_daily_limit: 10, queries_today: 0 } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto('/dashboard');
  await expect(page.getByText('Recent documents unavailable.')).toBeVisible();
  await expect(page.getByText('Recent conversations unavailable.')).toBeVisible();
  await expect(page.getByText("No conversations yet", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/No documents uploaded yet/)).toHaveCount(0);
  await expect(page.getByRole('heading', { name: '—', exact: true })).toHaveCount(4);
  offline = false;
  await page.getByText('Retry dashboard').click();
  await expect(page.getByText(/No documents uploaded yet/)).toBeVisible();
  await expect(page.getByText(/No conversations yet. Start a chat/)).toBeVisible();
  await expect(page.getByRole('heading', { name: '0 B' })).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});
