import { test, expect } from '@playwright/test';

test('deleting a failed rename releases the other editors', async ({ page }) => {
  let rows = ['First chat', 'Second chat'].map((title, id) => ({
    id: id + 1, title, updated_at: '2026-01-01T00:00:00Z', message_count: 1,
  }));
  await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (path === '/conversations/1') {
      if (route.request().method() === 'PATCH') return route.fulfill({ status: 503, json: { detail: 'Unavailable' } });
      rows = rows.slice(1);
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: path === '/conversations' ? rows : [] });
  });
  await page.goto('/history');
  await page.getByRole('heading', { name: 'First chat' }).hover();
  await page.getByTitle('Rename', { exact: true }).first().click();
  const input = page.getByLabel('Conversation title');
  await input.fill('Draft');
  await input.press('Enter');
  await expect(page.getByText('Retry rename')).toBeVisible();
  await page.getByTitle('Delete', { exact: true }).first().click();
  await expect(page.getByTitle('Rename', { exact: true })).toHaveCount(1);
  await page.getByTitle('Rename', { exact: true }).click();
  await expect(input).toHaveValue('Second chat');
  await expect(page.getByText('Retry rename')).toHaveCount(0);
});
