// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { AppProviders } from '../app/AppProviders';
import AnalysisPage from './AnalysisPage';
import type { Report } from '../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function report(): Report {
  return {
    analysis_id: 'an_1',
    document: {
      id: 'doc_1',
      filename: 'nda-acme.pdf',
      mime: 'application/pdf',
      sha256: 'abc',
      size_bytes: 1000,
      page_count: 3,
      word_count: 800,
      char_count: 5000,
      created_at: '2026-12-10T10:00:00Z',
    },
    options: {
      depth: 'balanced',
      jurisdiction: 'generic',
      language: 'en',
      use_llm: true,
      model: null,
      include_clauses: true,
    },
    risk_score: {
      overall: 72,
      level: 'HIGH',
      counts: { critical: 0, high: 2, medium: 1, low: 1 },
      formula_version: '2',
      explanation: 'Two high-severity findings drive the score.',
    },
    dimensions: [],
    risks: [
      {
        id: 'rf_1',
        rule_id: 'r1',
        name: 'Uncapped liability',
        dimension: 'liability',
        severity: 'high',
        confidence: 0.9,
        evidence: { char_start: 0, char_end: 10, excerpt: 'Uncapped' },
        explanation: 'Liability is uncapped.',
        recommendation: 'Add a cap.',
        source: 'rule',
        tags: [],
      },
      {
        id: 'rf_2',
        rule_id: 'r2',
        name: 'Auto renewal',
        dimension: 'termination',
        severity: 'medium',
        confidence: 0.8,
        evidence: { char_start: 10, char_end: 20, excerpt: 'Auto' },
        explanation: 'Renews automatically.',
        recommendation: 'Add notice.',
        source: 'rule',
        tags: [],
      },
    ],
    missing_clauses: [],
    clauses: [],
    sections: [],
    ai_analysis: {
      status: 'disabled',
      document_type: 'nda',
      executive_summary: '',
      top_concerns: [],
      negotiation_leverage: '',
      red_flags: '',
      overall_verdict: '',
      error: null,
    },
    coverage: {
      sections_total: 5,
      sections_analyzed: 5,
      chars_total: 5000,
      chars_analyzed: 5000,
      truncated: false,
      strategy: 'single_pass',
    },
    provenance: {
      app_version: '2.0.0',
      report_schema: 2,
      rules_version: '1',
      prompt_version: '1',
      provider: 'ollama',
      model: 'qwen2.5:7b',
      model_digest: null,
      generated_at: '2026-12-10T10:05:00Z',
      duration_ms: 1200,
    },
    disclaimer: 'Not legal advice.',
  };
}

function installFetch(response: () => Response) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => response()),
  );
}

function render(path: string) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/analysis/:analysisId" element={<AnalysisPage />} />
            <Route path="/analysis/:analysisId/:tab" element={<AnalysisPage />} />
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
  installFetch(
    () =>
      new Response(JSON.stringify(report()), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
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

describe('AnalysisPage', () => {
  it('shows the summary header and tabs from a deep link', async () => {
    const el = render('/analysis/an_1/findings');
    await waitFor(() => (el.textContent ?? '').includes('nda-acme.pdf'));

    expect(el.textContent).toContain('72');
    expect(el.textContent).toContain('High');

    const selected = el.querySelector('[role="tab"][aria-selected="true"]');
    expect(selected?.textContent).toContain('Findings');
  });

  it('renders the progress state while the job runs', async () => {
    installFetch(
      () =>
        new Response(
          JSON.stringify({
            analysis_id: 'an_1',
            status: 'running',
            progress: 40,
            job_id: 'job_1',
          }),
          { status: 202, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    const el = render('/analysis/an_1/overview');
    await waitFor(() => (el.textContent ?? '').includes('Analyzing locally'));
    expect(el.textContent).toContain('running');
  });

  it('renders an error state with a retry action', async () => {
    installFetch(
      () =>
        new Response(
          JSON.stringify({
            error: {
              code: 'ANALYSIS_FAILED',
              message: 'Analysis failed while parsing.',
              request_id: 'req_1',
            },
          }),
          { status: 409, headers: { 'Content-Type': 'application/json' } },
        ),
    );
    const el = render('/analysis/an_1/overview');
    await waitFor(() => (el.textContent ?? '').includes('Could not load the analysis'));
    expect(el.textContent).toContain('Analysis failed while parsing.');
    expect(el.textContent).toContain('Retry');
  });
});
