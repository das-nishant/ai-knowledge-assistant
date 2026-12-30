import { expect, test } from '@playwright/test';

test('share feedback waits for clipboard permission and allows retry', async ({ page }) => {
  const firstWrite = Promise.withResolvers<void>();
  const writes: string[] = [];
  await page.exposeFunction('writeClipboard', async (text: string) => {
    writes.push(text);
    if (writes.length === 1) {
      await firstWrite.promise;
      throw new Error('Permission denied');
    }
  });
  await page.addInitScript(() => {
    localStorage.setItem('sessionId', 'fixture');
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: Reflect.get(window, 'writeClipboard') },
    });
  });
  await page.route('http://127.0.0.1:8198/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
    if (path === '/documents') return route.fulfill({ json: [{ id: 1, filename: 'Notes', status: 'indexed' }] });
    if (path === '/chat/stream') return route.fulfill({
      contentType: 'text/event-stream',
      body: 'data: {"type":"token","content":"Hello"}\n\ndata: {"type":"done","conversation_id":1,"sources":[]}\n\n',
    });
    if (path === '/conversations/1/share') return route.fulfill({ json: { share_token: 'example' } });
    return route.fulfill({ json: path === '/conversations' ? [] : {} });
  });
  await page.goto('/chat');
  const prompt = page.getByPlaceholder(/Ask anything/);
  await prompt.fill('Question');
  await prompt.press('Enter');
  await page.getByTitle('Share a snapshot of this conversation').click();
  const copy = page.getByTitle('Copy Link');
  await copy.click();
  await expect(copy).toBeDisabled();
  await expect(copy).toHaveText('Copying…');
  firstWrite.resolve();
  await expect(copy).toContainText('Copy failed');
  await copy.click();
  await expect(copy).toHaveText('Copied!');
  const url = new URL('/share/example', page.url()).href;
  expect(writes).toEqual([url, url]);

  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
  await copy.click();
  await expect(copy).toContainText('Copy failed');
});
