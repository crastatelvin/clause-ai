import { useCallback, useRef, useState } from 'react';
import { chatApi } from '../../lib/api';
import { ApiError } from '../../lib/api';

export interface ChatUsage {
  prompt_tokens?: number;
  completion_tokens?: number;
}

export interface ChatTurn {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations: string[];
  usage?: ChatUsage;
  streaming?: boolean;
  notFound?: boolean;
}

interface DonePayload {
  type?: string;
  text?: unknown;
  citations?: unknown;
  not_found?: unknown;
  usage?: unknown;
  thread_id?: unknown;
}

let counter = 0;
function nextId(prefix: string): string {
  counter += 1;
  return `${prefix}-${counter}`;
}

function asStringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
}

function asUsage(value: unknown): ChatUsage | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const record = value as Record<string, unknown>;
  const prompt = record.prompt_tokens;
  const completion = record.completion_tokens;
  return {
    prompt_tokens: typeof prompt === 'number' ? prompt : undefined,
    completion_tokens: typeof completion === 'number' ? completion : undefined,
  };
}

/**
 * Streams a grounded chat turn.
 *
 * Tokens are appended in place as they arrive, then the authoritative `done`
 * frame replaces the visible text: the server rewrites an ungrounded answer to
 * the fixed not-found message, so the streamed tokens can differ from what is
 * finally stored and shown.
 */
export function useChatStream(analysisId: string) {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [threadId, setThreadId] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const stop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setTurns((current) =>
      current.map((turn) => (turn.streaming ? { ...turn, streaming: false } : turn)),
    );
  }, []);

  const run = useCallback(
    async (question: string, options: { threadId?: string | null } = {}) => {
      const text = question.trim();
      if (!text || streaming) return;

      setError(null);
      setStreaming(true);

      const userTurn: ChatTurn = {
        id: nextId('user'),
        role: 'user',
        content: text,
        citations: [],
      };
      const assistantId = nextId('assistant');
      const assistantTurn: ChatTurn = {
        id: assistantId,
        role: 'assistant',
        content: '',
        citations: [],
        streaming: true,
      };
      setTurns((current) => [...current, userTurn, assistantTurn]);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const events = await chatApi.stream(
          analysisId,
          { message: text, thread_id: options.threadId ?? threadId },
          controller.signal,
        );

        for await (const event of events) {
          if (event.event === 'meta') {
            const data = event.data as { thread_id?: unknown };
            if (typeof data.thread_id === 'string') setThreadId(data.thread_id);
          } else if (event.event === 'token') {
            const data = event.data as { text?: unknown };
            const token = typeof data.text === 'string' ? data.text : '';
            if (token) {
              setTurns((current) =>
                current.map((turn) =>
                  turn.id === assistantId
                    ? { ...turn, content: turn.content + token }
                    : turn,
                ),
              );
            }
          } else if (event.event === 'usage') {
            const usage = asUsage((event.data as { usage?: unknown }).usage);
            if (usage) {
              setTurns((current) =>
                current.map((turn) => (turn.id === assistantId ? { ...turn, usage } : turn)),
              );
            }
          } else if (event.event === 'error') {
            const message = (event.data as { error?: unknown }).error;
            setError(typeof message === 'string' ? message : 'The model stream failed.');
          } else if (event.event === 'done') {
            const data = event.data as DonePayload;
            const finalText = typeof data.text === 'string' ? data.text : null;
            const citations = asStringArray(data.citations);
            const usage = asUsage(data.usage);
            const notFound = data.not_found === true;
            setTurns((current) =>
              current.map((turn) =>
                turn.id === assistantId
                  ? {
                      ...turn,
                      content: finalText ?? turn.content,
                      citations,
                      notFound,
                      usage: usage ?? turn.usage,
                      streaming: false,
                    }
                  : turn,
              ),
            );
          }
        }

        setTurns((current) =>
          current.map((turn) => (turn.streaming ? { ...turn, streaming: false } : turn)),
        );
      } catch (caught) {
        if (controller.signal.aborted) {
          setTurns((current) =>
            current.map((turn) => (turn.streaming ? { ...turn, streaming: false } : turn)),
          );
        } else {
          const message =
            caught instanceof ApiError
              ? caught.message
              : 'The chat request failed. Check the local engine and retry.';
          setError(message);
          setTurns((current) =>
            current.map((turn) =>
              turn.id === assistantId ? { ...turn, streaming: false } : turn,
            ),
          );
        }
      } finally {
        abortRef.current = null;
        setStreaming(false);
      }
    },
    [analysisId, streaming, threadId],
  );

  const clearError = useCallback(() => setError(null), []);

  const regenerate = useCallback(() => {
    const lastUser = [...turns].reverse().find((turn) => turn.role === 'user');
    if (!lastUser) return;
    // Drop everything after the last user turn and ask again.
    const index = turns.findIndex((turn) => turn.id === lastUser.id);
    setTurns(turns.slice(0, index));
    setError(null);
    void run(lastUser.content, { threadId });
  }, [run, threadId, turns]);

  return { turns, streaming, error, threadId, run, stop, regenerate, clearError };
}
