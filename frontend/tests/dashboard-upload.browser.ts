import { test, expect } from '@playwright/test';

test('dashboard shows the quota failure and allows retry with the same file', async ({ page }) => {
  let attempts = 0;
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (path === '/documents/upload') {
      if (++attempts === 1) return route.fulfill({ status: 429, json: { detail: 'Document quota reached' } });
      return route.fulfill({ json: { id: 1 } });
    }
    return route.fulfill({ json: ['/documents', '/conversations'].includes(path) ? [] : {} });
  });
  await page.goto('/dashboard');
  const input = page.locator('input[type=file]');
  const file = { name: 'test.txt', mimeType: 'text/plain', buffer: Buffer.from('Hello') };
  await input.setInputFiles(file);
  await expect(page.getByRole('alert')).toContainText('Document quota reached');
  await input.setInputFiles(file);
  await expect.poll(() => attempts).toBe(2);
  await expect(page.getByText('Select File')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});
