import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Button, EmptyState } from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import { onLocate, type LocateDetail } from '../findings/locate';
import type { Clause, RiskFinding, Section, Severity } from '../../lib/types';

export interface DocumentViewerProps {
  analysisId: string;
  clauses: Clause[];
  sections: Section[];
  findings: RiskFinding[];
  /** A span to focus on mount, e.g. after a chat citation navigation. */
  initialLocate?: LocateDetail;
}

interface Range {
  start: number;
  end: number;
  kind: 'risk' | 'search';
  severity?: Severity;
  findingId?: string;
}

const MAX_SEARCH_HITS = 500;

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

/** Split a block into runs, each carrying the highlight classes that cover it. */
function renderRuns(text: string, ranges: Range[]): ReactNode[] {
  if (ranges.length === 0) return [text];

  const boundaries = new Set<number>([0, text.length]);
  for (const range of ranges) {
    boundaries.add(clamp(range.start, 0, text.length));
    boundaries.add(clamp(range.end, 0, text.length));
  }
  const ordered = [...boundaries].sort((a, b) => a - b);
  const runs: ReactNode[] = [];

  for (let index = 0; index < ordered.length - 1; index += 1) {
    const start = ordered[index] as number;
    const end = ordered[index + 1] as number;
    if (end <= start) continue;
    const slice = text.slice(start, end);
    const covering = ranges.filter((range) => range.start < end && range.end > start);
    if (covering.length === 0) {
      runs.push(slice);
      continue;
    }
    const risk = covering.find((range) => range.kind === 'risk');
    const classes = ['doc-mark'];
    if (risk) classes.push('doc-mark--risk', `doc-mark--${risk.severity ?? 'high'}`);
    if (covering.some((range) => range.kind === 'search')) classes.push('doc-mark--search');
    runs.push(
      <mark
        key={`${start}-${end}`}
        data-finding-id={risk?.findingId}
        className={classes.join(' ')}
      >
        {slice}
      </mark>,
    );
  }
  return runs;
}

/**
 * Full-document viewer.
 *
 * The report carries clauses that tile the source with exact character spans,
 * so each clause renders as a block and global risk spans are projected onto
 * it. Highlighting is therefore exact rather than fuzzy matching.
 *
 * Long documents stay responsive because blocks use CSS `content-visibility`,
 * so off-screen sections are not laid out until they are near the viewport.
 */
