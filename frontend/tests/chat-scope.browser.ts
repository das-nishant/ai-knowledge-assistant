import { expect, test } from '@playwright/test';

for (const selection of ['doc:1', 'folder:Notes']) {
  test(`losing ${selection} never silently broadens the next question`, async ({ page }) => {
    const docs = [
      { id: 1, filename: 'Alpha.pdf', folder: 'Notes', status: 'indexed' },
      { id: 2, filename: 'Beta.pdf', folder: null, status: 'indexed' },
      { id: 3, filename: 'Pending.pdf', folder: null, status: 'processing' },
    ];
    let removed = false;
    const requests: unknown[] = [];
    await page.addInitScript(() => localStorage.setItem('sessionId', 'fixture'));
    await page.route('http://127.0.0.1:8198/**', route => {
      const path = new URL(route.request().url()).pathname;
      if (path === '/auth/me') return route.fulfill({ json: { id: 1, name: 'Tester' } });
      if (path === '/documents') return route.fulfill({ json: removed ? [docs[1]] : docs });
      if (path === '/chat/stream') {
        requests.push(route.request().postDataJSON());
        return route.fulfill({ status: 422, json: { detail: 'Test request' } });
      }
      return route.fulfill({ json: path === '/conversations' ? [] : {} });
    });
    await page.goto('/chat');
    const scope = page.getByRole('combobox', { name: 'Chat context' });
    await scope.selectOption(selection);
    await expect(scope).toHaveValue(selection);
    const question = page.getByPlaceholder(/Ask anything/);
    await question.fill('My draft');
    removed = true;
    await expect(scope).toHaveValue('unavailable', { timeout: 10000 });
    await expect(page.getByRole('alert')).toContainText('Choose another chat context');
    await expect(page.getByRole('button', { name: 'Summarize', exact: true })).toBeDisabled();
    await expect(page.locator('form button[type=submit]')).toBeDisabled();
    await question.press('Enter');
    await expect(question).toHaveValue('My draft');
    expect(requests).toEqual([]);
    await scope.selectOption('doc:2');
    await question.press('Enter');
    await expect.poll(() => requests.length).toBe(1);
    expect(requests[0]).toMatchObject({ document_id: 2, folder: null, message: 'My draft' });
  });
}
