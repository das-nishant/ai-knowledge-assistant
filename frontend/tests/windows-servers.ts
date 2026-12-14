import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer } from 'vite';

// Avoid shell grandchildren and taskkill on Windows. Own Vite directly and
// signal the Python worker through stdin, even with a venv launcher.
export default async function setup() {
  const api = 'http://127.0.0.1:8198';
  const data = mkdtempSync(join(tmpdir(), 'assistant-browser-'));
  const child = spawn('python', ['-m', 'scripts.browser_api'], {
    cwd: join(import.meta.dirname, '../..'), windowsHide: true,
    stdio: ['pipe', 'inherit', 'inherit'],
    env: {
      ...process.env, ENVIRONMENT: 'test', SECRET_KEY: randomUUID(), GROQ_API_KEY: '',
      DATABASE_URL: 'sqlite:///' + join(data, 'test.db'),
      UPLOAD_DIR: data, CHROMA_PERSIST_DIR: join(data, 'vectors'),
      ALLOWED_ORIGINS: 'http://127.0.0.1:5198', HF_HUB_OFFLINE: '1',
    },
  });
  const closed = new Promise<void>(resolve => child.once('close', () => resolve()));
  let vite: Awaited<ReturnType<typeof createServer>> | undefined;
  async function stop() {
    child.stdin.end();
    try {
      await Promise.all([closed, vite?.close()]);
    } finally {
      rmSync(data, { recursive: true, force: true, maxRetries: 5 });
    }
  }
  try {
    await once(child, 'spawn');
    const deadline = Date.now() + 120000;
    while (true) {
      if (child.exitCode !== null || Date.now() > deadline) throw Error('Test API failed to start');
      const response = await fetch(api + '/health', { signal: AbortSignal.timeout(2000) }).catch(() => null);
      if (response?.ok) break;
      await delay(250);
    }
    process.env.VITE_API_BASE_URL = api;
    vite = await createServer({ server: { host: '127.0.0.1', port: 5198, strictPort: true } });
    await vite.listen();
    return stop;
  } catch (error) {
    await stop();
    throw error;
  }
}
