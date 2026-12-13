// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { OverviewTab } from './OverviewTab';
import type { Report } from '../../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

// Copied from tests/golden so the render contract is checked against the same
// snapshot the backend golden tests freeze.
import goldenJson from './__fixtures__/golden-nda.json';

function goldenReport(): Report {
  return structuredClone(goldenJson) as unknown as Report;
}

function render(report: Report) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <OverviewTab report={report} />
      </AppProviders>,
    );
  });
  return container;
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
});

describe('OverviewTab', () => {
  it('renders the golden report without NaN or undefined', () => {
    const report = goldenReport();
    const el = render(report);
    const text = el.textContent ?? '';
    const html = el.innerHTML;

    expect(text).not.toContain('NaN');
    expect(text).not.toContain('undefined');
    expect(html).not.toContain('NaN');
    expect(html).not.toContain('undefined');
  });

  it('shows the score, level, severity counts, and dimension legend', () => {
    const report = goldenReport();
    const el = render(report);
    const text = el.textContent ?? '';

    expect(text).toContain(String(report.risk_score.overall));
    expect(text).toContain(report.risk_score.level);
    expect(el.querySelectorAll('.finding-counts__item').length).toBe(4);
    expect(el.querySelectorAll('.dimension-legend__item').length).toBe(
      report.dimensions.length,
    );
    expect(el.querySelector('svg.radar')).not.toBeNull();
  });

  it('lists missing protections with severity badges', () => {
    const report = goldenReport();
    const el = render(report);
    const items = el.querySelectorAll('.missing-list__item');
    expect(items.length).toBe(report.missing_clauses.length);
    const text = el.textContent ?? '';
    for (const clause of report.missing_clauses) {
      expect(text).toContain(clause.name);
    }
  });

  it('renders coverage and the narrative', () => {
    const report = goldenReport();
    const el = render(report);
    const text = el.textContent ?? '';
    expect(text).toContain('Coverage');
    expect(text).toContain(`${report.coverage.sections_analyzed} / ${report.coverage.sections_total}`);
    expect(text).toContain(report.ai_analysis.executive_summary);
  });

  it('handles a rules-only report whose narrative is disabled', () => {
    const report = goldenReport();
    report.ai_analysis = {
      ...report.ai_analysis,
      status: 'disabled',
      executive_summary: '',
      top_concerns: [],
      overall_verdict: '',
    };
    const el = render(report);
    expect(el.textContent).toContain('Model narrative is disabled');
  });
});
