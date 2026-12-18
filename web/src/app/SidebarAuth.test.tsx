// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom';
import { AppProviders } from './AppProviders';
import { CommandPalette } from './CommandPalette';
import { Sidebar } from './Sidebar';
import { AuthProvider } from '../features/auth/AuthProvider';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ path: string; method: string }> = [];

const ME = {
  user: {
    id: 'u_1',
    username: 'ana',
    email: 'ana@example.test',
    display_name: 'Ana Counsel',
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

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function installFetch(initial = true) {
  calls = [];
  let authenticated = initial;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const raw = typeof input === 'string' ? input : input.toString();
      const path = new URL(raw, 'http://localhost').pathname.replace(/^\/api\/v1/, '');
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ path, method });
      if (path === '/auth/logout' && method === 'POST') {
        authenticated = false;
        return new Response(null, { status: 204 });
      }
      if (path === '/auth/me') {
        return authenticated
          ? json(ME)
          : json({ error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }, 401);
      }
      if (path === '/auth/bootstrap-status') return json({ required: false });
      if (path === '/settings') {
        return authenticated
          ? json({ settings: {}, overrides: {}, updated_at: null })
          : json({ error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }, 401);
      }
      if (path === '/auth/csrf') return json({ csrf_token: 'csrf-token' });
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
        <MemoryRouter initialEntries={['/library']}>
          <Routes>
            <Route element={<AuthProvider><Outlet /></AuthProvider>}>
              <Route
                path="/library"
                element={
                  <>
                    <Sidebar />
                    <CommandPalette open={false} onClose={() => undefined} />
                  </>
                }
              />
              <Route path="/login" element={<p>login page</p>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </AppProviders>,
    );
  });
  return container;
}

async function waitFor(check: () => boolean, timeoutMs = 1500): Promise<void> {
  const start = Date.now();
  while (!check()) {
    if (Date.now() - start > timeoutMs) throw new Error('waitFor timed out');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
    });
  }
}

beforeEach(() => installFetch());

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Sidebar authentication controls', () => {
  it('shows the signed-in user and signs out from the sidebar', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('Ana Counsel'));
    expect(el.textContent).toContain('Administrator');
    const logout = el.querySelector<HTMLButtonElement>('button.app-sidebar__logout');
    expect(logout?.getAttribute('aria-label')).toBe('Sign out');

    await act(async () => {
      logout?.click();
    });
    await waitFor(() => (el.textContent ?? '').includes('login page'));
    expect(calls.some((call) => call.path === '/auth/logout' && call.method === 'POST')).toBe(true);
  });

  it('omits the account block when no account is signed in', async () => {
    installFetch(false);
    const el = render();
    await waitFor(() => el.querySelector('nav[aria-label="Primary"]') !== null);
    expect(el.querySelector('.app-sidebar__account')).toBeNull();
    expect(el.textContent).not.toContain('Sign out');
  });
});
