// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import { AppProviders } from './AppProviders';
import { routes } from './routes';

/**
 * Client-render each route into a jsdom document. This exercises the same code
 * path the browser uses (unlike server rendering, which warns on layout
 * effects) and fails if any route throws or logs a console error.
 */

declare global {
  // React only emits act warnings when this is set for the test environment.
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function renderAt(path: string): string {
  container = document.createElement('div');
  document.body.appendChild(container);
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <RouterProvider router={router} />
      </AppProviders>,
    );
  });
  return container.innerHTML;
}

beforeEach(() => {
  // Product routes render the shell, whose readiness query must not touch the
  // network during tests.
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      const path = new URL(url, 'http://localhost').pathname;
      const json = (status: number, body: unknown) =>
        new Response(JSON.stringify(body), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      // A loopback install with no account: the session probe fails and the
      // settings probe succeeds, which is what lets product pages render.
      if (path.endsWith('/auth/me')) {
        return Promise.resolve(
          json(401, { error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }),
        );
      }
      if (path.endsWith('/auth/bootstrap-status')) {
        return Promise.resolve(json(200, { required: false }));
      }
      if (path.endsWith('/settings')) return Promise.resolve(json(200, {}));
      return Promise.resolve(json(200, { status: 'ready', version: 'test', checks: {} }));
    }),
  );
});

afterEach(() => {
  act(() => {
    root?.unmount();
  });
  vi.unstubAllGlobals();
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('routes', () => {
  const paths = [
    '/',
    '/library',
    '/upload',
    '/analysis/an_123/overview',
    '/analysis/an_123/findings',
    '/compare',
    '/account',
    '/settings',
    '/onboarding',
    '/first-run',
    '/login',
    '/register',
    '/forgot-password',
    '/reset-password',
    '/about',
  ];

  it.each(paths)('renders %s without a console error', (path) => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const html = renderAt(path);
    expect(html.length).toBeGreaterThan(0);
    expect(spy).not.toHaveBeenCalled();
  });

  it('shows the not-found page for an unknown route', () => {
    const html = renderAt('/definitely-not-a-route');
    expect(html).toContain('Page not found');
  });
});
