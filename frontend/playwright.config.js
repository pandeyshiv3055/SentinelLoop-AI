import fs from 'node:fs';
import { defineConfig } from '@playwright/test';

const PY = '.venv\\Scripts\\python.exe'; // webServer cwd is the repo root
const DB = 'storage/e2e.db';
// Dedicated ports so E2E never collides with a developer's running app on 8000/5173.
const API_PORT = Number(process.env.E2E_API_PORT || 8010);
const WEB_PORT = Number(process.env.E2E_WEB_PORT || 5183);

// Fresh seeded database for every run (only in the main process, not in workers).
if (!process.env.TEST_WORKER_INDEX) {
  for (const suffix of ['', '-wal', '-shm']) {
    try {
      fs.rmSync(`../${DB}${suffix}`);
    } catch {
      /* ignore */
    }
  }
}

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  retries: 0,
  workers: 1,
  use: { baseURL: `http://localhost:${WEB_PORT}`, headless: true },
  // Set E2E_EXTERNAL_SERVERS=1 to start the API (E2E_API_PORT) and Vite (E2E_WEB_PORT) yourself.
  webServer: process.env.E2E_EXTERNAL_SERVERS ? undefined : [
    {
      // Seeds demo alerts, then serves the API with AI on + the deterministic fake gateway (no network).
      command: `${PY} -m scripts.seed_demo && ${PY} -m uvicorn backend.main:app --port ${API_PORT}`,
      cwd: '..',
      url: `http://localhost:${API_PORT}/api/health`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: {
        DATABASE_URL: `sqlite:///./${DB}`,
        AI_ENABLED: 'true',
        GATEWAY_FAKE: 'true',
        EMBEDDER: 'hash',
        WORKFLOW_DRY_RUN: 'true',
        OUTBOX_DIR: 'storage/e2e_outbox',
        CHROMA_DIR: 'storage/e2e_chroma',
        LANGGRAPH_DB: 'storage/e2e_langgraph.db',
        CORS_ORIGINS: `http://localhost:${WEB_PORT}`,
      },
    },
    {
      command: `npm run dev -- --port ${WEB_PORT} --strictPort --bypass-lock`,
      url: `http://localhost:${WEB_PORT}`,
      env: { VITE_API_BASE: `http://localhost:${API_PORT}` },
      timeout: 60_000,
      reuseExistingServer: false,
    },
  ],
});

