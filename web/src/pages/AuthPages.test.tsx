// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, type ReactElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import { AuthProvider } from '../features/auth/AuthProvider';
import LoginPage from './LoginPage';
import FirstRunPage from './FirstRunPage';
import RegisterPage from './RegisterPage';
import ForgotPasswordPage from './ForgotPasswordPage';
import ResetPasswordPage from './ResetPasswordPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ path: string; method: string; body: unknown }> = [];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function error(status: number, code: string, message: string, details?: unknown): Response {
  return json({ error: { code, message, details } }, status);
}

const ME = {
  user: {
    id: 'u_1',
    username: 'ana',
    email: 'ana@example.test',
    display_name: 'Ana',
    role: 'admin',
    status: 'active',
    must_change_password: false,
    created_at: '2026-01-01T00:00:00Z',
  },
  session_id: 's_1',
  token_id: null,
  scopes: [],
  is_admin: true,
};

function installFetch(overrides: Record<string, () => Response> = {}) {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === 'string' ? input : input.toString();
      const path = new URL(raw, 'http://localhost').pathname.replace(/^\/api\/v1/, '');
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({
        path,
        method,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      });
      const override = overrides[path];
      if (override) return override();
      if (path === '/auth/me') return error(401, 'AUTH_REQUIRED', 'Authentication required.');
      if (path === '/auth/bootstrap-status') return json({ required: false });
      if (path === '/settings') return json({});
      if (path === '/auth/csrf') return json({ csrf_token: 'csrf' });
      return json({});
    }),
  );
}

function render(element: ReactElement, path = '/login') {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route element={<AuthProvider><Outletish /></AuthProvider>}>
              <Route path="/login" element={element} />
              <Route path="/first-run" element={element} />
              <Route path="/register" element={element} />
              <Route path="/forgot-password" element={element} />
              <Route path="/reset-password" element={element} />
              <Route path="/library" element={<p>library reached</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AppProviders>,
    );
  });
  return container;
}

// A passthrough so both pages can render as route elements.
function Outletish() {
  return <Outlet />;
}

async function settle() {
  for (let i = 0; i < 20; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 5));
    });
  }
}

function input(selector: string): HTMLInputElement {
  const element = container?.querySelector<HTMLInputElement>(selector);
  if (!element) throw new Error(`missing ${selector}`);
  return element;
}

async function type(selector: string, value: string) {
  const element = input(selector);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      'value',
    )?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

