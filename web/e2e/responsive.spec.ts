import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const AXE_PATH = path.join(process.cwd(), 'node_modules/axe-core/axe.min.js');

const READINESS = {
  status: 'ready',
  version: '2.0.0',
  checks: { database: { ok: true, detail: null } },
};

const SETTINGS = {
  settings: {
    app: { name: 'ClauseAI', env: 'local', offline: true },
    analysis: {
      depth: 'balanced',
      language: 'en',
      max_document_pages: 400,
      confidence_floor: 0.45,
    },
  },
  overrides: {},
  updated_at: null,
};

const ONBOARDING = {
  status: 'completed',
  steps: [],
  state: {
    models: { analysis: 'qwen2.5:7b', fast: 'qwen2.5:3b', embeddings: 'nomic' },
    runtime: { kind: 'ollama', base_url: 'http://127.0.0.1:11435' },
  },
};

const ANALYSES = {
  items: [
    {
      id: 'an_1',
      document_id: 'doc_1',
      status: 'succeeded',
      depth: 'balanced',
      jurisdiction: 'generic',
      risk_score: 72,
      risk_level: 'HIGH',
      error: null,
      created_at: '2026-12-10T10:00:00Z',
      started_at: null,
      completed_at: null,
    },
    {
      id: 'an_2',
      document_id: 'doc_2',
      status: 'running',
      depth: 'balanced',
      jurisdiction: 'generic',
      risk_score: null,
      risk_level: null,
      error: null,
      created_at: '2026-12-09T10:00:00Z',
      started_at: null,
      completed_at: null,
    },
  ],
  total: 2,
  limit: 10,
  offset: 0,
};

const DOCUMENTS = {
  items: [
    { id: 'doc_1', filename: 'nda-acme.pdf', mime: 'application/pdf' },
    { id: 'doc_2', filename: 'msa-globex.docx', mime: 'application/vnd' },
  ],
  total: 2,
  limit: 100,
  offset: 0,
};

async function stubApi(page: Page): Promise<void> {
  await page.route('**/api/v1/**', async (route) => {
    const url = route.request().url();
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
    if (url.includes('/documents')) return route.fulfill({ json: DOCUMENTS });
    if (url.includes('/analyses')) return route.fulfill({ json: ANALYSES });
    return route.fulfill({ json: {} });
  });
}

async function assertNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, 'page should not scroll horizontally').toBeLessThanOrEqual(1);
}

const ROUTES = ['/library', '/upload', '/settings', '/onboarding', '/dev/ui'];

for (const width of [360, 768, 1024, 1440]) {
  test.describe(`viewport ${width}px`, () => {
    test.use({ viewport: { width, height: 900 } });

    test(`renders without horizontal overflow at ${width}px`, async ({ page }) => {
      await stubApi(page);
      for (const route of ROUTES) {
        await page.goto(route);
        // Wait for the shell or page heading to render.
        await expect(page.locator('h1, #root main').first()).toBeVisible();
        await assertNoHorizontalOverflow(page);
      }
    });
  });
}

test.describe('collapsible sidebar', () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test('collapses to a rail and remembers the preference', async ({ page }) => {
    await stubApi(page);
    await page.goto('/library');
    const nav = page.locator('.app-shell__nav');
    const toggle = page.getByRole('button', { name: 'Collapse sidebar' });
    await expect(toggle).toBeVisible();
    const expandedWidth = (await nav.boundingBox())?.width ?? 0;

    await toggle.click();
    await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible();
    await page.waitForTimeout(450);
    const collapsedWidth = (await nav.boundingBox())?.width ?? 0;
    expect(collapsedWidth).toBeLessThan(100);
    expect(expandedWidth).toBeGreaterThan(200);
    await assertNoHorizontalOverflow(page);

    await page.reload();
    await expect(page.locator('.app-shell')).toHaveClass(/app-shell--collapsed/);
    await page.getByRole('button', { name: 'Expand sidebar' }).click();
    await expect(page.locator('.app-shell')).not.toHaveClass(/app-shell--collapsed/);
  });
});

test.describe('accessibility', () => {
  test('has no serious axe violations on the design-system page', async ({ page }) => {
    await stubApi(page);
    await page.goto('/dev/ui');
    await expect(page.locator('h1')).toBeVisible();
    await page.addScriptTag({ path: AXE_PATH });

    const violations = await page.evaluate(async () => {
      // @ts-expect-error injected by axe-core
      const results = await window.axe.run(document, {
        rules: { 'color-contrast': { enabled: true } },
      });
      return results.violations
        .filter(
          (violation: { impact?: string }) =>
            violation.impact === 'critical' || violation.impact === 'serious',
        )
        .map((violation: { id: string; impact?: string }) => ({
          id: violation.id,
          impact: violation.impact,
        }));
    });

    expect(violations).toEqual([]);
  });

  test('has no serious axe violations in dark mode', async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem('clauseai-theme', 'dark'));
    await stubApi(page);
    await page.goto('/library');
    await expect(page.getByText('nda-acme.pdf')).toBeVisible();
    await page.addScriptTag({ path: AXE_PATH });

    const violations = await page.evaluate(async () => {
      // @ts-expect-error injected by axe-core
      const results = await window.axe.run(document);
      return results.violations
        .filter(
          (violation: { impact?: string }) =>
            violation.impact === 'critical' || violation.impact === 'serious',
        )
        .map((violation: { id: string }) => violation.id);
    });

    expect(violations).toEqual([]);
  });

  test('has no serious axe violations on the library', async ({ page }) => {
    await stubApi(page);
    await page.goto('/library');
    await expect(page.getByText('nda-acme.pdf')).toBeVisible();
    await page.addScriptTag({ path: AXE_PATH });

    const violations = await page.evaluate(async () => {
      // @ts-expect-error injected by axe-core
      const results = await window.axe.run(document);
      return results.violations
        .filter(
          (violation: { impact?: string }) =>
            violation.impact === 'critical' || violation.impact === 'serious',
        )
        .map((violation: { id: string }) => violation.id);
    });

    expect(violations).toEqual([]);
  });

  test('shows a visible focus ring on keyboard focus', async ({ page }) => {
    await stubApi(page);
    await page.goto('/library');
    await page.locator('a.app-skip-link').focus();
    const outline = await page.evaluate(() => {
      const element = document.activeElement as HTMLElement;
      const style = getComputedStyle(element);
      return { style: style.outlineStyle, width: style.outlineWidth };
    });
    expect(outline.style).not.toBe('none');
    expect(parseFloat(outline.width)).toBeGreaterThan(0);
  });

  test('honours reduced motion', async ({ page }) => {
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await stubApi(page);
    await page.goto('/library');
    const duration = await page.evaluate(() => {
      const button = document.querySelector('.ui-btn') as HTMLElement | null;
      if (!button) return '0s';
      return getComputedStyle(button).transitionDuration;
    });
    // The reduced-motion rule clamps transitions to a near-zero duration.
    const seconds = parseFloat(duration);
    expect(seconds).toBeLessThanOrEqual(0.001);
  });
});
