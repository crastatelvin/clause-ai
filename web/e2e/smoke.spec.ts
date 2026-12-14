import { readFileSync } from 'node:fs';
import { Buffer } from 'node:buffer';
import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const REPORT = JSON.parse(
  readFileSync(
    path.join(process.cwd(), 'src/features/analysis/__fixtures__/golden-nda.json'),
    'utf8',
  ),
) as Record<string, unknown>;

const READINESS = {
  status: 'ready',
  version: '2.0.0',
  checks: { database: { ok: true, detail: null } },
};

const SETTINGS = {
  settings: {
    app: { name: 'ClauseAI', env: 'local', offline: true },
    analysis: { depth: 'balanced', language: 'en', max_document_pages: 400, confidence_floor: 0.45 },
  },
  overrides: {},
  updated_at: null,
};

const DOCUMENT = {
  id: 'doc_new',
  filename: 'nda-acme.pdf',
  mime: 'application/pdf',
  sha256: 'abc',
  size_bytes: 2048,
  page_count: 2,
  word_count: 500,
  created_at: '2026-12-10T10:00:00Z',
};

const ANALYSIS_ROW = {
  id: 'an_new',
  document_id: 'doc_new',
  status: 'succeeded',
  depth: 'balanced',
  jurisdiction: 'generic',
  risk_score: 100,
  risk_level: 'CRITICAL',
  error: null,
  created_at: '2026-12-10T10:00:00Z',
  started_at: null,
  completed_at: null,
};

const ONBOARDING = {
  status: 'in_progress',
  steps: [
    { id: 'environment', label: 'Environment', complete: true },
    { id: 'isolation', label: 'Isolation', complete: true },
    { id: 'toolchain', label: 'Toolchain', complete: true },
    { id: 'runtime', label: 'Runtime', complete: false },
    { id: 'models', label: 'Models', complete: false },
    { id: 'defaults', label: 'Defaults', complete: false },
    { id: 'access', label: 'Access', complete: false },
    { id: 'smoke', label: 'Smoke test', complete: false },
  ],
  state: {},
};

const CHAT_SSE = [
  'event: meta\ndata: {"type":"meta","analysis_id":"an_new","thread_id":"th_1"}\n\n',
  'event: token\ndata: {"type":"token","text":"The liability clause is uncapped."}\n\n',
  'event: usage\ndata: {"type":"usage","usage":{"prompt_tokens":12,"completion_tokens":7}}\n\n',
  'event: done\ndata: {"type":"done","thread_id":"th_1","finish_reason":"stop","citations":["' +
    String((REPORT.clauses as Array<{ id: string }>)[0]?.id ?? 'cl1') +
    '"],"sources":[],"not_found":false,"text":"The liability clause is uncapped.","usage":{"prompt_tokens":12,"completion_tokens":7}}\n\n',
].join('');

