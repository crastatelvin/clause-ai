// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import ProvidersPanel from './ProvidersPanel';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ url: string; method: string; body: unknown }> = [];

const PRESETS = [
  {
    id: 'openai',
    label: 'OpenAI',
    type: 'openai_compat',
    base_url: 'https://api.openai.com/v1',
    description: 'OpenAI models with your own key.',
    local: false,
    requires_key: true,
    requires_base_url: false,
    api_version: null,
    api_key_header: null,
    embedding_supported: true,
    task_models: { analysis: 'gpt-4.1-mini', chat: 'gpt-4.1-mini' },
    model_hints: { analysis: ['gpt-4.1-mini'], chat: ['gpt-4.1-mini'] },
  },
  {
    id: 'ollama',
    label: 'Ollama (local)',
    type: 'ollama',
    base_url: 'http://127.0.0.1:11435',
    description: 'Local runtime.',
    local: true,
    requires_key: false,
    requires_base_url: false,
    api_version: null,
    api_key_header: null,
    embedding_supported: true,
    task_models: { analysis: 'qwen2.5' },
    model_hints: { analysis: ['qwen2.5'] },
  },
  {
    id: 'custom',
    label: 'Custom OpenAI-compatible',
    type: 'openai_compat',
    base_url: '',
    description: 'Any compatible endpoint.',
    local: false,
    requires_key: false,
    requires_base_url: true,
    api_version: null,
    api_key_header: null,
    embedding_supported: true,
    task_models: {},
    model_hints: {},
  },
];

const PAGE = {
  presets: PRESETS,
  providers: [
    {
      id: 'ollama',
      label: 'Ollama (local)',
      type: 'ollama',
      base_url: 'http://127.0.0.1:11435',
      enabled: true,
      local: true,
      preset: 'ollama',
      source: 'config',
      removable: false,
      has_api_key: false,
      api_key_hint: null,
      api_version: null,
      api_key_header: null,
      capabilities: ['chat', 'stream', 'embed', 'schema'],
      requires_key: false,
      embedding_supported: true,
      model_hints: { analysis: ['qwen2.5'] },
    },
  ],
  tasks: {
    analysis: { provider: 'ollama', model: 'qwen2.5' },
    section: { provider: 'ollama', model: 'qwen2.5' },
    chat: { provider: 'ollama', model: 'qwen2.5' },
    embeddings: { provider: 'ollama', model: 'nomic-embed-text' },
  },
  offline: true,
  online_active: [],
  can_restore_offline: false,
  updated_at: null,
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
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method, body });
      if (url.includes('/providers') && url.endsWith('/ollama/test')) {
        return json({
          ok: true,
          provider: 'ollama',
          version: '0.40.0',
          models: ['qwen2.5'],
          model_count: 1,
          error: null,
          duration_ms: 12,
        });
      }
      if (url.includes('/providers') && method === 'GET') return json(PAGE);
      if (url.includes('/providers') && method === 'POST') {
        return json({ ...PAGE, offline: false, online_active: ['openai'] }, 201);
      }
      if (url.includes('/providers/routing') && method === 'PUT') return json(PAGE);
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
        <ProvidersPanel />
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

async function setValue(element: HTMLInputElement | null, value: string) {
  if (!element) throw new Error('missing input');
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    setter?.call(element, value);
    element.dispatchEvent(new Event('input', { bubbles: true }));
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

describe('ProvidersPanel', () => {
  it('lists configured providers and tests a connection', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('Configured providers'));
    expect(el.textContent).toContain('Ollama (local)');
    expect(el.textContent).toContain('Offline enforced');

    const test = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Test',
    );
    await click(test);
    await waitFor(() => (el.textContent ?? '').includes('Reachable'));
    expect(calls.some((call) => call.url.endsWith('/providers/ollama/test') && call.method === 'POST')).toBe(true);
  });

  it('adds an online provider only after explicit consent', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('Add provider'));
    const add = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Add provider'),
    );
    await click(add);
    await waitFor(() => document.querySelector('#provider-api-key') !== null);

    await setValue(
      document.querySelector<HTMLInputElement>('#provider-api-key'),
      'test-browser-key',
    );
    const submit = Array.from(document.querySelectorAll('button')).find(
      (button) => button.textContent === 'Save provider',
    ) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);

    const consent = document.querySelector<HTMLInputElement>('#provider-allow-online');
    await act(async () => {
      consent?.click();
    });
    expect(submit.disabled).toBe(false);
    await act(async () => {
      submit.closest('form')?.requestSubmit();
    });
    await waitFor(() =>
      calls.some((call) => call.method === 'POST' && call.url.endsWith('/providers')),
    );
    const post = calls.find((call) => call.method === 'POST' && call.url.endsWith('/providers'));
    expect(post?.body).toMatchObject({
      preset: 'openai',
      api_key: 'test-browser-key',
      allow_online: true,
    });
  });

  it('saves task routing including a remote model id', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('Task routing'));
    const model = el.querySelector<HTMLInputElement>('input[aria-label="Analysis model"]');
    await setValue(model, 'qwen2.5:14b');
    const save = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Save routing',
    );
    await click(save);
    await waitFor(() =>
      calls.some((call) => call.method === 'PUT' && call.url.endsWith('/providers/routing')),
    );
    const put = calls.find(
      (call) => call.method === 'PUT' && call.url.endsWith('/providers/routing'),
    );
    const body = put?.body as
      | { tasks: Record<string, { model?: string }> }
      | undefined;
    expect(body?.tasks.analysis?.model).toBe('qwen2.5:14b');
  });
});