export function DocumentViewer({
  analysisId,
  clauses,
  sections,
  findings,
  initialLocate,
}: DocumentViewerProps) {
  const [query, setQuery] = useState('');
  const [activeHit, setActiveHit] = useState(0);
  const [flashing, setFlashing] = useState<string | null>(null);
  const blockRefs = useRef(new Map<string, HTMLElement>());
  const flashTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const orderedClauses = useMemo(
    () => [...clauses].sort((a, b) => a.char_start - b.char_start),
    [clauses],
  );

  const sectionEntries = useMemo(() => {
    const byName = new Map<string, { name: string; start: number; end: number; risks: number }>();
    for (const clause of orderedClauses) {
      const name = clause.section ?? 'Document';
      const entry = byName.get(name);
      if (entry) {
        entry.start = Math.min(entry.start, clause.char_start);
        entry.end = Math.max(entry.end, clause.char_end);
      } else {
        byName.set(name, {
          name,
          start: clause.char_start,
          end: clause.char_end,
          risks: 0,
        });
      }
    }
    for (const entry of byName.values()) {
      entry.risks = findings.filter(
        (finding) =>
          finding.evidence.char_start < entry.end &&
          finding.evidence.char_end > entry.start,
      ).length;
    }
    return [...byName.values()].sort((a, b) => a.start - b.start);
  }, [orderedClauses, findings]);

  const searchRanges = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (needle.length < 2) return { byClause: new Map<string, Range[]>(), total: 0 };
    const byClause = new Map<string, Range[]>();
    let total = 0;
    for (const clause of orderedClauses) {
      const text = clause.text.toLowerCase();
      const local: Range[] = [];
      let cursor = text.indexOf(needle);
      while (cursor !== -1 && total < MAX_SEARCH_HITS) {
        local.push({ start: cursor, end: cursor + needle.length, kind: 'search' });
        total += 1;
        cursor = text.indexOf(needle, cursor + needle.length);
      }
      if (local.length) byClause.set(clause.id, local);
    }
    return { byClause, total };
  }, [orderedClauses, query]);

  const focusBlock = (clause: Clause): void => {
    const node = blockRefs.current.get(clause.id);
    if (!node) return;
    if (typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    setFlashing(clause.id);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlashing(null), 1600);
  };

  // The findings tab and citation chips drive the viewer through this event.
  useEffect(() => {
    return onLocate((detail) => {
      if (detail.analysisId !== analysisId) return;
      const clause = orderedClauses.find(
        (item) => item.char_start <= detail.charStart && item.char_end >= detail.charEnd,
      );
      if (clause) focusBlock(clause);
    });
  }, [analysisId, orderedClauses]);

  // A citation can navigate here with a span to focus on mount.
  useEffect(() => {
    if (!initialLocate || initialLocate.analysisId !== analysisId) return;
    const clause = orderedClauses.find(
      (item) =>
        item.char_start <= initialLocate.charStart &&
        item.char_end >= initialLocate.charEnd,
    );
    if (!clause) return;
    const node = blockRefs.current.get(clause.id);
    if (node && typeof node.scrollIntoView === 'function') {
      node.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    setFlashing(clause.id);
    if (flashTimer.current) clearTimeout(flashTimer.current);
    flashTimer.current = setTimeout(() => setFlashing(null), 1600);
  }, [analysisId, initialLocate, orderedClauses]);

  useEffect(() => {
    return () => {
      if (flashTimer.current) clearTimeout(flashTimer.current);
    };
  }, []);

  if (orderedClauses.length === 0) {
    return (
      <EmptyState
        title="No document text"
        body="This report was stored without clause text. Re-run the analysis to populate it."
      />
    );
  }

  const scrollToSection = (name: string): void => {
    const clause = orderedClauses.find((item) => (item.section ?? 'Document') === name);
    if (clause) focusBlock(clause);
  };

  const goToHit = (direction: 1 | -1): void => {
    if (searchRanges.total === 0) return;
    const next = (activeHit + direction + searchRanges.total) % searchRanges.total;
    setActiveHit(next);
    const marks = document.querySelectorAll('.doc-mark--search');
    const target = marks[next];
    if (target && typeof target.scrollIntoView === 'function') {
      target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  };

  return (
    <div className="doc-viewer">
      <div className="doc-viewer__toolbar">
        <div className="field doc-viewer__search">
          <label className="ui-visually-hidden" htmlFor="doc-search">
            Search the document
          </label>
          <Icon name="search" size={16} />
          <input
            id="doc-search"
            className="input"
            type="search"
            placeholder="Search document…"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveHit(0);
            }}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                goToHit(1);
              }
            }}
          />
        </div>
        <div className="doc-viewer__hits" role="status">
          {query.trim().length >= 2 ? (
            <>
              <span className="mono">
                {searchRanges.total === 0 ? 'No matches' : `${activeHit + 1} / ${searchRanges.total}`}
              </span>
              <Button size="sm" onClick={() => goToHit(-1)} disabled={searchRanges.total === 0}>
                Previous
              </Button>
              <Button size="sm" onClick={() => goToHit(1)} disabled={searchRanges.total === 0}>
                Next
              </Button>
            </>
          ) : (
            <span className="mono field__hint">Type at least two characters</span>
          )}
        </div>
      </div>

      <div className="doc-viewer__layout">
        <nav className="doc-minimap" aria-label="Sections">
          <p className="doc-minimap__title mono">Sections</p>
          <ul className="doc-minimap__list">
            {sectionEntries.map((entry) => {
              const density =
                entry.risks > 0
                  ? Math.min(1, entry.risks / Math.max(1, findings.length))
                  : 0;
              return (
                <li key={entry.name}>
                  <button
                    type="button"
                    className="doc-minimap__item"
                    onClick={() => scrollToSection(entry.name)}
                    title={`${entry.risks} risk${entry.risks === 1 ? '' : 's'}`}
                  >
                    <span
                      className="doc-minimap__density"
                      style={{ opacity: 0.15 + density * 0.85 }}
                      aria-hidden="true"
                    />
                    <span className="doc-minimap__label">{entry.name}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <article className="doc-viewer__text" aria-label="Document text">
          {orderedClauses.map((clause, index) => {
            const previous = index > 0 ? orderedClauses[index - 1] : undefined;
            const showHeading =
              !previous || (previous.section ?? 'Document') !== (clause.section ?? 'Document');

            const riskRanges: Range[] = findings
              .filter(
                (finding) =>
                  finding.evidence.char_start < clause.char_end &&
                  finding.evidence.char_end > clause.char_start,
              )
              .map(
                (finding): Range => ({
                  start: clamp(
                    finding.evidence.char_start - clause.char_start,
                    0,
                    clause.text.length,
                  ),
                  end: clamp(
                    finding.evidence.char_end - clause.char_start,
                    0,
                    clause.text.length,
                  ),
                  kind: 'risk',
                  severity: finding.severity,
                  findingId: finding.id,
                }),
              )
              .filter((range) => range.end > range.start);

            const search = searchRanges.byClause.get(clause.id) ?? [];
            const ranges = [...riskRanges, ...search];

            return (
              <div key={`${clause.id}-${index}`} className="doc-block-wrap">
                {showHeading ? (
                  <h3 className="doc-heading serif" id={`section-${clause.char_start}`}>
                    {clause.section ?? 'Document'}
                    {clause.page ? (
                      <span className="doc-heading__page mono">p. {clause.page}</span>
                    ) : null}
                  </h3>
                ) : null}
                <p
                  ref={(node) => {
                    if (node) blockRefs.current.set(clause.id, node);
                    else blockRefs.current.delete(clause.id);
                  }}
                  data-clause-id={clause.id}
                  className={`doc-block${flashing === clause.id ? ' is-flash' : ''}`}
                  data-testid={`clause-${clause.id}`}
                >
                  {renderRuns(clause.text, ranges)}
                </p>
              </div>
            );
          })}
        </article>
      </div>

      <div className="doc-viewer__footer">
        <div className="doc-viewer__legend" aria-label="Highlight legend">
          <span><mark className="doc-mark doc-mark--critical">Critical</mark></span>
          <span><mark className="doc-mark doc-mark--high">High</mark></span>
          <span><mark className="doc-mark doc-mark--medium">Medium</mark></span>
          <span><mark className="doc-mark doc-mark--low">Low</mark></span>
        </div>
        <p className="doc-viewer__note mono">
          {orderedClauses.length} clauses · {sections.length} sections ·{' '}
          {findings.length} highlighted findings
        </p>
      </div>
    </div>
  );
}

