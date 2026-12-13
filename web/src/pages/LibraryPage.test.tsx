// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { RouterProvider, createMemoryRouter } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import LibraryPage from './LibraryPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

interface Call {
  url: string;
  method: string;
}

function analysisPage() {
  return {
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
}

function documentPage() {
  return {
    items: [
      { id: 'doc_1', filename: 'nda-acme.pdf', mime: 'application/pdf' },
      { id: 'doc_2', filename: 'msa-globex.docx', mime: 'application/vnd' },
    ],
    total: 2,
    limit: 100,
    offset: 0,
  };
}

let calls: Call[] = [];

function installFetch(overrides: { onDelete?: () => Response } = {}) {
  calls = [];
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method ?? 'GET').toUpperCase();
    calls.push({ url, method });
    if (method === 'DELETE') {
      return overrides.onDelete?.() ?? new Response(null, { status: 204 });
    }
    if (url.includes('/analyses')) {
      return new Response(JSON.stringify(analysisPage()), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/documents')) {
      return new Response(JSON.stringify(documentPage()), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  });
  vi.stubGlobal('fetch', mock);
  return mock;
}

function render() {
  container = document.createElement('div');
  document.body.appendChild(container);
  const router = createMemoryRouter(
    [{ path: '/library', element: <LibraryPage /> }],
    { initialEntries: ['/library'] },
  );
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

async function waitFor(check: () => boolean, timeoutMs = 1500): Promise<void> {
  const start = Date.now();
  while (!check()) {
    if (Date.now() - start > timeoutMs) throw new Error('waitFor timed out');
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
    });
  }
}

beforeEach(() => {
  installFetch();
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('LibraryPage', () => {
  it('renders analysis rows with document names and risk level', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('nda-acme.pdf'));

    const text = el.textContent ?? '';
    expect(text).toContain('nda-acme.pdf');
    expect(text).toContain('msa-globex.docx');
    expect(text).toContain('72');
    expect(text).toContain('High');
    expect(text).toContain('Complete');
    expect(text).toContain('Running');
  });

  it('refetches with the status filter when it changes', async () => {
    const el = render();
    await waitFor(() => el.querySelectorAll('tbody tr').length === 2);

    const status = el.querySelector<HTMLSelectElement>('#library-status');
    expect(status).not.toBeNull();
    await act(async () => {
      if (status) {
        status.value = 'succeeded';
        status.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    await waitFor(() => calls.some((call) => call.url.includes('status=succeeded')));
  });

  it('requires confirmation before deleting', async () => {
    const el = render();
    await waitFor(() => el.querySelectorAll('tbody tr').length === 2);

    const deleteButtons = el.querySelectorAll<HTMLButtonElement>('.library-table__delete');
    expect(deleteButtons.length).toBe(2);
    await act(async () => {
      deleteButtons[0]?.click();
    });

    expect(document.querySelector('dialog')).not.toBeNull();

    const confirm = Array.from(
      document.querySelectorAll<HTMLButtonElement>('dialog button'),
    ).find((button) => button.textContent === 'Delete');
    expect(confirm).toBeTruthy();
    await act(async () => {
      confirm?.click();
    });

    await waitFor(() =>
      calls.some(
        (call) => call.method === 'DELETE' && call.url.includes('/documents/doc_1'),
      ),
    );
  });

  it('shows an empty state when there are no analyses', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === 'string' ? input : input.toString();
        if (url.includes('/analyses')) {
          return new Response(
            JSON.stringify({ items: [], total: 0, limit: 10, offset: 0 }),
            { status: 200, headers: { 'Content-Type': 'application/json' } },
          );
        }
        return new Response(JSON.stringify({ items: [], total: 0, limit: 100, offset: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }),
    );
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('No analyses yet'));
  });
});