async function click(selector: string) {
  const element = container?.querySelector<HTMLElement>(selector);
  if (!element) throw new Error(`missing ${selector}`);
  await act(async () => {
    element.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function submit() {
  const form = container?.querySelector('form');
  if (!form) throw new Error('missing form');
  await act(async () => {
    form.requestSubmit();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined);
});

afterEach(() => {
  act(() => {
    root?.unmount();
  });
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  root = null;
  container?.remove();
  container = null;
  document.cookie = 'clause_csrf=; Max-Age=0; path=/';
});

describe('LoginPage', () => {
  it('shows an inline error for a rejected password', async () => {
    installFetch({
      '/auth/login': () => error(401, 'AUTH_REQUIRED', 'Incorrect username or password.'),
    });
    render(<LoginPage />);
    await settle();
    await type('#login-identifier', 'ana');
    await type('input[name="password"]', 'wrong-password');
    await submit();
    await settle();
    expect(container?.textContent).toContain('Incorrect username or password.');
    expect(container?.textContent).not.toContain('library reached');
  });

  it('locks the form while a rate-limit countdown runs', async () => {
    installFetch({
      '/auth/login': () =>
        error(429, 'AUTH_RATE_LIMITED', 'Too many attempts.', { retry_after: 90 }),
    });
    render(<LoginPage />);
    await settle();
    await type('#login-identifier', 'ana');
    await type('input[name="password"]', 'wrong-password');
    await submit();
    await settle();
    const button = container?.querySelector<HTMLButtonElement>('button[type="submit"]');
    expect(container?.textContent).toContain('Try again in 1:30');
    expect(button?.disabled).toBe(true);
  });

  it('returns to the next destination after a successful sign-in', async () => {
    installFetch({
      '/auth/login': () =>
        json({
          user: ME.user,
          csrf_token: 'csrf',
          session_id: 's_1',
          expires_at: '2026-12-31T00:00:00Z',
        }),
      '/auth/me': () => json(ME),
    });
    render(<LoginPage />, '/login?next=%2Flibrary');
    await settle();
    await type('#login-identifier', 'ana');
    await type('input[name="password"]', 'correct horse battery staple');
    await submit();
    await settle();
    expect(container?.textContent).toContain('library reached');
  });
});

describe('FirstRunPage', () => {
  const bootstrapRequired = () => json({ required: true });

  function renderFirstRun(overrides: Record<string, () => Response> = {}) {
    installFetch({ '/auth/bootstrap-status': bootstrapRequired, ...overrides });
    return render(<FirstRunPage />, '/first-run');
  }

  it('rejects a password shorter than the policy minimum without a request', async () => {
    renderFirstRun();
    await settle();
    await type('#first-username', 'admin');
    await type('#first-token', 'token');
    await type('input[name="password"]', 'short');
    await type('#first-confirm', 'short');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    expect(container?.textContent).toContain('at least 12 characters');
    expect(calls.some((call) => call.path === '/auth/register')).toBe(false);
  });

  it('shows recovery codes once the first administrator exists', async () => {
    renderFirstRun({
      '/auth/register': () =>
        json(
          {
            user: { ...ME.user, username: 'admin' },
            recovery_codes: ['AAAA-BBBB', 'CCCC-DDDD'],
          },
          201,
        ),
    });
    await settle();
    await type('#first-username', 'admin');
    await type('#first-token', 'token-123');
    await type('input[name="password"]', 'correct horse battery staple');
    await type('#first-confirm', 'correct horse battery staple');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    expect(container?.textContent).toContain('AAAA-BBBB');
    expect(container?.textContent).toContain('Download codes');
  });

  it('reports a bootstrap-token rejection inline', async () => {
    renderFirstRun({
      '/auth/register': () =>
        error(403, 'BOOTSTRAP_TOKEN_INVALID', 'Bootstrap token is invalid.'),
    });
    await settle();
    await type('#first-username', 'admin');
    await type('#first-token', 'wrong');
    await type('input[name="password"]', 'correct horse battery staple');
    await type('#first-confirm', 'correct horse battery staple');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    expect(container?.textContent).toContain('Bootstrap token is invalid.');
  });
});

describe('RegisterPage', () => {
  function renderRegister(path = '/register') {
    installFetch();
    return render(<RegisterPage />, path);
  }

  it('prefills the invite code from the URL', async () => {
    renderRegister('/register?invite=INV-2026-ABC');
    await settle();
    expect(input('#register-invite').value).toBe('INV-2026-ABC');
  });

  it('blocks a weak password before calling the API', async () => {
    renderRegister();
    await settle();
    await type('#register-username', 'analyst');
    await type('input[name="password"]', 'short');
    await type('#register-confirm', 'short');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    expect(container?.textContent).toContain('stronger password');
    expect(calls.some((call) => call.path === '/auth/register')).toBe(false);
  });

  it('requires an acknowledgement before leaving the recovery codes', async () => {
    installFetch({
      '/auth/register': () =>
        json(
          {
            user: { ...ME.user, username: 'analyst' },
            recovery_codes: ['CODE-1111', 'CODE-2222'],
          },
          201,
        ),
    });
    render(<RegisterPage />, '/register?invite=INV-1');
    await settle();
    await type('#register-username', 'analyst');
    await type('input[name="password"]', 'Correct-Horse-9-Battery');
    await type('#register-confirm', 'Correct-Horse-9-Battery');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    expect(container?.textContent).toContain('CODE-1111');
    const continueButton = container?.querySelector<HTMLButtonElement>(
      'button.auth-submit:not([type="submit"])',
    );
    expect(continueButton?.disabled).toBe(true);
    const acknowledgement = container?.querySelectorAll<HTMLInputElement>(
      'input[type="checkbox"]',
    );
    const last = acknowledgement?.[acknowledgement.length - 1];
    expect(last).toBeTruthy();
    await act(async () => {
      last?.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(container?.textContent).toContain('Continue to sign in');
    expect(container?.querySelector('a.btn-primary')?.getAttribute('href')).toBe('/login');
  });

  it('downloads the recovery codes as a text file', async () => {
    const createObjectURL = vi.fn(() => 'blob:codes');
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, 'createObjectURL', {
      value: createObjectURL,
      configurable: true,
      writable: true,
    });
    Object.defineProperty(URL, 'revokeObjectURL', {
      value: revokeObjectURL,
      configurable: true,
      writable: true,
    });
    const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    installFetch({
      '/auth/register': () =>
        json(
          {
            user: { ...ME.user, username: 'analyst' },
            recovery_codes: ['CODE-1111'],
          },
          201,
        ),
    });
    render(<RegisterPage />, '/register?invite=INV-1');
    await settle();
    await type('#register-username', 'analyst');
    await type('input[name="password"]', 'Correct-Horse-9-Battery');
    await type('#register-confirm', 'Correct-Horse-9-Battery');
    await click('input[type="checkbox"]');
    await submit();
    await settle();
    const download = Array.from(
      container?.querySelectorAll<HTMLButtonElement>('button') ?? [],
    ).find((button) => button.textContent === 'Download codes');
    expect(download).toBeTruthy();
    await act(async () => {
      download?.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(createObjectURL).toHaveBeenCalledOnce();
    expect(anchorClick).toHaveBeenCalled();
    delete (URL as unknown as Record<string, unknown>).createObjectURL;
    delete (URL as unknown as Record<string, unknown>).revokeObjectURL;
  });
});

describe('ForgotPasswordPage', () => {
  it('shows the same generic reply for any identifier', async () => {
    installFetch({
      '/auth/password/forgot': () =>
        json({ message: 'If the account exists and has unused recovery codes...' }),
    });
    render(<ForgotPasswordPage />, '/forgot-password');
    await settle();
    await type('#forgot-identifier', 'nobody@example.test');
    await submit();
    await settle();
    expect(container?.textContent).toContain('If that account exists');
    expect(container?.textContent).not.toContain('does not exist');
  });
});

describe('ResetPasswordPage', () => {
  it('reports an invalid code without revealing the account', async () => {
    installFetch({
      '/auth/password/reset': () =>
        error(401, 'AUTH_RECOVERY_CODE_INVALID', 'Invalid code or account.'),
    });
    render(<ResetPasswordPage />, '/reset-password?identifier=ana');
    await settle();
    expect(input('#reset-identifier').value).toBe('ana');
    await type('#reset-code', 'BAD-CODE');
    await type('input[name="password"]', 'Correct-Horse-9-Battery');
    await type('#reset-confirm', 'Correct-Horse-9-Battery');
    await submit();
    await settle();
    expect(container?.textContent).toContain('Invalid code or account.');
  });

  it('shows the success state and a link back to sign in', async () => {
    installFetch({
      '/auth/password/reset': () => new Response(null, { status: 204 }),
    });
    render(<ResetPasswordPage />, '/reset-password');
    await settle();
    await type('#reset-identifier', 'ana');
    await type('#reset-code', 'GOOD-CODE');
    await type('input[name="password"]', 'Correct-Horse-9-Battery');
    await type('#reset-confirm', 'Correct-Horse-9-Battery');
    await submit();
    await settle();
    expect(container?.textContent).toContain('Password changed');
    expect(container?.querySelector('a.btn-primary')?.getAttribute('href')).toBe('/login');
  });

  it('blocks a mismatched confirmation before calling the API', async () => {
    installFetch();
    render(<ResetPasswordPage />, '/reset-password');
    await settle();
    await type('#reset-identifier', 'ana');
    await type('#reset-code', 'GOOD-CODE');
    await type('input[name="password"]', 'Correct-Horse-9-Battery');
    await type('#reset-confirm', 'Different-Horse-9-Battery');
    await submit();
    await settle();
    expect(container?.textContent).toContain('do not match');
    expect(calls.some((call) => call.path === '/auth/password/reset')).toBe(false);
  });
});
