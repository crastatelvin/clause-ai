// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, type ReactNode } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { createQueryClient, queryKeys } from './queryClient';
import { useOnlineStatus } from './useOnlineStatus';
import { ApiError } from '../lib/api';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let container: HTMLDivElement | null = null;

function render(node: ReactNode) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(node);
  });
  return container;
}

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.restoreAllMocks();
});

describe('useOnlineStatus', () => {
  function Probe() {
    const { online } = useOnlineStatus();
    return <span>{online ? 'online' : 'offline'}</span>;
  }

  it('reacts to browser online and offline events', () => {
    const el = render(<Probe />);
    expect(el.textContent).toBe('online');

    // jsdom keeps `navigator.onLine` true; drive the getter the event reads.
    Object.defineProperty(window.navigator, 'onLine', {
      value: false,
      configurable: true,
    });
    act(() => {
      window.dispatchEvent(new Event('offline'));
    });
    expect(el.textContent).toBe('offline');

    Object.defineProperty(window.navigator, 'onLine', {
      value: true,
      configurable: true,
    });
    act(() => {
      window.dispatchEvent(new Event('online'));
    });
    expect(el.textContent).toBe('online');
  });
});

describe('createQueryClient', () => {
  it('does not retry client errors, auth failures, or exhausted attempts', () => {
    const client = createQueryClient();
    const retry = client.getDefaultOptions().queries?.retry as (
      failureCount: number,
      error: unknown,
    ) => boolean;

    expect(retry(0, new ApiError(401, 'UNAUTHORIZED', 'no'))).toBe(false);
    expect(retry(0, new ApiError(403, 'FORBIDDEN', 'no'))).toBe(false);
    expect(retry(0, new ApiError(409, 'CONFLICT', 'no'))).toBe(false);
    expect(retry(0, new ApiError(500, 'INTERNAL', 'boom'))).toBe(true);
    expect(retry(2, new ApiError(500, 'INTERNAL', 'boom'))).toBe(false);
    expect(retry(0, new Error('network'))).toBe(true);
  });

  it('exposes stable, parameterised query keys', () => {
    expect(queryKeys.analysis('an_1')).toEqual(['analysis', 'an_1']);
    expect(queryKeys.analyses({ status: 'succeeded' })).toEqual([
      'analyses',
      { status: 'succeeded' },
    ]);
    expect(queryKeys.thread('an_1', 'th_1')).toEqual(['thread', 'an_1', 'th_1']);
  });
});
