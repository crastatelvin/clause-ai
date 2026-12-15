// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { AppProviders } from '../app/AppProviders';
import SettingsPage from './SettingsPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ url: string; method: string; body: unknown }> = [];

const STATIC_SETTINGS = {
  app: { name: 'ClauseAI', env: 'local', offline: true },
  analysis: {
    depth: 'balanced',
    language: 'en',
    max_document_pages: 400,
    confidence_floor: 0.45,
  },
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function installFetch() {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ url, method, body: init?.body });

      if (url.includes('/readyz')) {
        return json({
          status: 'ready',
          version: '2.0.0',
          checks: { database: { ok: true, detail: null } },
        });
      }
      if (url.includes('/onboarding/status')) {
        return json({
          status: 'complete',
          steps: [],
          state: {
            models: { analysis: 'qwen2.5:7b', fast: 'qwen2.5:3b', embeddings: 'nomic' },
            runtime: { kind: 'ollama', base_url: 'http://127.0.0.1:11435' },
          },
        });
      }
      if (url.includes('/settings')) {
        return json({ settings: STATIC_SETTINGS, overrides: {}, updated_at: null });
      }
      if (url.includes('/rules')) {
        return json({
          items: [
            {
              id: 'core',
              name: 'Core',
              version: '1',
              jurisdiction: 'generic',
              source: null,
              enabled: true,
              built_in: true,
              rule_count: 10,
              protection_count: 6,
            },
          ],
        });
      }
      if (url.includes('/data/backups')) {
        return json({ items: [], backup_dir: 'data/backups' });
      }
      if (url.includes('/data/delete-all')) {
        return json({
          rows_deleted: 12,
          files_removed: 3,
          onboarding_reset: true,
          confirmation: 'DELETE ALL DATA',
        });
      }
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
        <SettingsPage />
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

async function click(element: Element | null | undefined) {
  await act(async () => {
    (element as HTMLElement).click();
  });
}

function tab(el: HTMLElement, label: string): HTMLButtonElement | undefined {
  return Array.from(el.querySelectorAll<HTMLButtonElement>('[role="tab"]')).find(
    (button) => button.textContent === label,
  );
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

describe('SettingsPage', () => {
  it('tests the engine connection and shows readiness', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('version 2.0.0'));

    const before = calls.filter((call) => call.url.includes('/readyz')).length;
    const test = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Test connection'),
    );
    expect(test).toBeTruthy();
    await click(test);
    await waitFor(
      () => calls.filter((call) => call.url.includes('/readyz')).length > before,
    );
    expect(el.textContent).toContain('database');
  });

  it('saves analysis defaults', async () => {
    const el = render();
    await waitFor(() => tab(el, 'Defaults') !== undefined);
    await click(tab(el, 'Defaults'));
    await waitFor(() => (el.textContent ?? '').includes('Analysis defaults'));

    const depth = el.querySelector<HTMLSelectElement>('#settings-depth');
    expect(depth).not.toBeNull();
    await act(async () => {
      if (depth) {
        depth.value = 'fast';
        depth.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    const redact = el.querySelector<HTMLInputElement>('#settings-redact-pii');
    expect(redact).not.toBeNull();
    await act(async () => {
      redact?.click();
    });

    const save = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Save defaults'),
    );
    await click(save);
    await waitFor(() => calls.some((call) => call.method === 'PUT'));

    const put = calls.find((call) => call.method === 'PUT');
    const body = JSON.parse(String(put?.body));
    expect(body.analysis.depth).toBe('fast');
    expect(body.analysis.redact_pii).toBe(true);
  });

  it('requires the exact phrase before deleting all data', async () => {
    const el = render();
    await waitFor(() => tab(el, 'Data') !== undefined);
    await click(tab(el, 'Data'));
    await waitFor(() => (el.textContent ?? '').includes('Delete all data'));

    const button = Array.from(el.querySelectorAll('button')).find((item) =>
      item.textContent?.includes('Delete everything'),
    );
    expect(button).toBeTruthy();
    expect(button?.disabled).toBe(true);

    const input = el.querySelector<HTMLInputElement>('#settings-delete-confirm');
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    await act(async () => {
      if (input) {
        setter?.call(input, 'DELETE ALL DATA');
        input.dispatchEvent(new Event('input', { bubbles: true }));
      }
    });

    expect(button?.disabled).toBe(false);
    await click(button);
    await waitFor(() =>
      calls.some((call) => call.method === 'POST' && call.url.includes('/data/delete-all')),
    );
    const post = calls.find((call) => call.url.includes('/data/delete-all'));
    expect(JSON.parse(String(post?.body)).confirmation).toBe('DELETE ALL DATA');
  });

  it('lists rule packs and marks the built-in one', async () => {
    const el = render();
    await waitFor(() => tab(el, 'Rules') !== undefined);
    await click(tab(el, 'Rules'));
    await waitFor(() => (el.textContent ?? '').includes('Core'));
    expect(el.textContent).toContain('Built in');
  });

  it('switches appearance theme', async () => {
    const el = render();
    await waitFor(() => tab(el, 'Appearance') !== undefined);
    await click(tab(el, 'Appearance'));
    await waitFor(() => (el.textContent ?? '').includes('Appearance'));

    const dark = el.querySelector<HTMLButtonElement>('[role="radio"][aria-checked="false"]');
    expect(dark).not.toBeNull();
    await click(dark);
    await waitFor(
      () => document.documentElement.getAttribute('data-theme') === 'dark',
    );
  });
});
