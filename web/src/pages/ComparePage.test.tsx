// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import ComparePage from './ComparePage';
import goldenJson from '../features/analysis/__fixtures__/golden-nda.json';
import type { Report } from '../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function report(overrides: Partial<Report> = {}): Report {
  return { ...(structuredClone(goldenJson) as unknown as Report), ...overrides };
}

function analysisSummary(id: string, documentId: string, score: number) {
  return {
    id,
    document_id: documentId,
    status: 'succeeded',
    depth: 'balanced',
    jurisdiction: 'generic',
    risk_score: score,
    risk_level: 'HIGH',
    error: null,
    created_at: '2026-12-10T10:00:00Z',
    started_at: null,
    completed_at: null,
  };
}

function installFetch(reports: Record<string, Report>, count = 2) {
  const analyses = [
    analysisSummary('an_1', 'doc_1', 60),
    analysisSummary('an_2', 'doc_2', 45),
    analysisSummary('an_3', 'doc_3', 30),
  ].slice(0, count);

  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/documents')) {
        return new Response(
          JSON.stringify({
            items: [
              { id: 'doc_1', filename: 'nda-v1.pdf' },
              { id: 'doc_2', filename: 'nda-v2.pdf' },
              { id: 'doc_3', filename: 'nda-v3.pdf' },
            ],
            total: 3,
            limit: 100,
            offset: 0,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/analyses?')) {
        return new Response(
          JSON.stringify({ items: analyses, total: analyses.length, limit: 100, offset: 0 }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      const match = /\/analyses\/([^/?]+)/.exec(url);
      if (match && reports[match[1] as string]) {
        return new Response(JSON.stringify(reports[match[1] as string]), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }),
  );
}

function render(path = '/compare') {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/compare" element={<ComparePage />} />
            <Route path="/upload" element={<p>Upload page</p>} />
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

beforeEach(() => {
  const left = report({ analysis_id: 'an_1' });
  const right = report({ analysis_id: 'an_2' });
  right.risk_score = { ...right.risk_score, overall: 40, level: 'MEDIUM' };
  right.risks = [
    ...left.risks.filter((item) => item.rule_id !== left.risks[0]?.rule_id),
    {
      ...(left.risks[0] as Report['risks'][number]),
      id: 'rf_new',
      rule_id: 'brand_new',
      name: 'Brand new risk',
      severity: 'critical',
    },
  ];
  installFetch({ an_1: left, an_2: right });
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('ComparePage', () => {
  it('renders new and resolved risks for two selected analyses', async () => {
    const el = render('/compare?a=an_1&b=an_2');
    await waitFor(() => (el.textContent ?? '').includes('Brand new risk'));

    const text = el.textContent ?? '';
    expect(text).toContain('New risks');
    expect(text).toContain('Resolved risks');
    expect(text).toContain('Brand new risk');
    expect(text).toContain('-');
  });

  it('shows an empty state when fewer than two analyses exist', async () => {
    installFetch({}, 1);
    const el = render('/compare');
    await waitFor(() => (el.textContent ?? '').includes('Not enough analyses'));
    expect(el.textContent).toContain('New analysis');
  });

  it('asks the user to pick two analyses before diffing', async () => {
    const el = render('/compare');
    await waitFor(() => (el.textContent ?? '').includes('Pick two analyses'));
    expect(el.querySelector('#compare-left')).not.toBeNull();
    expect(el.querySelector('#compare-right')).not.toBeNull();
  });
});
