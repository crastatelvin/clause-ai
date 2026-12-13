// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import UploadPage from './UploadPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ url: string; method: string; body: unknown }> = [];

function installFetch() {
  calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ url, method, body: init?.body });

      if (method === 'POST' && url.includes('/documents')) {
        return new Response(
          JSON.stringify({
            id: 'doc_9',
            filename: 'nda.pdf',
            mime: 'application/pdf',
            sha256: null,
            size_bytes: 1024,
            page_count: 1,
            word_count: 300,
            created_at: '2026-12-10T10:00:00Z',
          }),
          { status: 201, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (method === 'POST' && url.includes('/analyses')) {
        return new Response(JSON.stringify({ analysis_id: 'an_9', job_id: 'job_9' }), {
          status: 202,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.includes('/documents')) {
        return new Response(
          JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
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
        <MemoryRouter initialEntries={['/upload']}>
          <Routes>
            <Route path="/upload" element={<UploadPage />} />
            <Route path="/analysis/:analysisId" element={<p>Analysis reached</p>} />
          </Routes>
        </MemoryRouter>
      </AppProviders>,
    );
  });
  return container;
}

function selectFile(el: HTMLElement, file: File) {
  const input = el.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error('file input missing');
  const list = {
    0: file,
    length: 1,
    item: (index: number) => (index === 0 ? file : null),
  };
  Object.defineProperty(input, 'files', { value: list, configurable: true });
  act(() => {
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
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

beforeEach(() => installFetch());

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('UploadPage', () => {
  it('rejects an unsupported file type before uploading', async () => {
    const el = render();
    const bad = new File(['hello'], 'malware.exe', { type: 'application/x-msdownload' });
    selectFile(el, bad);

    await waitFor(() => (el.textContent ?? '').includes('Unsupported file type'));
    expect(calls.some((call) => call.method === 'POST')).toBe(false);
  });

  it('uploads, creates the analysis, and navigates to it', async () => {
    const el = render();
    const good = new File(['contract'], 'nda.pdf', { type: 'application/pdf' });
    selectFile(el, good);
    await waitFor(() => (el.textContent ?? '').includes('nda.pdf'));

    const start = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Start analysis'),
    );
    expect(start).toBeTruthy();
    await click(start);

    await waitFor(() => (el.textContent ?? '').includes('Analysis reached'));
    expect(calls.some((call) => call.method === 'POST' && call.url.includes('/documents'))).toBe(
      true,
    );
    expect(calls.some((call) => call.method === 'POST' && call.url.includes('/analyses'))).toBe(
      true,
    );
  });

  it('sends selected options with the analysis request', async () => {
    const el = render();
    const good = new File(['contract'], 'nda.pdf', { type: 'application/pdf' });
    selectFile(el, good);

    const depth = el.querySelector<HTMLSelectElement>('#upload-depth');
    const jurisdiction = el.querySelector<HTMLSelectElement>('#upload-jurisdiction');
    await act(async () => {
      if (depth) {
        depth.value = 'fast';
        depth.dispatchEvent(new Event('change', { bubbles: true }));
      }
      if (jurisdiction) {
        jurisdiction.value = 'uk';
        jurisdiction.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    const start = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Start analysis'),
    );
    await click(start);
    await waitFor(() => calls.some((call) => call.url.includes('/analyses')));

    const create = calls.find(
      (call) => call.method === 'POST' && call.url.includes('/analyses'),
    );
    expect(create).toBeTruthy();
    const payload = JSON.parse(String(create?.body));
    expect(payload.options.depth).toBe('fast');
    expect(payload.options.jurisdiction).toBe('uk');
    expect(payload.options.use_llm).toBe(false);
  });
});
