import { Badge, Button, SeverityBadge } from '../../components/ui';
import type { Report, RiskLevel } from '../../lib/types';
import { analysesApi } from '../../lib/api';

export interface AnalysisHeaderProps {
  report: Report;
  onRerun: () => void;
  rerunning: boolean;
}

function levelToSeverity(level: RiskLevel) {
  switch (level) {
    case 'CRITICAL':
      return 'critical' as const;
    case 'HIGH':
      return 'high' as const;
    case 'MEDIUM':
      return 'medium' as const;
    case 'LOW':
      return 'low' as const;
  }
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

const EXPORT_FORMATS = [
  { format: 'pdf', label: 'PDF' },
  { format: 'docx', label: 'DOCX' },
  { format: 'md', label: 'Markdown' },
  { format: 'json', label: 'JSON' },
] as const;

/**
 * Sticky report header: score, level, provenance, and the primary actions.
 * Export uses real download links so the browser handles the file.
 */
export function AnalysisHeader({ report, onRerun, rerunning }: AnalysisHeaderProps) {
  const score = report.risk_score;
  const severity = levelToSeverity(score.level);

  return (
    <header className="analysis-header">
      <div className="analysis-header__summary">
        <div className="analysis-header__score">
          <span className="analysis-header__score-value mono">{score.overall}</span>
          <span className="analysis-header__score-label mono">/ 100</span>
        </div>
        <div className="analysis-header__meta">
          <div className="analysis-header__title-row">
            <h1 className="serif analysis-header__title">
              {report.document.filename}
            </h1>
            <SeverityBadge severity={severity} />
          </div>
          <p className="analysis-header__subtitle">
            {score.explanation}
          </p>
          <p className="analysis-header__provenance mono">
            {report.provenance.model} · {report.options.jurisdiction} ·{' '}
            {report.provenance.rules_version} · {formatDate(report.provenance.generated_at)}
          </p>
        </div>
      </div>

      <div className="analysis-header__actions">
        <div className="analysis-header__exports">
          {EXPORT_FORMATS.map((item) => (
            <a
              key={item.format}
              className="ui-btn ui-btn--ghost ui-btn--sm"
              href={analysesApi.exportUrl(report.analysis_id, item.format)}
              download
            >
              {item.label}
            </a>
          ))}
        </div>
        <Button variant="secondary" size="sm" loading={rerunning} onClick={onRerun}>
          Re-run
        </Button>
      </div>
    </header>
  );
}

export interface FindingCountsProps {
  report: Report;
}

/** A compact severity tally used under the header and in the overview. */
export function FindingCounts({ report }: FindingCountsProps) {
  const { counts } = report.risk_score;
  const entries: Array<{ key: keyof typeof counts; label: string }> = [
    { key: 'critical', label: 'Critical' },
    { key: 'high', label: 'High' },
    { key: 'medium', label: 'Medium' },
    { key: 'low', label: 'Low' },
  ];
  return (
    <ul className="finding-counts" aria-label="Findings by severity">
      {entries.map((entry) => (
        <li key={entry.key} className="finding-counts__item">
          <Badge tone={entry.key}>{counts[entry.key]}</Badge>
          <span className="finding-counts__label">{entry.label}</span>
        </li>
      ))}
    </ul>
  );
}
