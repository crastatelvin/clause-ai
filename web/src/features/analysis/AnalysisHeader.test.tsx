// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { AnalysisHeader } from './AnalysisHeader';
import goldenJson from './__fixtures__/golden-nda.json';
import type { Report } from '../../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function report(): Report {
  return structuredClone(goldenJson) as unknown as Report;
}

function render() {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <AnalysisHeader report={report()} onRerun={() => undefined} rerunning={false} />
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

async function clickButton(el: HTMLElement, label: string) {
  const button = Array.from(el.querySelectorAll('button')).find(
    (item) => item.textContent === label,
  );
  expect(button).toBeTruthy();
  await act(async () => {
    button?.click();
  });
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:mock');
  URL.revokeObjectURL = vi.fn();
  HTMLAnchorElement.prototype.click = vi.fn();
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('AnalysisHeader exports', () => {
  it('toasts success when an export downloads', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(new Blob(['%PDF-1.4']), {
          status: 200,
          headers: {
            'Content-Type': 'application/pdf',
            'Content-Disposition': 'attachment; filename="clauseai-report.pdf"',
          },
        }),
      ),
    );

    const el = render();
    await clickButton(el, 'PDF');
    await waitFor(() => (document.body.textContent ?? '').includes('PDF export ready.'));
    expect(document.body.textContent).toContain('PDF export ready.');
  });

  it('toasts failure when the export endpoint errors', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            error: { code: 'INTERNAL', message: 'render failed', request_id: 'r1' },
          }),
          { status: 500, headers: { 'Content-Type': 'application/json' } },
        ),
      ),
    );

    const el = render();
    await clickButton(el, 'DOCX');
    await waitFor(() =>
      (document.body.textContent ?? '').includes('The DOCX export failed.'),
    );
    expect(document.body.textContent).toContain('The DOCX export failed.');
  });
});
