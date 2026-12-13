// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import goldenJson from '../analysis/__fixtures__/golden-nda.json';
import { DocumentViewer } from './DocumentViewer';
import { LOCATE_EVENT } from '../findings/locate';
import type { Report, RiskFinding } from '../../lib/types';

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

function render(model: Report = report()) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <DocumentViewer
        analysisId={model.analysis_id}
        clauses={model.clauses}
        sections={model.sections}
        findings={model.risks}
      />,
    );
  });
  return container;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

beforeEach(() => {
  // jsdom does not implement scrolling; record calls instead.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('DocumentViewer', () => {
  it('highlights the exact source span for a finding', () => {
    const model = report();
    const finding = model.risks.find(
      (item: RiskFinding) => item.evidence.char_end > item.evidence.char_start,
    );
    expect(finding).toBeTruthy();
    if (!finding) return;

    const clause = model.clauses.find(
      (item) =>
        item.char_start <= finding.evidence.char_start &&
        item.char_end >= finding.evidence.char_end,
    );
    expect(clause).toBeTruthy();
    if (!clause) return;

    const expected = clause.text.slice(
      finding.evidence.char_start - clause.char_start,
      finding.evidence.char_end - clause.char_start,
    );

    const el = render(model);
    const mark = el.querySelector<HTMLElement>(`mark[data-finding-id="${finding.id}"]`);
    expect(mark).not.toBeNull();
    expect(mark?.textContent).toBe(expected);
  });

  it('renders clauses in order with section headings', () => {
    const model = report();
    const el = render(model);
    const blocks = el.querySelectorAll('.doc-block');
    expect(blocks.length).toBe(model.clauses.length);
    expect(el.querySelectorAll('.doc-heading').length).toBeGreaterThan(0);
  });

  it('scrolls to and flashes the block on a locate event', () => {
    vi.useFakeTimers();
    try {
      const model = report();
      const finding = model.risks[0] as RiskFinding;
      const el = render(model);

      act(() => {
        window.dispatchEvent(
          new CustomEvent(LOCATE_EVENT, {
            detail: {
              analysisId: model.analysis_id,
              charStart: finding.evidence.char_start,
              charEnd: finding.evidence.char_end,
            },
          }),
        );
      });

      expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
      expect(el.querySelector('.doc-block.is-flash')).not.toBeNull();

      act(() => {
        vi.advanceTimersByTime(2000);
      });
      expect(el.querySelector('.doc-block.is-flash')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('finds and counts search matches', () => {
    const model = report();
    const el = render(model);
    const search = el.querySelector<HTMLInputElement>('#doc-search');
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;

    act(() => {
      if (search) {
        setter?.call(search, 'confidential');
        search.dispatchEvent(new Event('input', { bubbles: true }));
      }
    });

    const marks = el.querySelectorAll('.doc-mark--search');
    expect(marks.length).toBeGreaterThan(0);
    expect(el.textContent).toContain(`${marks.length}`);
  });

  it('keeps the rendered text identical to the source clause text', () => {
    const model = report();
    const el = render(model);
    const clause = model.clauses[0];
    expect(clause).toBeTruthy();
    if (!clause) return;
    const block = el.querySelector<HTMLElement>(`[data-clause-id="${clause.id}"]`);
    // Text content plus mark markup must reproduce the clause verbatim.
    expect(block?.textContent).toBe(clause.text.replace(/\s+/g, (m) => m));
    expect(escapeHtml(clause.text).length).toBeGreaterThan(0);
  });

  it('shows an empty state without clauses', () => {
    const model = report();
    model.clauses = [];
    const el = render(model);
    expect(el.textContent).toContain('No document text');
  });
});
