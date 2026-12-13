// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import { AuthProvider } from '../features/auth/AuthProvider';
import AccountPage from './AccountPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ path: string; method: string; body: unknown }> = [];

function json(body: unknown, status = 200): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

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

const SESSIONS = {
  items: [
    {
      id: 's_1',
      ip: '127.0.0.1',
      user_agent: 'Firefox on Linux',
      created_at: '2026-12-01T09:00:00Z',
      last_seen_at: '2026-12-10T09:00:00Z',
      expires_at: '2026-12-31T09:00:00Z',
      current: true,
    },
    {
      id: 's_2',
      ip: '127.0.0.1',
      user_agent: 'Safari on macOS',
      created_at: '2026-12-02T09:00:00Z',
      last_seen_at: '2026-12-09T09:00:00Z',
      expires_at: '2026-12-31T09:00:00Z',
      current: false,
    },
  ],
};

function installFetch(overrides: Record<string, (method: string) => Response> = {}) {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === 'string' ? input : input.toString();
      const path = new URL(raw, 'http://localhost').pathname.replace(/^\/api\/v1/, '');
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const override = overrides[path];
      if (override) return override(method);
      if (path === '/auth/me' && method === 'GET') return json(ME);
      if (path === '/auth/bootstrap-status') return json({ required: false });
      if (path === '/settings') return json({});
      if (path === '/auth/sessions') return json(SESSIONS);
      if (path === '/auth/recovery-codes') return json({ total: 10, remaining: 8 });
      if (path === '/auth/tokens') return json({ items: [] });
      return json({});
    }),
  );
}

function render() {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <MemoryRouter initialEntries={['/account']}>
          <Routes>
            <Route
              element={
                <AuthProvider>
                  <Outlet />
                </AuthProvider>
              }
            >
              <Route path="/account" element={<AccountPage />} />
              <Route path="/login" element={<p>login reached</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AppProviders>,
    );
  });
  return container;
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
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

async function clickText(text: string) {
  const button = Array.from(container?.querySelectorAll<HTMLButtonElement>('button') ?? []).find(
    (element) => element.textContent?.trim() === text,
  );
  if (!button) throw new Error(`missing button ${text}`);
  await act(async () => {
    button.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function submitForm(form: HTMLFormElement | null | undefined) {
  if (!form) throw new Error('missing form');
  await act(async () => {
    form.requestSubmit();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function submit() {
  await submitForm(container?.querySelector('form'));
}

function formWith(selector: string): HTMLFormElement | undefined {
  return Array.from(container?.querySelectorAll<HTMLFormElement>('form') ?? []).find((form) =>
    form.querySelector(selector),
  );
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
});

describe('AccountPage', () => {
  it('renders the profile, sessions, and recovery status', async () => {
    installFetch();
    render();
    await settle();
    const text = container?.textContent ?? '';
    expect(text).toContain('Ana');
    expect(text).toContain('This device');
    expect(text).toContain('Safari on macOS');
    expect(text).toContain('8 of 10 codes unused');
  });

  it('saves the profile through the API', async () => {
    installFetch();
    render();
    await settle();
    await type('#account-display', 'Ana Maria');
    await submit();
    await settle();
    const patch = calls.find((call) => call.path === '/auth/me' && call.method === 'PATCH');
    expect(patch?.body).toMatchObject({ display_name: 'Ana Maria' });
  });

  it('changes the password and reports other sessions signed out', async () => {
    installFetch({
      '/auth/password': () => new Response(null, { status: 204 }),
    });
    render();
    await settle();
    await type('input[name="current_password"]', 'old-password');
    await type('input[name="new_password"]', 'Correct-Horse-9-Battery');
    await type('input[name="confirm_password"]', 'Correct-Horse-9-Battery');
    await submitForm(formWith('input[name="current_password"]'));
    await settle();
    expect(
      calls.some((call) => call.path === '/auth/password' && call.method === 'POST'),
    ).toBe(true);
    expect(document.body.textContent).toContain('Other sessions were signed out');
  });

  it('shows a new API token once and clears it on Done', async () => {
    installFetch({
      '/auth/tokens': (method) =>
        method === 'POST'
          ? json(
              {
                id: 't_1',
                name: 'laptop-cli',
                scopes: ['read'],
                token: 'clause_tok_secret',
                last_used_at: null,
                expires_at: null,
                created_at: '2026-12-10T09:00:00Z',
              },
              201,
            )
          : json({ items: [] }),
    });
    render();
    await settle();
    await type('#token-name', 'laptop-cli');
    const forms = container?.querySelectorAll('form') ?? [];
    const tokenForm = Array.from(forms).find((form) => form.querySelector('#token-name'));
    expect(tokenForm).toBeTruthy();
    await act(async () => {
      tokenForm?.requestSubmit();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await settle();
    expect(container?.textContent).toContain('clause_tok_secret');
    await clickText('Done');
    expect(container?.textContent).not.toContain('clause_tok_secret');
  });

  it('requires the exact username before enabling deletion', async () => {
    installFetch();
    render();
    await settle();
    await clickText('Delete account…');
    await type('input[name="delete_password"]', 'secret');
    await type('#delete-confirm', 'wrong');
    const deleteButton = Array.from(
      container?.querySelectorAll<HTMLButtonElement>('button') ?? [],
    ).find((button) => button.textContent?.includes('Delete this account'));
    expect(deleteButton?.disabled).toBe(true);
    await type('#delete-confirm', 'ana');
    expect(deleteButton?.disabled).toBe(false);
  });
});
