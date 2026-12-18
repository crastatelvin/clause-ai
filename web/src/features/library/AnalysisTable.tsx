import type { AnalysisSummary } from '../../lib/types';
import { Badge, SeverityBadge } from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import type { Severity } from '../../lib/types';

export interface AnalysisTableProps {
  items: AnalysisSummary[];
  documentNames: Map<string, string>;
  onOpen: (analysis: AnalysisSummary) => void;
  onDelete: (analysis: AnalysisSummary) => void;
}

const STATUS_LABEL: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Complete',
  failed: 'Failed',
  cancelled: 'Cancelled',
};

function statusTone(status: string): 'neutral' | 'info' | 'low' | 'critical' {
  if (status === 'succeeded') return 'low';
  if (status === 'failed') return 'critical';
  if (status === 'running' || status === 'queued') return 'info';
  return 'neutral';
}

function formatDate(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function levelToSeverity(level: string | null): Severity | null {
  switch ((level ?? '').toUpperCase()) {
    case 'CRITICAL':
      return 'critical';
    case 'HIGH':
      return 'high';
    case 'MEDIUM':
      return 'medium';
    case 'LOW':
      return 'low';
    default:
      return null;
  }
}

export function AnalysisTable({
  items,
  documentNames,
  onOpen,
  onDelete,
}: AnalysisTableProps) {
  return (
    <table className="library-table">
      <caption className="ui-visually-hidden">Analyses</caption>
      <thead>
        <tr>
          <th scope="col">Document</th>
          <th scope="col">Status</th>
          <th scope="col">Risk</th>
          <th scope="col">Created</th>
          <th scope="col">
            <span className="ui-visually-hidden">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {items.map((analysis) => {
          const severity = levelToSeverity(analysis.risk_level);
          const name = documentNames.get(analysis.document_id) ?? analysis.document_id;
          const score =
            analysis.risk_score === null
              ? null
              : Math.max(0, Math.min(100, analysis.risk_score));
          return (
            <tr key={analysis.id}>
              <td>
                <div className="library-table__doc">
                  <span className="library-table__doc-icon" aria-hidden="true">
                    <Icon name="file" size={16} />
                  </span>
                  <div>
                    <button
                      type="button"
                      className="library-table__open"
                      onClick={() => onOpen(analysis)}
                    >
                      {name}
                    </button>
                    <span className="library-table__id mono">{analysis.id}</span>
                  </div>
                </div>
              </td>
              <td>
                <Badge tone={statusTone(analysis.status)}>
                  {STATUS_LABEL[analysis.status] ?? analysis.status}
                </Badge>
              </td>
              <td>
                {score === null ? (
                  <span className="library-table__muted">—</span>
                ) : (
                  <span className="library-table__risk">
                    <span className="library-table__risk-score mono">{score}</span>
                    <span className="library-table__risk-meta">
                      {severity ? <SeverityBadge severity={severity} /> : null}
                      <span className="risk-meter" aria-hidden="true">
                        <span
                          className={`risk-meter__fill risk-meter__fill--${severity ?? 'low'}`}
                          style={{ width: `${score}%` }}
                        />
                      </span>
                    </span>
                  </span>
                )}
              </td>
              <td className="library-table__muted library-table__date">
                {formatDate(analysis.created_at)}
              </td>
              <td className="library-table__actions">
                <button
                  type="button"
                  className="ui-btn ui-btn--ghost ui-btn--sm"
                  onClick={() => onOpen(analysis)}
                >
                  Open
                  <Icon name="arrow-right" size={13} />
                </button>
                <button
                  type="button"
                  className="ui-btn ui-btn--ghost ui-btn--sm library-table__delete"
                  onClick={() => onDelete(analysis)}
                >
                  Delete
                </button>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