async function stubApi(page: Page): Promise<void> {
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = request.url();
    const method = request.method();

    if (url.includes('/auth/bootstrap-status')) {
      return route.fulfill({ json: { required: false } });
    }
    if (url.includes('/auth/me')) {
      return route.fulfill({
        status: 401,
        json: { error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } },
      });
    }
    if (url.includes('/readyz')) return route.fulfill({ json: READINESS });
    if (url.includes('/settings')) return route.fulfill({ json: SETTINGS });
    if (url.includes('/rules')) return route.fulfill({ json: { items: [] } });
    if (url.includes('/data/backups')) {
      return route.fulfill({ json: { items: [], backup_dir: 'data/backups' } });
    }
    if (url.includes('/onboarding/status')) return route.fulfill({ json: ONBOARDING });
    if (url.includes('/onboarding/')) {
      return route.fulfill({
        json: { ...ONBOARDING, status: 'completed', completed_at: '2026-12-10T10:00:00Z' },
      });
    }

    if (url.includes('/chat')) {
      return route.fulfill({
        status: 200,
        headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
        body: CHAT_SSE,
      });
    }

    if (url.includes('/export')) {
      return route.fulfill({
        status: 200,
        headers: {
          'Content-Type': 'application/pdf',
          'Content-Disposition': 'attachment; filename="clauseai-report.pdf"',
        },
        body: Buffer.from('%PDF-1.4\n%%EOF\n'),
      });
    }

    if (url.includes('/analyses/an_new')) {
      return route.fulfill({ json: { ...REPORT, analysis_id: 'an_new' } });
    }
    if (url.includes('/analyses') && method === 'POST') {
      return route.fulfill({ status: 202, json: { analysis_id: 'an_new', job_id: 'job_1' } });
    }
    if (url.includes('/analyses')) {
      return route.fulfill({
        json: { items: [ANALYSIS_ROW], total: 1, limit: 10, offset: 0 },
      });
    }

    if (url.includes('/documents') && method === 'POST') {
      return route.fulfill({ status: 201, json: DOCUMENT });
    }
    if (url.includes('/documents')) {
      return route.fulfill({ json: { items: [DOCUMENT], total: 1, limit: 100, offset: 0 } });
    }

    return route.fulfill({ json: {} });
  });
}

test('onboarding → upload → analyze → chat → export', async ({ page }) => {
  await stubApi(page);

  // 1. Onboarding can be skipped to a rules-only setup.
  await page.goto('/onboarding');
  await page.getByRole('button', { name: /Skip/ }).click();
  await expect(page).toHaveURL(/\/library$/);

  // 2. Upload a contract.
  await page.goto('/upload');
  await page.setInputFiles('input[type="file"]', {
    name: 'nda-acme.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n%%EOF\n'),
  });
  await page.getByRole('button', { name: 'Start analysis' }).click();

  // 3. The report opens.
  await expect(page).toHaveURL(/\/analysis\/an_new/);
  await expect(page.getByRole('heading', { name: 'sample_nda.txt', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Contract versions' })).toHaveCount(0);

  // 4. Chat streams a grounded answer and shows a citation.
  await page.getByRole('tab', { name: 'Chat' }).click();
  await expect(page).toHaveURL(/\/analysis\/an_new\/chat/);
  await page.getByRole('button', { name: /Summarize the riskiest clauses/ }).click();
  await expect(page.getByText('The liability clause is uncapped.')).toBeVisible();
  await expect(page.locator('.chat__citation-chip').first()).toBeVisible();

  // 5. Export downloads a file and raises a success toast.
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'PDF', exact: true }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/\.pdf$/);
  await expect(page.getByText('PDF export ready.')).toBeVisible();
});

test.describe('mobile', () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test('drawer navigation opens and closes', async ({ page }) => {
    await stubApi(page);
    await page.goto('/library');

    const toggle = page.getByRole('button', { name: 'Open navigation' });
    await expect(toggle).toBeVisible();
    await toggle.click();

    const sidebar = page.locator('#app-sidebar');
    await expect(sidebar).toBeVisible();
    await expect(page.getByRole('link', { name: /Library/ })).toBeVisible();

    // The scrim spans the viewport, so its centre point sits underneath the
    // 240px drawer. Click the strip the drawer leaves exposed on the right.
    const scrim = page.locator('.app-shell__scrim');
    await scrim.click({ position: { x: 360, y: 700 } });
    await expect(scrim).toHaveCount(0);
    await expect(toggle).toBeVisible();

    // Escape dismisses a reopened drawer as well.
    await page.locator('.app-topbar__menu').click();
    await expect(sidebar).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(scrim).toHaveCount(0);
    await expect(toggle).toBeVisible();
  });

  test('upload and report fit a phone viewport', async ({ page }) => {
    await stubApi(page);
    await page.goto('/upload');
    await expect(page.getByRole('heading', { name: 'Analyze a contract' })).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
});
