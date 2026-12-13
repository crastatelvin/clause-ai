// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { AppProviders } from '../../app/AppProviders';
import { RedirectIfAuthed, RequireAuth } from '../../app/guards';
import { AuthProvider } from './AuthProvider';
import { loginPathFor, safeNext } from './safeNext';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

type Handler = () => Response;

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function error(status: number, code: string): Response {
  return json(status, { error: { code, message: code } });
}

function pathOf(input: RequestInfo | URL): string {
  const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
  return new URL(raw, 'http://localhost').pathname.replace(/^\/api\/v1/, '');
}

function stubApi(handlers: Record<string, Handler>) {
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const handler = handlers[pathOf(input)];
      return Promise.resolve(handler ? handler() : json(200, {}));
    }),
  );
}

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="location">{`${location.pathname}${location.search}`}</div>;
}

/**
 * Exercise the guards with a plain memory router: they only render `<Navigate>`
 * and never need the data-router navigation that constructs a Request.
 */
async function renderGuarded(path: string) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route
              element={
                <AuthProvider>
                  <Outlet />
                </AuthProvider>
              }
            >
              <Route element={<RequireAuth />}>
                <Route path="/library" element={<div>library page</div>} />
                <Route path="/upload" element={<div>upload page</div>} />
                <Route path="/analysis/:id/:tab" element={<div>analysis page</div>} />
              </Route>
              <Route element={<RedirectIfAuthed />}>
                <Route path="/login" element={<div>login page</div>} />
              </Route>
              <Route path="/first-run" element={<div>first run</div>} />
            </Route>
          </Routes>
          <LocationProbe />
        </MemoryRouter>
      </AppProviders>,
    );
  });
  for (let i = 0; i < 30; i += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  }
  return container.textContent ?? '';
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

describe('safeNext', () => {
  it.each([
    ['/analysis/an_1/findings', '/analysis/an_1/findings'],
    ['/library?tab=all', '/library?tab=all'],
    [null, '/library'],
    ['', '/library'],
    ['https://evil.example/x', '/library'],
    ['//evil.example/x', '/library'],
    ['/\\evil.example', '/library'],
    ['javascript:alert(1)', '/library'],
  ])('maps %s to %s', (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });

  it('builds a login path with an encoded return destination', () => {
    expect(loginPathFor({ pathname: '/analysis/an_1', search: '?tab=chat' })).toBe(
      `/login?next=${encodeURIComponent('/analysis/an_1?tab=chat')}`,
    );
    expect(loginPathFor({ pathname: '/', search: '' })).toBe('/login');
    expect(loginPathFor({ pathname: '/login', search: '' })).toBe('/login');
  });
});

const signedIn = () =>
  json(200, {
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
  });

describe('auth guards', () => {
  it('redirects an anonymous caller to login with the original path', async () => {
    stubApi({
      '/auth/me': () => error(401, 'AUTH_REQUIRED'),
      '/auth/bootstrap-status': () => json(200, { required: false }),
      '/settings': () => error(401, 'AUTH_REQUIRED'),
    });
    const text = await renderGuarded('/analysis/an_1/findings');
    expect(text).toContain('/login?next=%2Fanalysis%2Fan_1%2Ffindings');
  });

  it('sends a fresh install to first-run when no account exists', async () => {
    stubApi({
      '/auth/me': () => error(401, 'AUTH_REQUIRED'),
      '/auth/bootstrap-status': () => json(200, { required: true }),
    });
    const text = await renderGuarded('/library');
    expect(text).toContain('first run');
  });

  it('lets a loopback install through without an account', async () => {
    stubApi({
      '/auth/me': () => error(401, 'AUTH_REQUIRED'),
      '/auth/bootstrap-status': () => json(200, { required: false }),
      '/settings': () => json(200, {}),
    });
    const text = await renderGuarded('/upload');
    expect(text).toContain('upload page');
  });

  it('returns a signed-in user to the safe next path from the login form', async () => {
    stubApi({
      '/auth/me': signedIn,
      '/auth/bootstrap-status': () => json(200, { required: false }),
    });
    const text = await renderGuarded('/login?next=%2Fanalysis%2Fan_9%2Fchat');
    expect(text).toContain('analysis page');
    expect(text).toContain('/analysis/an_9/chat');
  });

  it('ignores an off-site next destination after sign-in', async () => {
    stubApi({
      '/auth/me': signedIn,
      '/auth/bootstrap-status': () => json(200, { required: false }),
    });
    const text = await renderGuarded('/login?next=https%3A%2F%2Fevil.example');
    expect(text).toContain('library page');
  });
});
