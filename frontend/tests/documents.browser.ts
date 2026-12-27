import { expect, test } from '@playwright/test';

test('search stays local and late summaries cannot overwrite the active PDF', async ({ page }) => {
  const docs = ['Alpha.pdf', 'Beta.pdf'].map((filename, i) => ({
    id: i + 1, filename, file_size: 100, page_count: 2,
    status: 'indexed', uploaded_at: '2026-01-01T00:00:00Z',
  }));
  const release = Promise.withResolvers<void>();
  const searches: string[] = [];
  await page.addInitScript(() => localStorage.setItem('sessionId', 'browser-fixture'));
  await page.route('http://127.0.0.1:8198/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (url.pathname === '/documents') {
      if (url.searchParams.has("search")) searches.push(url.search);
      return route.fulfill({ json: docs });
    }
    if (url.pathname.endsWith('/summary')) {
      const id = Number(url.pathname.split('/')[2]);
      if (id === 1) await release.promise;
      return route.fulfill({ json: { document_id: id, summary: 'Summary number ' + id } });
    }
    return route.fulfill({ json: url.pathname === '/conversations' ? [] : {} });
  });
  await page.goto('/documents');
  await expect(page.getByText('Beta.pdf', { exact: true })).toBeVisible();
  const search = page.getByRole('textbox', { name: 'Search documents', exact: true });
  await search.fill('aLpHa');
  await expect(page.getByText('Beta.pdf', { exact: true })).toHaveCount(0);
  const first = page.waitForRequest('**/documents/1/summary');
  await page.getByRole('button', { name: 'AI Summary' }).click();
  await first;
  await page.getByRole('button', { name: 'Close summary' }).click();
  await search.fill('Beta');
  await page.getByRole('button', { name: 'AI Summary' }).click();
  await expect(page.getByText('Summary number 2')).toBeVisible();
  const late = page.waitForResponse('**/documents/1/summary');
  release.resolve();
  await (await late).finished();
  await expect(page.getByText('Summary number 2')).toBeVisible();
  await expect(page.getByText('Summary number 1')).toHaveCount(0);
  expect(searches).toEqual([]);
});
