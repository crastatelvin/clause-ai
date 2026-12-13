// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { ChatTab } from './ChatTab';
import { LOCATE_EVENT, type LocateDetail } from '../findings/locate';
import type { Clause } from '../../lib/types';

declare global {
  // eslint-disable-next-line no-var
  var IS_REACT_ACT_ENVIRONMENT: boolean | undefined;
}

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const CLAUSES: Clause[] = [
  {
    id: 'cl1',
    index: 0,
    type: 'confidentiality',
    text: 'Recipient shall hold all Confidential Information in strict confidence.',
    char_start: 0,
    char_end: 68,
    section: 'OBLIGATIONS',
    page: 1,
    word_count: 10,
  },
];

let root: Root | null = null;
let container: HTMLDivElement | null = null;

interface Controlled {
  response: Response;
  send: (chunk: string) => void;
  close: () => void;
}

function controlledSse(): Controlled {
  let controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  const stream = new ReadableStream<Uint8Array>({
    start(c) {
      controller = c;
    },
  });
  const encoder = new TextEncoder();
  return {
    response: new Response(stream, {
      status: 200,
      headers: { 'Content-Type': 'text/event-stream' },
    }),
    send(chunk) {
      controller?.enqueue(encoder.encode(chunk));
    },
    close() {
      controller?.close();
    },
  };
}

function render(analysisId = 'an_1', onCitation?: (detail: LocateDetail) => void) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  act(() => {
    root?.render(
      <ChatTab analysisId={analysisId} clauses={CLAUSES} onCitation={onCitation} />,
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

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  act(() => root?.unmount());
  root = null;
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('ChatTab', () => {
  it('renders tokens incrementally, then applies the authoritative done text', async () => {
    const sse = controlledSse();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sse.response));
    const el = render();

    const suggestion = el.querySelector<HTMLButtonElement>('.chat__suggestion');
    await click(suggestion);

    await waitFor(() => (el.textContent ?? '').includes('Thinking'));

    act(() => {
      sse.send('event: meta\ndata: {"thread_id":"th_1"}\n\n');
      sse.send('event: token\ndata: {"text":"Hel"}\n\n');
    });
    await waitFor(() => (el.textContent ?? '').includes('Hel'));

    act(() => {
      sse.send('event: token\ndata: {"text":"lo there"}\n\n');
    });
    await waitFor(() => (el.textContent ?? '').includes('Hello there'));

    act(() => {
      sse.send(
        'event: done\ndata: {"text":"Hello there.","citations":["cl1"],"not_found":false,"usage":{"prompt_tokens":10,"completion_tokens":3}}\n\n',
      );
      sse.close();
    });

    await waitFor(() => (el.textContent ?? '').includes('Hello there.'));
    // The done frame replaces the streamed text rather than appending.
    expect(el.textContent).not.toContain('Hello therelo');
    expect(el.querySelectorAll('.chat__citation-chip').length).toBe(1);
    expect(el.textContent).toContain('10 in · 3 out');
  });

  it('scrolls the document when a citation chip is clicked', async () => {
    const sse = controlledSse();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sse.response));
    const citations: LocateDetail[] = [];
    const located: LocateDetail[] = [];
    const listener = (event: Event): void => {
      located.push((event as CustomEvent<LocateDetail>).detail);
    };
    window.addEventListener(LOCATE_EVENT, listener);

    const el = render('an_1', (detail) => citations.push(detail));
    await click(el.querySelector('.chat__suggestion'));
    await waitFor(() => (el.textContent ?? '').includes('Thinking'));

    act(() => {
      sse.send(
        'event: done\ndata: {"text":"See the obligations.","citations":["cl1"],"not_found":false}\n\n',
      );
      sse.close();
    });
    await waitFor(() => el.querySelectorAll('.chat__citation-chip').length === 1);

    await click(el.querySelector('.chat__citation-chip'));
    window.removeEventListener(LOCATE_EVENT, listener);

    const expected = { analysisId: 'an_1', charStart: 0, charEnd: 68 };
    expect(located).toEqual([expected]);
    expect(citations).toEqual([expected]);
  });

  it('shows an error with a working retry', async () => {
    const first = controlledSse();
    const second = controlledSse();
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(first.response)
      .mockResolvedValueOnce(second.response);
    vi.stubGlobal('fetch', fetch);

    const el = render();
    await click(el.querySelector('.chat__suggestion'));
    await waitFor(() => (el.textContent ?? '').includes('Thinking'));

    act(() => {
      first.send('event: error\ndata: {"error":"model stream failed"}\n\n');
      first.close();
    });

    await waitFor(() => (el.textContent ?? '').includes('model stream failed'));
    const retry = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Retry',
    );
    expect(retry).toBeTruthy();
    await click(retry);

    await waitFor(() => fetch.mock.calls.length === 2);
    act(() => {
      second.send('event: done\ndata: {"text":"Recovered.","citations":[],"not_found":true}\n\n');
      second.close();
    });
    await waitFor(() => (el.textContent ?? '').includes('Recovered.'));
    expect(el.textContent).toContain('Not in the document');
  });

  it('stops an in-flight stream', async () => {
    const sse = controlledSse();
    const fetch = vi.fn().mockResolvedValue(sse.response);
    vi.stubGlobal('fetch', fetch);

    const el = render();
    await click(el.querySelector('.chat__suggestion'));
    await waitFor(() => (el.textContent ?? '').includes('Thinking'));

    const stop = Array.from(el.querySelectorAll('button')).find(
      (button) => button.textContent === 'Stop',
    );
    expect(stop).toBeTruthy();
    await click(stop);
    await waitFor(() => !(el.textContent ?? '').includes('Stop'));
  });
});
