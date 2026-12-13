import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, parseSseStream, request, setUnauthorizedHandler } from './api';
import type { SseEvent } from './api';

function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

function fetchMock(): ReturnType<typeof vi.fn> {
  const mock = vi.fn();
  vi.stubGlobal('fetch', mock);
  return mock;
}

afterEach(() => {
  setUnauthorizedHandler(null);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('request', () => {
  it('builds a prefixed URL and returns parsed JSON', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValue(jsonResponse({ items: [], total: 0 }));

    const result = await request<{ items: unknown[]; total: number }>('/analyses', {
      query: { limit: 10, offset: 0, status: undefined },
    });

    expect(result).toEqual({ items: [], total: 0 });
    expect(fetch).toHaveBeenCalledOnce();
    const [url, init] = fetch.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('/api/v1/analyses?limit=10&offset=0');
    expect(init.method).toBe('GET');
    expect(init.credentials).toBe('same-origin');
  });

  it('encodes a JSON body and sets the content type', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValue(jsonResponse({ analysis_id: 'an_1', job_id: 'job_1' }, 202));

    await request('/analyses', {
      method: 'POST',
      body: { document_id: 'doc_1' },
    });

    const [, init] = fetch.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe('POST');
    expect(init.body).toBe('{"document_id":"doc_1"}');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe(
      'application/json',
    );
  });

  it('resolves undefined for 204 No Content', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValue(new Response(null, { status: 204 }));

    await expect(request('/documents/doc_1', { method: 'DELETE' })).resolves.toBeUndefined();
  });
});

describe('error envelope mapping', () => {
  it('throws ApiError carrying code, message, details and request id', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: 'ANALYSIS_NOT_READY',
            message: 'Analysis an_1 is running.',
            details: { status: 'running' },
            request_id: 'req_abc',
          },
        },
        409,
      ),
    );

    const error = await request('/analyses/an_1').catch((value: unknown) => value);

    expect(error).toBeInstanceOf(ApiError);
    const apiError = error as ApiError;
    expect(apiError.status).toBe(409);
    expect(apiError.code).toBe('ANALYSIS_NOT_READY');
    expect(apiError.message).toBe('Analysis an_1 is running.');
    expect(apiError.details).toEqual({ status: 'running' });
    expect(apiError.requestId).toBe('req_abc');
    expect(apiError.isUnauthorized).toBe(false);
  });

  it('flags 401 sessions and the password-change gate', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValueOnce(
      jsonResponse(
        { error: { code: 'UNAUTHORIZED', message: 'Not authenticated.', request_id: 'r1' } },
        401,
      ),
    );
    const unauthorized = (await request('/auth/me').catch((v: unknown) => v)) as ApiError;
    expect(unauthorized.isUnauthorized).toBe(true);

    fetch.mockResolvedValueOnce(
      jsonResponse(
        {
          error: {
            code: 'PASSWORD_CHANGE_REQUIRED',
            message: 'Change the temporary password before using the API.',
            request_id: 'r2',
          },
        },
        403,
      ),
    );
    const gated = (await request('/analyses').catch((v: unknown) => v)) as ApiError;
    expect(gated.requiresPasswordChange).toBe(true);
  });

  it('falls back to a readable message when the body is not an envelope', async () => {
    const fetch = fetchMock();
    fetch.mockResolvedValue(new Response('gateway exploded', { status: 502 }));

    const error = (await request('/readyz').catch((v: unknown) => v)) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(502);
    expect(error.code).toBe('HTTP_ERROR');
    expect(error.message).toBe('Request failed with status 502.');
  });
});

describe('expired session handler', () => {
  const unauthorized = () =>
    jsonResponse({ error: { code: 'AUTH_REQUIRED', message: 'Authentication required.' } }, 401);

  it('does not treat a rejected login as an expired session', async () => {
    const fetch = fetchMock();
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetch.mockResolvedValue(unauthorized());

    await request('/auth/login', {
      method: 'POST',
      body: { identifier: 'ana', password: 'wrong' },
    }).catch(() => undefined);

    expect(handler).not.toHaveBeenCalled();
  });

  it('fires once when parallel requests all return 401', async () => {
    const fetch = fetchMock();
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetch.mockResolvedValue(unauthorized());

    await Promise.all([
      request('/analyses').catch(() => undefined),
      request('/documents').catch(() => undefined),
      request('/settings').catch(() => undefined),
    ]);

    expect(handler).toHaveBeenCalledOnce();
  });

  it('stays silent for a probe marked silent401', async () => {
    const fetch = fetchMock();
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetch.mockResolvedValue(unauthorized());

    await request('/auth/me', { silent401: true }).catch(() => undefined);

    expect(handler).not.toHaveBeenCalled();
  });
});

describe('parseSseStream', () => {
  function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
    const encoder = new TextEncoder();
    return new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    });
  }

  async function collect<T>(stream: ReadableStream<Uint8Array>): Promise<SseEvent<T>[]> {
    const events: SseEvent<T>[] = [];
    for await (const event of parseSseStream<T>(stream)) events.push(event);
    return events;
  }

  it('parses named events with JSON payloads and ids', async () => {
    const events = await collect(
      streamOf([
        'event: meta\ndata: {"thread_id":"th_1"}\n\n',
        'event: done\nid: 4\ndata: {"text":"hi","not_found":false}\n\n',
      ]),
    );

    expect(events).toEqual([
      { event: 'meta', data: { thread_id: 'th_1' } },
      { event: 'done', id: '4', data: { text: 'hi', not_found: false } },
    ]);
  });

  it('reassembles frames split across chunks', async () => {
    const events = await collect(
      streamOf(['event: token\ndata: {"text":"Hel', 'lo"}\n\nevent: done\ndata: {"text":"Hello"}']),
    );
    expect(events).toEqual([
      { event: 'token', data: { text: 'Hello' } },
      { event: 'done', data: { text: 'Hello' } },
    ]);
  });

  it('keeps multiple data lines joined per the SSE spec', async () => {
    const events = await collect(
      streamOf(['event: note\ndata: line one\ndata: line two\n\n']),
    );
    expect(events[0]).toEqual({ event: 'note', data: 'line one\nline two' });
  });
});
