// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import OnboardingPage from './OnboardingPage';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const STEPS = [
  'environment',
  'isolation',
  'toolchain',
  'runtime',
  'models',
  'defaults',
  'access',
  'smoke',
];

interface Server {
  status: string;
  steps: Array<{ id: string; label: string; complete: boolean }>;
  state: Record<string, Record<string, unknown>>;
}

let server: Server;
let root: Root | null = null;
let container: HTMLDivElement | null = null;
let calls: Array<{ url: string; method: string; body: unknown }> = [];

function makeServer(complete: string[], status = 'in_progress'): Server {
  return {
    status,
    steps: STEPS.map((id) => ({
      id,
      label: id.charAt(0).toUpperCase() + id.slice(1),
      complete: complete.includes(id),
    })),
    state: {},
  };
}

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

      if (url.includes('/onboarding/status')) return json(server);
      if (url.includes('/onboarding/containers')) {
        return json({
          runtime: null,
          available: false,
          version: null,
          rootless: null,
          compose: null,
          install_command: 'scripts/container/install_runtime.sh --runtime docker --execute',
          error: 'Docker is not installed or the daemon is not running.',
        });
      }
      if (url.includes('/onboarding/detect')) {
        for (const id of ['environment', 'isolation', 'toolchain']) {
          const step = server.steps.find((item) => item.id === id);
          if (step) step.complete = true;
        }
        return json(server);
      }
      if (url.includes('/onboarding/step')) {
        const { step, values } = body as { step: string; values?: Record<string, unknown> };
        server.state[step] = values ?? {};
        const entry = server.steps.find((item) => item.id === step);
        if (entry) entry.complete = true;
        return json(server);
      }
      if (url.includes('/onboarding/smoke-test')) {
        return json({
          document: 'sample_nda.txt',
          clauses: 8,
          risks: 3,
          missing_clauses: 6,
          risk_score: 100,
          risk_level: 'CRITICAL',
          ai_status: 'ok',
          duration_ms: 1200,
          use_llm: true,
        });
      }
      if (url.includes('/onboarding/complete')) {
        const missing = server.steps.filter((item) => item.id !== 'smoke' && !item.complete);
        if (missing.length) {
          return json(
            { error: { code: 'ONBOARDING_INCOMPLETE', message: 'missing', request_id: 'r' } },
            409,
          );
        }
        server.status = 'completed';
        return json({ status: 'completed', completed_at: '2026-12-10T10:00:00Z', state: server.state });
      }
      if (url.includes('/onboarding/reset')) {
        server = makeServer([]);
        return json(server);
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
        <MemoryRouter initialEntries={['/onboarding']}>
          <Routes>
            <Route path="/onboarding" element={<OnboardingPage />} />
            <Route path="/library" element={<p>Library reached</p>} />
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

async function click(element: Element | null | undefined) {
  await act(async () => {
    (element as HTMLElement).click();
  });
}

function continueButton(el: HTMLElement): HTMLButtonElement | undefined {
  return Array.from(el.querySelectorAll<HTMLButtonElement>('button')).find(
    (button) => button.textContent === 'Continue',
  );
}

function cardTitle(el: HTMLElement): string {
  return el.querySelector('.ui-card__title')?.textContent ?? '';
}

beforeEach(() => {
  server = makeServer(['environment', 'isolation', 'toolchain']);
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

describe('OnboardingPage', () => {
  it('resumes at the first incomplete step', async () => {
    server = makeServer(['environment', 'isolation', 'toolchain', 'runtime']);
    const el = render();
    await waitFor(() => cardTitle(el) === 'Models');
    expect(cardTitle(el)).toBe('Models');
  });

  it('walks through runtime, models, defaults, access, smoke, and finish', async () => {
    const el = render();
    await waitFor(() => cardTitle(el) === 'Runtime');

    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Models');

    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Defaults');

    const depth = el.querySelector<HTMLSelectElement>('#onb-depth');
    await act(async () => {
      if (depth) {
        depth.value = 'fast';
        depth.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Access');

    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Smoke');

    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Done');

    const finish = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Finish setup',
    );
    expect(finish).toBeTruthy();
    await click(finish);
    await waitFor(() => (el.textContent ?? '').includes('Library reached'));

    const defaultsStep = calls.find(
      (call) => call.method === 'POST' && call.url.includes('/onboarding/step') &&
        (call.body as { step?: string }).step === 'defaults',
    );
    expect((defaultsStep?.body as { values?: { depth?: string } }).values?.depth).toBe('fast');
    expect(calls.some((call) => call.url.includes('/onboarding/complete'))).toBe(true);
  });

  it('offers containers and falls back when the runtime is missing', async () => {
    const el = render();
    await waitFor(() => cardTitle(el) === 'Runtime');

    const execution = el.querySelector<HTMLSelectElement>('#onb-execution');
    expect(execution).not.toBeNull();
    await act(async () => {
      if (execution) {
        execution.value = 'containers';
        execution.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    const check = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Check availability',
    );
    await click(check);
    await waitFor(() => (el.textContent ?? '').includes('Docker is not installed'));
    expect(el.textContent).toContain('this app does not run the installer');
    expect(calls.some((call) => call.url.includes('/onboarding/containers'))).toBe(true);

    const fallback = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Use project-local instead',
    );
    await click(fallback);
    await click(continueButton(el));
    await waitFor(() => cardTitle(el) === 'Models');

    const runtimeStep = calls.find(
      (call) =>
        call.method === 'POST' &&
        call.url.includes('/onboarding/step') &&
        (call.body as { step?: string }).step === 'runtime',
    );
    expect((runtimeStep?.body as { values?: { execution?: string } }).values?.execution).toBe(
      'project-local',
    );
  });

  it('skips to a rules-only configuration', async () => {
    const el = render();
    await waitFor(() => (el.textContent ?? '').includes('Skip'));

    const skip = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Skip'),
    );
    await click(skip);
    await waitFor(() => (el.textContent ?? '').includes('Library reached'));

    const defaultsStep = calls.find(
      (call) =>
        call.method === 'POST' &&
        call.url.includes('/onboarding/step') &&
        (call.body as { step?: string }).step === 'defaults',
    );
    expect((defaultsStep?.body as { values?: { depth?: string } }).values?.depth).toBe('fast');
    expect(calls.some((call) => call.url.includes('/onboarding/complete'))).toBe(true);
  });
});
