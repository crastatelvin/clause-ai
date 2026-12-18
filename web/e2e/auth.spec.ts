import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

const AXE_PATH = path.join(process.cwd(), 'node_modules/axe-core/axe.min.js');

const USER = {
  id: 'u_1',
  username: 'ana',
  email: 'ana@example.test',
  display_name: 'Ana',
  role: 'admin',
  status: 'active',
  must_change_password: false,
  created_at: '2026-01-01T00:00:00Z',
};

const ME = {
  user: USER,
  session_id: 's_1',
  token_id: null,
  scopes: [],
  is_admin: true,
};

const SETTINGS = { settings: { app: { name: 'ClauseAI' } }, overrides: {}, updated_at: null };

interface AuthState {
  bootstrap: boolean;
  user: boolean;
  login: 'ok' | 'bad' | 'lockout';
}

/**
 * A stateful fake API: sign-in flips `user`, which the session probe reads on
 * the next request, and a lockout answer carries a retry_after the UI counts.
 */
async function stubApi(page: Page, options: Partial<AuthState> = {}): Promise<AuthState> {
  const state: AuthState = {
    bootstrap: false,
    user: false,
    login: 'ok',
    ...options,
  };

  const json = (body: unknown, status = 200) => ({
    status,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = request.url();
    const method = request.method();

    if (url.includes('/auth/bootstrap-status')) {
      return route.fulfill(json({ required: state.bootstrap }));
    }
    if (url.includes('/auth/me')) {
      return state.user ? route.fulfill(json(ME)) : route.fulfill(json({ error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }, 401));
    }
    if (url.includes('/auth/csrf')) {
      return route.fulfill(json({ csrf_token: 'csrf-token' }));
    }
    if (url.includes('/auth/login') && method === 'POST') {
      if (state.login === 'lockout') {
        return route.fulfill(
          json(
            {
              error: {
                code: 'AUTH_RATE_LIMITED',
                message: 'Too many sign-in attempts; try again later.',
                details: { retry_after: 5 },
              },
            },
            429,
          ),
        );
      }
      if (state.login === 'bad') {
        return route.fulfill(
          json({ error: { code: 'AUTH_INVALID_CREDENTIALS', message: 'Invalid credentials.' } }, 401),
        );
      }
      state.user = true;
      return route.fulfill(
        json({
          user: USER,
          csrf_token: 'csrf-token',
          session_id: 's_1',
          expires_at: '2026-12-31T00:00:00Z',
        }),
      );
    }
    if (url.includes('/auth/logout') && method === 'POST') {
      state.user = false;
      return route.fulfill({ status: 204 });
    }
    if (url.includes('/auth/register') && method === 'POST') {
      state.user = false;
      // The first account clears bootstrap mode on the next status probe.
      state.bootstrap = false;
      return route.fulfill(
        json({ user: USER, recovery_codes: ['AAAA-BBBB', 'CCCC-DDDD'] }, 201),
      );
    }
    if (url.includes('/settings')) {
      return state.user
        ? route.fulfill(json(SETTINGS))
        : route.fulfill(json({ error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }, 401));
    }
    if (url.includes('/onboarding/status')) {
      return route.fulfill(json({ status: 'completed', steps: [], state: {} }));
    }
    if (url.includes('/readyz')) {
      return route.fulfill(json({ status: 'ready', version: 'test', checks: {} }));
    }
    return route.fulfill(json({ items: [], total: 0 }));
  });

  return state;
}

async function axeViolations(page: Page): Promise<string[]> {
  await page.addScriptTag({ path: AXE_PATH });
  return page.evaluate(async () => {
    // @ts-expect-error injected by axe-core
    const results = await window.axe.run(document);
    return results.violations
      .filter(
        (violation: { impact?: string }) =>
          violation.impact === 'critical' || violation.impact === 'serious',
      )
      .map(
        (violation: { id: string; nodes: Array<{ target: string[]; failureSummary?: string }> }) =>
          `${violation.id} ${violation.nodes.map((node) => node.target.join(' ')).join(' | ')}`,
      );
  });
}

test('an anonymous visit lands on login with a return path', async ({ page }) => {
  await stubApi(page);
  await page.goto('/analysis/an_1/findings');
  await expect(page).toHaveURL(/\/login\?next=%2Fanalysis%2Fan_1%2Ffindings/);
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
});

test('a fresh install redirects to first run and creates the admin', async ({ page }) => {
  await stubApi(page, { bootstrap: true });
  await page.goto('/library');
  await expect(page).toHaveURL(/\/first-run$/);
  await expect(page.getByRole('heading', { name: 'Create the first administrator' })).toBeVisible();

  await page.locator('#first-username').fill('admin');
  await page.locator('#first-token').fill('bootstrap-token');
  await page.locator('input[name="password"]').fill('Correct-Horse-9-Battery');
  await page.locator('#first-confirm').fill('Correct-Horse-9-Battery');
  await page.locator('input[type="checkbox"]').check();
  await page.getByRole('button', { name: 'Create administrator' }).click();

  await expect(page.getByText('AAAA-BBBB')).toBeVisible();
  const continueButton = page.getByRole('button', { name: 'Continue to sign in' });
  await expect(continueButton).toBeDisabled();
  await page.locator('input[type="checkbox"]').check();
  await page.getByRole('link', { name: 'Continue to sign in' }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test('a wrong password shows an inline, announced error', async ({ page }) => {
  await stubApi(page, { login: 'bad' });
  await page.goto('/login');
  await page.locator('#login-identifier').fill('ana');
  await page.locator('input[name="password"]').fill('wrong-password');
  await page.getByRole('button', { name: 'Sign in' }).click();

  const alert = page.getByRole('alert');
  await expect(alert).toContainText('Incorrect username or password.');
  await expect(alert).toBeVisible();
});

test('a lockout disables the form and counts down', async ({ page }) => {
  await stubApi(page, { login: 'lockout' });
  await page.goto('/login');
  await page.locator('#login-identifier').fill('ana');
  await page.locator('input[name="password"]').fill('wrong-password');
  await page.getByRole('button', { name: 'Sign in' }).click();

  await expect(page.locator('.auth-field__hint[role="status"]')).toContainText(/Try again in 0:0\d/);
  const submit = page.locator('button[type="submit"]');
  await expect(submit).toBeDisabled();
  await expect(submit).toContainText(/Try again in 0:0\d/);
});

test('sign in works with the keyboard and returns to next', async ({ page }) => {
  await stubApi(page);
  await page.goto('/login?next=%2Flibrary');
  await page.locator('#login-identifier').fill('ana');
  await page.locator('input[name="password"]').fill('Correct-Horse-9-Battery');
  await page.locator('input[name="password"]').press('Enter');
  await expect(page).toHaveURL(/\/library$/);
  await expect(page.getByRole('heading', { name: 'Analyses' })).toBeVisible();
});

test('login and first-run pass axe with no serious issues', async ({ page }) => {
  await stubApi(page);
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
  expect(await axeViolations(page)).toEqual([]);

  await stubApi(page, { bootstrap: true });
  await page.goto('/first-run');
  await expect(page.getByRole('heading', { name: 'Create the first administrator' })).toBeVisible();
  expect(await axeViolations(page)).toEqual([]);
});


test('sidebar sign out ends the session and returns to login', async ({ page }) => {
  await stubApi(page);
  await page.goto('/login?next=%2Flibrary');
  await page.locator('#login-identifier').fill('ana');
  await page.locator('input[name="password"]').fill('Correct-Horse-9-Battery');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/library$/);
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();

  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
});
