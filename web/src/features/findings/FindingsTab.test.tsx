// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { FindingsTab } from './FindingsTab';
import { LOCATE_EVENT, type LocateDetail } from './locate';
import type { RiskFinding } from '../../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function finding(overrides: Partial<RiskFinding> & { id: string }): RiskFinding {
  return {
    rule_id: `rule-${overrides.id}`,
    name: 'Uncapped liability',
    dimension: 'liability',
    severity: 'high',
    confidence: 0.9,
    evidence: { char_start: 100, char_end: 160, excerpt: 'Liability shall be unlimited.' },
    explanation: 'Liability is not capped.',
    recommendation: 'Add a liability cap.',
    source: 'rule',
    tags: ['liability'],
    ...overrides,
  };
}

const FINDINGS: RiskFinding[] = [
  finding({ id: 'f1', severity: 'critical', name: 'Broad IP assignment', dimension: 'ip' }),
  finding({ id: 'f2', severity: 'high', name: 'Uncapped liability', dimension: 'liability' }),
  finding({ id: 'f3', severity: 'low', name: 'Long notice period', dimension: 'termination' }),
];

function render(findings: RiskFinding[] = FINDINGS) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <AppProviders>
        <FindingsTab analysisId="an_1" findings={findings} />
      </AppProviders>,
    );
  });
  return container;
}

function cardNames(el: HTMLElement): string[] {
  return Array.from(el.querySelectorAll('.finding-card__name')).map(
    (node) => node.textContent ?? '',
  );
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('FindingsTab', () => {
  it('filters by severity', () => {
    const el = render();
    expect(cardNames(el)).toHaveLength(3);

    const severity = el.querySelector<HTMLSelectElement>('#findings-severity');
    act(() => {
      if (severity) {
        severity.value = 'critical';
        severity.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });

    expect(cardNames(el)).toEqual(['Broad IP assignment']);
  });

  it('filters by dimension and text search together', () => {
    const el = render();
    const dimension = el.querySelector<HTMLSelectElement>('#findings-dimension');
    act(() => {
      if (dimension) {
        dimension.value = 'termination';
        dimension.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    expect(cardNames(el)).toEqual(['Long notice period']);

    const search = el.querySelector<HTMLInputElement>('#findings-search');
    act(() => {
      if (search) {
        const setter = Object.getOwnPropertyDescriptor(
          HTMLInputElement.prototype,
          'value',
        )?.set;
        setter?.call(search, 'nothing-matches');
        search.dispatchEvent(new Event('input', { bubbles: true }));
      }
    });
    expect(cardNames(el)).toEqual([]);
    expect(el.textContent).toContain('No matching findings');
  });

  it('emits the exact character span when locating', () => {
    const el = render([FINDINGS[1] as RiskFinding]);
    const received: LocateDetail[] = [];
    const listener = (event: Event): void => {
      received.push((event as CustomEvent<LocateDetail>).detail);
    };
    window.addEventListener(LOCATE_EVENT, listener);

    const locate = Array.from(el.querySelectorAll('button')).find((button) =>
      button.textContent?.includes('Locate in document'),
    );
    act(() => {
      locate?.click();
    });

    window.removeEventListener(LOCATE_EVENT, listener);
    expect(received).toEqual([
      { analysisId: 'an_1', charStart: 100, charEnd: 160 },
    ]);
  });

  it('expands a card from its summary (keyboard-accessible disclosure)', () => {
    const el = render([FINDINGS[0] as RiskFinding]);
    const details = el.querySelector<HTMLDetailsElement>('details.finding-card');
    expect(details).not.toBeNull();
    expect(details?.open).toBe(false);

    const summary = details?.querySelector('summary');
    expect(summary).not.toBeNull();
    act(() => {
      summary?.click();
    });
    expect(details?.open).toBe(true);
  });

  it('shows an empty state when there are no findings', () => {
    const el = render([]);
    expect(el.textContent).toContain('No risk findings');
  });
});
