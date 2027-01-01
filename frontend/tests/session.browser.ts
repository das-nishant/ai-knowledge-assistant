import { expect, test, type Page } from '@playwright/test';
import { randomUUID } from 'node:crypto';

async function register(page: Page) {
  const email = randomUUID() + '@example.com';
  const password = randomUUID();
  await page.goto('/register');
  await page.getByPlaceholder('Alex Mercer').fill('Browser Test');
  await page.locator('input[type=email]').fill(email);
  const passwords = page.locator('input[type=password]');
  await passwords.first().fill(password);
  await passwords.last().fill(password);
  await page.locator('button[type=submit]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
  return { email, password };
}

function profileResponse(page: Page) {
  return page.waitForResponse(response =>
    response.request().method() === 'GET' && new URL(response.url()).pathname === '/auth/me'
  );
}

for (const mode of ['blocked', 'quota'] as const) {
  test(`session stays usable with ${mode} storage`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(mode => {
      if (mode === 'blocked') {
        Object.defineProperty(window, 'localStorage', {
          get() { throw new DOMException('Storage disabled', 'SecurityError'); },
        });
      } else {
        Storage.prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
      }
    }, mode);
    const { email } = await register(page);
    await expect(page.getByText(email, { exact: true }).first()).toBeVisible();
    await page.getByRole('button', { name: 'Logout' }).click();
    await expect(page).toHaveURL(/\/login$/);
    expect((await page.context().cookies()).some(cookie => cookie.name === 'assistant_session')).toBe(false);
    await page.goto('/dashboard');
    await expect(page.locator('input[type=email]')).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test('legacy credentials are discarded on upgrade', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'legacy');
    localStorage.setItem('user', JSON.stringify({ id: 1 }));
  });
  await page.goto('/dashboard');
  await expect(page).toHaveURL(/\/login$/);
  expect(await page.evaluate(() => ['token', 'user', 'sessionId'].map(key =>
    localStorage.getItem(key)))).toEqual([null, null, null]);
});

test('register, reopen, log out and sign back in against FastAPI', async ({ page }) => {
  const { email, password } = await register(page);
  const cookies = await page.context().cookies();
  expect(cookies.some(cookie => cookie.name === 'assistant_session' && cookie.httpOnly)).toBe(true);
  expect(await page.evaluate(() => localStorage.getItem('token'))).toBeNull();
  expect(await page.evaluate(() => document.cookie)).not.toContain('assistant_session=');
  // The profile must come from the server after reload.
  await page.evaluate(() => localStorage.removeItem('user'));
  // Dispose of any in-flight registration requests before observing the cold load.
  await page.goto('about:blank');
  const [profile] = await Promise.all([profileResponse(page), page.goto('/dashboard')]);
  expect(profile.status()).toBe(200);
  expect(await profile.json()).toMatchObject({ email, name: 'Browser Test' });
  await expect(page.getByText(email, { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Logout' }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.context().cookies()).some(cookie => cookie.name === 'assistant_session')).toBe(false);
  await page.goto('/documents', { waitUntil: 'commit' });
  await expect(page).toHaveURL(/\/login$/);
  await page.locator('input[type=email]').fill(email);
  await page.locator('input[type=password]').fill(password);
  await page.locator('button[type=submit]').click();
  await expect(page).toHaveURL(/\/dashboard$/);
});

test('an expired session clears the cached profile and redirects to login', async ({ page }) => {
  await register(page);
  await page.goto('about:blank');
  // Simulate expiry of a previously valid session without a wall-clock wait.
  await page.route('**/auth/me', route => route.fulfill({
    status: 401, json: { detail: 'Token expired' },
  }));
  const [profile] = await Promise.all([profileResponse(page), page.goto('/documents', { waitUntil: 'commit' })]);
  expect(profile.status()).toBe(401);
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.locator('input[type=email]')).toBeVisible();
  expect(await page.evaluate(() => [
    localStorage.getItem('sessionId'), localStorage.getItem('user'),
  ])).toEqual([null, null]);
});

test('logout in a second tab removes the first tab’s authenticated view', async ({ page, context }) => {
  const { email } = await register(page);
  await expect(page.getByText(email, { exact: true }).first()).toBeVisible();
  const second = await context.newPage();
  await second.goto('/dashboard');
  await second.getByRole('button', { name: 'Logout' }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByText(email, { exact: true })).toHaveCount(0);
});

test('expired credentials clear the session on a public page', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sessionId', 'expired');
    localStorage.setItem('user', JSON.stringify({ id: 1 }));
  });
  await page.route('**/auth/me', route => route.fulfill({ status: 401, json: {} }));
  await page.goto('/verify-email');
  await expect(page.getByRole('link', { name: 'Continue to Sign In' })).toBeVisible();
  await expect(page).toHaveURL(/verify-email$/);
  expect(await page.evaluate(() => localStorage.getItem('user'))).toBeNull();
});

for (const failure of ['offline', '503']) {
  test('session survives ' + failure + ' and recovers on retry', async ({ page }) => {
    const { email } = await register(page);
    const stored = () => page.evaluate(() => [localStorage.getItem('sessionId'), localStorage.getItem('user')]);
    const before = await stored();
    await page.goto('about:blank');
    await page.route('**/auth/me', route => failure === 'offline'
      ? route.abort('internetdisconnected')
      : route.fulfill({ status: 503, json: { detail: 'Unavailable' } }));
    await page.goto('/dashboard');
    const retry = page.getByRole('button', { name: 'Retry', exact: true });
    await expect(retry).toBeVisible();
    expect(await stored()).toEqual(before);
    await expect(page.getByText(email, { exact: true })).toHaveCount(0);
    await page.unroute('**/auth/me');
    await retry.click();
    await expect(page.getByText(email, { exact: true }).first()).toBeVisible();
    await expect(page).toHaveURL(/\/dashboard$/);
  });
}
