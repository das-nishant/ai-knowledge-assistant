import { test, expect } from '@playwright/test';

test('retry during search keeps other files available after clearing', async ({ page }) => {
  let unavailable = true;
  const docs = ['Alpha.pdf', 'Beta.pdf'].map((filename, id) => ({
    id: id + 1, filename, status: 'indexed', file_size: 4, page_count: 1,
    uploaded_at: '2026-01-01T00:00:00Z',
  }));
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (url.pathname === '/documents') {
      if (unavailable) return route.fulfill({ status: 503, json: { detail: 'Retry library' } });
      return route.fulfill({ json: url.searchParams.has('search') ? docs.slice(0, 1) : docs });
    }
    return route.fulfill({ json: url.pathname === '/conversations' ? [] : {} });
  });
  await page.goto('/documents');
  const refresh = page.getByRole('button', { name: 'Refresh', exact: true });
  await expect(refresh).toBeVisible();
  const search = page.getByPlaceholder(/Search documents across/);
  await search.fill('Alpha');
  unavailable = false;
  await refresh.click();
  await expect(page.getByText('Alpha.pdf', { exact: true })).toBeVisible();
  await search.clear();
  await expect(page.getByText('Beta.pdf', { exact: true })).toBeVisible();
});
