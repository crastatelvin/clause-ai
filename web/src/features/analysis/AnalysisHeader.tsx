import { useState } from 'react';
import { Badge, Button, SeverityBadge } from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import { useToast } from '../../app/ToastProvider';
import type { Report, RiskLevel } from '../../lib/types';
import { downloadReport } from './export';
import { EXPORT_FORMATS, type ExportFormat } from './types';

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

/**
 * Sticky report header: score, level, provenance, and the primary actions.
 * Exports fetch the rendered file and toast the outcome, so a failed export is
 * reported instead of silently opening an error page.
 */
export function AnalysisHeader({ report, onRerun, rerunning }: AnalysisHeaderProps) {
  const toast = useToast();
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const score = report.risk_score;
  const severity = levelToSeverity(score.level);

  const exportAs = async (format: ExportFormat): Promise<void> => {
    setExporting(format);
    try {
      await downloadReport(report.analysis_id, format);
      toast.push(`${format.toUpperCase()} export ready.`, { tone: 'success' });
    } catch {
      toast.push(`The ${format.toUpperCase()} export failed.`, { tone: 'error' });
    } finally {
      setExporting(null);
    }
  };

  return (
    <header className="analysis-header">
      <div className="analysis-header__summary">
        <div className="analysis-header__score">
          <div className="analysis-header__score-ring" aria-hidden="true">
            <svg viewBox="0 0 60 60">
              <circle cx="30" cy="30" r="25" className="analysis-header__score-track" />
              <circle
                cx="30"
                cy="30"
                r="25"
                className={`analysis-header__score-arc analysis-header__score-arc--${severity}`}
                pathLength={100}
                strokeDasharray="100 100"
                strokeDashoffset={100 - Math.max(0, Math.min(100, score.overall))}
              />
            </svg>
            <span className="analysis-header__score-value mono">{score.overall}</span>
          </div>
          <span className="analysis-header__score-label mono">/ 100 risk</span>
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
        <div className="analysis-header__exports" aria-label="Export report">
          {EXPORT_FORMATS.map((item) => (
            <Button
              key={item.format}
              variant="ghost"
              size="sm"
              loading={exporting === item.format}
              disabled={exporting !== null && exporting !== item.format}
              onClick={() => void exportAs(item.format)}
            >
              {item.label}
            </Button>
          ))}
        </div>
        <Button
          variant="secondary"
          size="sm"
          loading={rerunning}
          leading={<Icon name="refresh" size={14} />}
          onClick={onRerun}
        >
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
