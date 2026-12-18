import { useMemo, useState } from 'react';
import { Badge, Button, EmptyState, SeverityBadge } from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import { emitLocate } from './locate';
import type { Dimension, RiskFinding, Severity } from '../../lib/types';

export interface FindingsTabProps {
  analysisId: string;
  findings: RiskFinding[];
}

type SeverityFilter = 'all' | Severity;
type SortKey = 'severity' | 'confidence' | 'position';

const SEVERITY_RANK: Record<Severity, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

const DIMENSION_LABEL: Record<Dimension, string> = {
  liability: 'Liability',
  termination: 'Termination',
  ip: 'Intellectual property',
  non_compete: 'Non-compete',
  dispute: 'Dispute',
  payment: 'Payment',
  confidentiality: 'Confidentiality',
  warranty: 'Warranty',
  force_majeure: 'Force majeure',
};

const SEVERITY_FILTERS: Array<{ value: SeverityFilter; label: string }> = [
  { value: 'all', label: 'All severities' },
  { value: 'critical', label: 'Critical' },
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
];

const SORT_OPTIONS: Array<{ value: SortKey; label: string }> = [
  { value: 'severity', label: 'Severity' },
  { value: 'confidence', label: 'Confidence' },
  { value: 'position', label: 'Position in document' },
];

function matchesSearch(finding: RiskFinding, needle: string): boolean {
  if (!needle) return true;
  const haystack = [
    finding.name,
    finding.explanation,
    finding.recommendation,
    finding.evidence.excerpt,
    finding.legal_basis ?? '',
    ...finding.tags,
  ]
    .join(' ')
    .toLowerCase();
  return haystack.includes(needle);
}

export function sortFindings(findings: RiskFinding[], key: SortKey): RiskFinding[] {
  const sorted = [...findings];
  switch (key) {
    case 'confidence':
      return sorted.sort((a, b) => b.confidence - a.confidence);
    case 'position':
      return sorted.sort((a, b) => a.evidence.char_start - b.evidence.char_start);
    case 'severity':
    default:
      return sorted.sort(
        (a, b) =>
          SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] ||
          b.confidence - a.confidence,
      );
  }
}

export function filterFindings(
  findings: RiskFinding[],
  severity: SeverityFilter,
  dimension: string,
  query: string,
): RiskFinding[] {
  const needle = query.trim().toLowerCase();
  return findings.filter(
    (finding) =>
      (severity === 'all' || finding.severity === severity) &&
      (dimension === 'all' || finding.dimension === dimension) &&
      matchesSearch(finding, needle),
  );
}

function FindingCard({
  finding,
  analysisId,
  index,
}: {
  finding: RiskFinding;
  analysisId: string;
  index: number;
}) {
  const locate = (): void => {
    emitLocate({
      analysisId,
      charStart: finding.evidence.char_start,
      charEnd: finding.evidence.char_end,
    });
  };

  return (
    <details className={`finding-card finding-card--${finding.severity}`}>
      <summary className="finding-card__summary">
        <span className="finding-card__index mono">{String(index + 1).padStart(2, '0')}</span>
        <SeverityBadge severity={finding.severity} />
        <span className="finding-card__name">{finding.name}</span>
        <span className="finding-card__dimension">
          {DIMENSION_LABEL[finding.dimension] ?? finding.dimension}
        </span>
        <span className="finding-card__confidence mono">
          {Math.round(finding.confidence * 100)}%
        </span>
        <span className="finding-card__source mono">{finding.source}</span>
        <span className="finding-card__chevron" aria-hidden="true">
          <Icon name="chevron-down" size={15} />
        </span>
      </summary>

      <div className="finding-card__body">
        <blockquote className="finding-card__evidence">
          <p>{finding.evidence.excerpt}</p>
          <footer className="finding-card__evidence-footer">
            <span className="mono">
              chars {finding.evidence.char_start}–{finding.evidence.char_end}
            </span>
            <Button size="sm" onClick={locate}>
              Locate in document
            </Button>
          </footer>
        </blockquote>

        <div className="finding-card__text">
          <p>{finding.explanation}</p>
          <div className="finding-card__recommendation">
            <strong>Recommendation: </strong>
            {finding.recommendation}
          </div>
          {finding.legal_basis ? (
            <p className="finding-card__basis">
              <strong>Basis: </strong>
              {finding.legal_basis}
            </p>
          ) : null}
        </div>

        {finding.tags.length > 0 ? (
          <div className="finding-card__tags">
            {finding.tags.map((tag) => (
              <Badge key={tag}>{tag}</Badge>
            ))}
          </div>
        ) : null}
      </div>
    </details>
  );
}

/**
 * The findings explorer: filter by severity and dimension, search the text,
 * sort, and inspect each risk. Cards are native disclosures, so expanding one
 * with Enter or Space works without custom key handling.
 */
export function FindingsTab({ analysisId, findings }: FindingsTabProps) {
  const [severity, setSeverity] = useState<SeverityFilter>('all');
  const [dimension, setDimension] = useState('all');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<SortKey>('severity');

  const dimensions = useMemo(() => {
    const seen = new Set<string>();
    for (const finding of findings) seen.add(finding.dimension);
    return [...seen].sort();
  }, [findings]);

  const visible = useMemo(
    () => sortFindings(filterFindings(findings, severity, dimension, query), sort),
    [findings, severity, dimension, query, sort],
  );

  if (findings.length === 0) {
    return (
      <EmptyState
        title="No risk findings"
        body="The rules found no flagged clauses in this document."
      />
    );
  }

  return (
    <div className="findings">
      <div className="findings__toolbar">
      <div className="findings__controls">
        <div className="field findings__select">
          <label className="ui-visually-hidden" htmlFor="findings-severity">
            Filter by severity
          </label>
          <select
            id="findings-severity"
            className="select"
            value={severity}
            onChange={(event) => setSeverity(event.target.value as SeverityFilter)}
          >
            {SEVERITY_FILTERS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="field findings__select">
          <label className="ui-visually-hidden" htmlFor="findings-dimension">
            Filter by dimension
          </label>
          <select
            id="findings-dimension"
            className="select"
            value={dimension}
            onChange={(event) => setDimension(event.target.value)}
          >
            <option value="all">All dimensions</option>
            {dimensions.map((item) => (
              <option key={item} value={item}>
                {DIMENSION_LABEL[item as Dimension] ?? item}
              </option>
            ))}
          </select>
        </div>

        <div className="field findings__search">
          <label className="ui-visually-hidden" htmlFor="findings-search">
            Search findings
          </label>
          <Icon name="search" size={15} />
          <input
            id="findings-search"
            className="input"
            type="search"
            placeholder="Search findings…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>

        <div className="field findings__select">
          <label className="ui-visually-hidden" htmlFor="findings-sort">
            Sort findings
          </label>
          <select
            id="findings-sort"
            className="select"
            value={sort}
            onChange={(event) => setSort(event.target.value as SortKey)}
          >
            {SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      </div>
      <div className="findings__meta">
        <p className="findings__count mono" role="status">
          {visible.length} of {findings.length} findings
        </p>
        <span className="findings__hint">Select any finding to expand evidence and guidance.</span>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          title="No matching findings"
          body="No finding matches the current filters."
          action={
            <Button
              onClick={() => {
                setSeverity('all');
                setDimension('all');
                setQuery('');
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <ol className="findings__list">
          {visible.map((finding, index) => (
            <li key={finding.id}>
              <FindingCard finding={finding} analysisId={analysisId} index={index} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
