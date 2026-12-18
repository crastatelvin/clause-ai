// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import { AppProviders } from './AppProviders';
import { AppShell } from './AppShell';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function shellRoutes() {
  return [
    {
      path: '/',
      element: <AppShell />,
      children: [
        { index: true, element: <p>Library page</p> },
        { path: 'upload', element: <p>Upload page</p> },
        { path: 'settings', element: <p>Settings page</p> },
        { path: 'about', element: <p>About page</p> },
        { path: 'account', element: <p>Account page</p> },
        { path: 'compare', element: <p>Compare page</p> },
      ],
    },
  ];
}

function render(path = '/') {
  container = document.createElement('div');
  document.body.appendChild(container);
  const router = createMemoryRouter(shellRoutes(), { initialEntries: [path] });
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <RouterProvider router={router} />
      </AppProviders>,
    );
  });
  return container;
}

function press(key: string, options: KeyboardEventInit = {}) {
  act(() => {
    document.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, ...options }));
  });
}

function click(element: Element | null) {
  act(() => {
    (element as HTMLElement).click();
  });
}

const memoryStorage = new Map<string, string>();
const storageStub: Storage = {
  get length() {
    return memoryStorage.size;
  },
  clear: () => memoryStorage.clear(),
  getItem: (key) => memoryStorage.get(key) ?? null,
  key: (index) => Array.from(memoryStorage.keys())[index] ?? null,
  removeItem: (key) => {
    memoryStorage.delete(key);
  },
  setItem: (key, value) => {
    memoryStorage.set(key, value);
  },
};

beforeEach(() => {
  memoryStorage.clear();
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: storageStub,
  });
  // The topbar readiness query must not hit the network in a unit test.
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: 'ready', version: 'test', checks: {} }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    ),
  );
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('AppShell', () => {
  it('renders primary navigation with an active page', () => {
    const el = render('/upload');
    const nav = el.querySelector('nav[aria-label="Primary"]');
    expect(nav).not.toBeNull();
    const active = nav?.querySelector('a[aria-current="page"]');
    expect(active?.textContent).toContain('New analysis');
  });

  it('toggles the mobile drawer from the menu button', () => {
    const el = render();
    const toggle = el.querySelector('button.app-topbar__menu');
    expect(toggle?.getAttribute('aria-expanded')).toBe('false');
    click(toggle);
    expect(toggle?.getAttribute('aria-expanded')).toBe('true');
    expect(el.querySelector('.app-shell__nav.is-open')).not.toBeNull();
  });

  it('collapses the desktop sidebar and remembers the preference', () => {
    const el = render();
    const shell = el.querySelector('.app-shell');
    const toggle = el.querySelector('button.app-sidebar__collapse');
    expect(shell?.classList.contains('app-shell--collapsed')).toBe(false);
    expect(toggle?.getAttribute('aria-expanded')).toBe('true');

    click(toggle);
    expect(shell?.classList.contains('app-shell--collapsed')).toBe(true);
    expect(toggle?.getAttribute('aria-expanded')).toBe('false');
    expect(toggle?.getAttribute('aria-label')).toBe('Expand sidebar');
    expect(window.localStorage.getItem('clauseai:sidebar-collapsed')).toBe('true');
  });

  it('starts collapsed when the stored preference is set', () => {
    window.localStorage.setItem('clauseai:sidebar-collapsed', 'true');
    const el = render();
    expect(el.querySelector('.app-shell')?.classList.contains('app-shell--collapsed')).toBe(true);
    expect(el.querySelector('button.app-sidebar__collapse')?.getAttribute('aria-label')).toBe(
      'Expand sidebar',
    );
  });

  it('opens the command palette with Ctrl+K and closes on Escape', () => {
    const el = render();
    expect(el.querySelector('dialog')).toBeNull();

    press('k', { ctrlKey: true });
    const dialog = document.querySelector('dialog');
    expect(dialog).not.toBeNull();
    expect(dialog?.querySelector('input')?.getAttribute('type')).toBe('search');

    press('Escape');
    expect(document.querySelector('dialog')).toBeNull();
  });

  it('exposes a skip link to the main content', () => {
    const el = render();
    const skip = el.querySelector('a.app-skip-link');
    expect(skip?.getAttribute('href')).toBe('#main-content');
    expect(el.querySelector('main#main-content')).not.toBeNull();
  });
});
