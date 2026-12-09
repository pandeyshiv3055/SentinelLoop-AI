import { expect, test } from '@playwright/test';

const API = `http://localhost:${process.env.E2E_API_PORT || 8010}`;

test('AI triage badge -> use AI note -> approve -> workflow outbox', async ({ page, request }) => {
  // Seeded alerts exist but were not triaged (they did not come from the live detector): queue triage.
  const pending = await (await request.get(`${API}/api/alerts?status=PENDING`)).json();
  expect(pending.length).toBeGreaterThanOrEqual(4);
  for (const alert of pending) {
    const r = await request.post(`${API}/api/ai/triage/${alert.id}/rerun`);
    expect(r.status()).toBe(202);
  }

  await page.goto('/');
  // Review Queue is collapsed below the camera by default; expand it before reviewing.
  const queueToggle = page.getByRole('button', { name: /review queue/i });
  if ((await queueToggle.getAttribute('aria-expanded')) === 'false') {
    await queueToggle.click();
  }
  const firstCard = page.locator('article').first();

  // AI triage appears (via WebSocket or lazy fetch) and is advisory only.
  const panel = firstCard.getByTestId('ai-triage-panel');
  await expect(panel).toBeVisible({ timeout: 30_000 });
  await expect(panel).toContainText('AI-generated');

  // "Use AI note" fills the textbox but does not decide anything.
  await panel.getByRole('button', { name: /use ai note/i }).click();
  const note = firstCard.locator('input.note-input');
  await expect(note).toHaveValue(/fake gateway note/i);
  const stillPending = await (await request.get(`${API}/api/alerts?status=APPROVED`)).json();
  expect(stillPending).toHaveLength(0);

  // The manager approves.
  await firstCard.getByRole('button', { name: /approve incident/i }).click();
  await expect
    .poll(async () => (await (await request.get(`${API}/api/alerts?status=APPROVED`)).json()).length)
    .toBe(1);

  // The post-approval playbook ran in dry-run mode and recorded its outbox steps.
  const approved = (await (await request.get(`${API}/api/alerts?status=APPROVED`)).json())[0];
  await expect
    .poll(
      async () => {
        const runs = await (await request.get(`${API}/api/workflows/runs?alert_id=${approved.id}`)).json();
        return runs.length ? runs[0].status : 'NONE';
      },
      { timeout: 30_000 }
    )
    .toMatch(/SUCCESS|PARTIAL/);
  const runs = await (await request.get(`${API}/api/workflows/runs?alert_id=${approved.id}`)).json();
  const stepIds = runs[0].steps.map((s) => s.id);
  expect(stepIds).toContain('ticket');
  expect(runs[0].dry_run).toBe(true);
});


