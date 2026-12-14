import { defineConfig } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const python = process.platform === 'win32' ? 'python' : 'venv/bin/python';
const ui = 'http://127.0.0.1:5198';
const api = 'http://127.0.0.1:8198';
const data = mkdtempSync(join(tmpdir(), 'assistant-browser-'));
process.on('exit', () => rmSync(data, { recursive: true, force: true }));

export default defineConfig({
  testMatch: '**/*.browser.ts',
  use: { baseURL: ui, launchOptions: { executablePath: process.env.BROWSER_PATH } },
  webServer: [
    {
      command: `cd .. && ${python} -m uvicorn app.main:app --port 8198`,
      url: api + '/health',
      timeout: 120000,
      env: {
        ENVIRONMENT: 'test', SECRET_KEY: randomUUID(), GROQ_API_KEY: '',
        DATABASE_URL: 'sqlite:///' + join(data, 'test.db'),
        UPLOAD_DIR: data, CHROMA_PERSIST_DIR: join(data, 'vectors'),
        ALLOWED_ORIGINS: ui, HF_HUB_OFFLINE: '1',
      },
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 5198 --strictPort',
      url: ui,
      env: { VITE_API_BASE_URL: api },
    },
  ],
});
