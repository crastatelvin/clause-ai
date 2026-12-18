import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge, Button, EmptyState } from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import { useChatStream, type ChatTurn } from './useChatStream';
import { emitLocate, type LocateDetail } from '../findings/locate';
import type { Clause } from '../../lib/types';

export interface ChatTabProps {
  analysisId: string;
  clauses: Clause[];
  /** Called when a citation is clicked, after the locate event is emitted. */
  onCitation?: (detail: LocateDetail) => void;
}

const SUGGESTIONS = [
  'Summarize the riskiest clauses in this contract.',
  'Which protections are missing from this agreement?',
  'What should I negotiate before signing?',
];

function UsageBadge({ turn }: { turn: ChatTurn }) {
  const prompt = turn.usage?.prompt_tokens;
  const completion = turn.usage?.completion_tokens;
  if (prompt === undefined && completion === undefined) return null;
  return (
    <span className="chat__usage mono" title="Tokens used by the local model">
      {prompt ?? 0} in · {completion ?? 0} out
    </span>
  );
}

function CitationChips({
  citations,
  clauses,
  analysisId,
  onCitation,
}: {
  citations: string[];
  clauses: Clause[];
  analysisId: string;
  onCitation?: (detail: LocateDetail) => void;
}) {
  if (citations.length === 0) return null;
  return (
    <div className="chat__citations" aria-label="Citations">
      {citations.map((id) => {
        const clause = clauses.find((item) => item.id === id);
        const label = clause?.section ?? id;
        const locate = (): void => {
          if (!clause) return;
          const detail: LocateDetail = {
            analysisId,
            charStart: clause.char_start,
            charEnd: clause.char_end,
          };
          emitLocate(detail);
          onCitation?.(detail);
        };
        return (
          <button
            key={id}
            type="button"
            className="chat__citation-chip"
            disabled={!clause}
            title={clause ? 'Show this clause in the document' : 'Clause not in this report'}
            onClick={locate}
          >
            <span aria-hidden="true">§</span> {label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Grounded chat panel.
 *
 * The transcript is server-authoritative: the `done` frame overrides streamed
 * tokens, so an ungrounded answer shows the not-found message rather than a
 * hallucination. Citations map back to report clauses and scroll the document.
 */
export function ChatTab({ analysisId, clauses, onCitation }: ChatTabProps) {
  const { turns, streaming, error, run, stop, regenerate, clearError } =
    useChatStream(analysisId);
  const [draft, setDraft] = useState('');
  const [copied, setCopied] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (typeof endRef.current?.scrollIntoView === 'function') {
      endRef.current.scrollIntoView({ block: 'end', behavior: 'smooth' });
    }
  }, [turns]);

  const submit = useCallback(() => {
    if (!draft.trim() || streaming) return;
    const question = draft;
    setDraft('');
    void run(question);
  }, [draft, run, streaming]);

  const copy = async (turn: ChatTurn): Promise<void> => {
    try {
      await navigator.clipboard?.writeText(turn.content);
      setCopied(turn.id);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      // Clipboard can be blocked; the text stays selectable in the message.
    }
  };

  return (
    <div className="chat">
      <div className="chat__transcript" aria-live="polite" aria-busy={streaming}>
        {turns.length === 0 ? (
          <div className="chat__empty">
            <EmptyState
              title="Ask about this contract"
              body="Answers are grounded in the clauses of this report and cite them."
            />
            <div className="chat__suggestions">
              <p className="chat__suggestions-label mono">Suggested questions</p>
              {SUGGESTIONS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  className="chat__suggestion"
                  onClick={() => void run(suggestion)}
                >
                  <span>{suggestion}</span>
                  <Icon name="arrow-right" size={14} />
                </button>
              ))}
            </div>
          </div>
        ) : (
          <ol className="chat__turns">
            {turns.map((turn) => (
              <li
                key={turn.id}
                className={`chat__turn chat__turn--${turn.role}`}
                data-role={turn.role}
              >
                <div className="chat__bubble">
                  {turn.content ? (
                    <p className="chat__text">{turn.content}</p>
                  ) : turn.streaming ? (
                    <p className="chat__text chat__thinking">Thinking…</p>
                  ) : null}
                  {turn.streaming ? (
                    <span className="chat__cursor" aria-hidden="true" />
                  ) : null}
                </div>

                {turn.role === 'assistant' ? (
                  <div className="chat__turn-footer">
                    <CitationChips
                      citations={turn.citations}
                      clauses={clauses}
                      analysisId={analysisId}
                      onCitation={onCitation}
                    />
                    {turn.notFound ? <Badge tone="info">Not in the document</Badge> : null}
                    <UsageBadge turn={turn} />
                    {turn.content ? (
                      <button
                        type="button"
                        className="chat__copy"
                        onClick={() => void copy(turn)}
                      >
                        {copied === turn.id ? 'Copied' : 'Copy'}
                      </button>
                    ) : null}
                  </div>
                ) : null}
              </li>
            ))}
          </ol>
        )}
        <div ref={endRef} />
      </div>

      {error ? (
        <div className="chat__error" role="alert">
          <span>{error}</span>
          <Button size="sm" onClick={regenerate}>
            Retry
          </Button>
        </div>
      ) : null}

      <div className="chat__composer">
        <label className="ui-visually-hidden" htmlFor="chat-input">
          Message
        </label>
        <textarea
          id="chat-input"
          className="chat__input"
          rows={2}
          value={draft}
          placeholder="Ask a question about this contract…"
          disabled={streaming}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault();
              submit();
            }
          }}
        />
        <div className="chat__composer-actions">
          {streaming ? (
            <Button variant="secondary" onClick={stop}>
              Stop
            </Button>
          ) : (
            <Button
              variant="primary"
              onClick={submit}
              disabled={!draft.trim()}
              leading={<Icon name="arrow-right" size={14} />}
            >
              Send
            </Button>
          )}
          {turns.length > 0 && !streaming ? (
            <Button variant="ghost" onClick={() => { clearError(); regenerate(); }}>
              Regenerate
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
