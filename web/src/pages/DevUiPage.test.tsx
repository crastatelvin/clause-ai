// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import axe from 'axe-core';
import { AppProviders } from '../app/AppProviders';
import DevUiPage from './DevUiPage';

declare global {
  // React only emits act warnings when this is set for the test environment.
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

afterEach(() => {
  act(() => {
    root?.unmount();
  });
  root = null;
  container?.remove();
  container = null;
});

describe('/dev/ui', () => {
  it('renders every primitive without an axe critical or serious issue', async () => {
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    act(() => {
      root?.render(
        <AppProviders>
          <DevUiPage />
        </AppProviders>,
      );
    });

    const results = await axe.run(container, {
      // jsdom has no layout engine, so colour-contrast cannot be measured here;
      // it is covered by the Playwright pass in M4-19.
      rules: { 'color-contrast': { enabled: false } },
    });

    const blocking = results.violations.filter(
      (violation) => violation.impact === 'critical' || violation.impact === 'serious',
    );
    expect(blocking).toEqual([]);
  });
});
