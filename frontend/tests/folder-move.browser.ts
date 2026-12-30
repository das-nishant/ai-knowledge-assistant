import { expect, test } from '@playwright/test';

test('an empty folder survives a failed move and can be used on retry', async ({ page }) => {
  const key = 'custom_folders_1';
  const doc = { id: 1, filename: 'Report.pdf', status: 'indexed', uploaded_at: '2026-01-01T00:00:00Z' };
  let attempts = 0;
  await page.addInitScript(key => {
    localStorage.setItem('sessionId', 'fixture');
    localStorage.setItem(key, JSON.stringify(['Research']));
  }, key);
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (path === '/documents') return route.fulfill({ json: [doc] });
    if (path === '/documents/1/folder') {
      expect(route.request().postDataJSON()).toEqual({ folder: 'Research' });
      if (++attempts === 1) return route.fulfill({ status: 503, json: { detail: 'Move failed' } });
      return route.fulfill({ json: { ...doc, folder: 'Research' } });
    }
    return route.fulfill({ json: path === '/conversations' ? [] : {} });
  });
  await page.goto('/documents');
  const move = async () => {
    await page.getByTitle('Move to folder').click();
    await page.getByRole('button', { name: 'Research', exact: true }).click();
  };
  const stored = () => page.evaluate(key => localStorage.getItem(key), key);
  await move();
  await expect(page.getByText('Move failed', { exact: true })).toBeVisible();
  await expect(page.getByText('Research', { exact: true })).toBeVisible();
  expect(await stored()).toBe('["Research"]');
  await move();
  await expect.poll(stored).toBe('[]');
  await expect(page.getByText('Move failed', { exact: true })).toHaveCount(0);
  await page.getByText('Research', { exact: true }).click();
  await expect(page.getByText('Report.pdf', { exact: true })).toBeVisible();
});
