import type { CSSProperties } from 'react';
import { Badge, Card, CardBody, CardHeader, SeverityBadge } from '../../components/ui';
import { FindingCounts } from './AnalysisHeader';
import type { Dimension, DimensionScore, Report } from '../../lib/types';

export interface OverviewTabProps {
  report: Report;
}

const DIMENSION_LABEL: Record<Dimension, string> = {
  liability: 'Liability',
  termination: 'Termination',
  ip: 'IP',
  non_compete: 'Non-compete',
  dispute: 'Dispute',
  payment: 'Payment',
  confidentiality: 'Confidentiality',
  warranty: 'Warranty',
  force_majeure: 'Force majeure',
};

const GAUGE_ARC = 'M 12 88 A 76 76 0 0 1 164 88';

function RiskGauge({ score, level }: { score: number; level: string }) {
  const safe = Number.isFinite(score) ? Math.max(0, Math.min(100, score)) : 0;
  return (
    <div className="risk-gauge" role="img" aria-label={`Risk score ${safe} out of 100, ${level}`}>
      <svg viewBox="0 0 176 100" className="risk-gauge__svg" aria-hidden="true">
        <path d={GAUGE_ARC} pathLength={100} className="risk-gauge__track" />
        <path
          d={GAUGE_ARC}
          pathLength={100}
          className={`risk-gauge__value risk-gauge__value--${level.toLowerCase()}`}
          strokeDasharray="100 100"
          strokeDashoffset={100 - safe}
          style={{ '--gauge-offset': 100 - safe } as CSSProperties}
        />
      </svg>
      <div className="risk-gauge__readout">
        <span className="risk-gauge__number mono">{safe}</span>
        <span className="risk-gauge__level mono">{level}</span>
      </div>
    </div>
  );
}

function Radar({ dimensions }: { dimensions: DimensionScore[] }) {
  const points = dimensions.filter((item) => Number.isFinite(item.score));
  if (points.length < 3) {
    return (
      <ul className="radar-fallback">
        {points.map((item) => (
          <li key={item.dimension} className="radar-fallback__row">
            <span className="radar-fallback__label">
              {DIMENSION_LABEL[item.dimension] ?? item.dimension}
            </span>
            <span className="radar-fallback__bar">
              <span style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }} />
            </span>
            <span className="mono">{item.score}</span>
          </li>
        ))}
      </ul>
    );
  }

  const size = 180;
  const center = size / 2;
  const radius = center - 24;
  const angleFor = (index: number): number =>
    (Math.PI * 2 * index) / points.length - Math.PI / 2;
  const coord = (index: number, value: number): [number, number] => {
    const ratio = Math.max(0, Math.min(100, value)) / 100;
    const angle = angleFor(index);
    return [center + Math.cos(angle) * radius * ratio, center + Math.sin(angle) * radius * ratio];
  };

  const grid = [25, 50, 75, 100].map((level) =>
    points
      .map((_, index) => {
        const [x, y] = coord(index, level);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' '),
  );

  const shape = points
    .map((item, index) => {
      const [x, y] = coord(index, item.score);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');

  return (
    <svg
      viewBox={`0 0 ${size} ${size}`}
      className="radar"
      role="img"
      aria-label="Risk by dimension"
    >
      {grid.map((polygon, index) => (
        <polygon key={index} points={polygon} className="radar__grid" />
      ))}
      {points.map((item, index) => {
        const angle = angleFor(index);
        return (
          <line
            key={item.dimension}
            x1={center}
            y1={center}
            x2={center + Math.cos(angle) * radius}
            y2={center + Math.sin(angle) * radius}
            className="radar__axis"
          />
        );
      })}
      <polygon points={shape} className="radar__shape" />
      {points.map((item, index) => {
        const [x, y] = coord(index, item.score);
        return <circle key={item.dimension} cx={x} cy={y} r={2.5} className="radar__dot" />;
      })}
    </svg>
  );
}

function DimensionLegend({ dimensions }: { dimensions: DimensionScore[] }) {
  return (
    <ul className="dimension-legend">
      {dimensions.map((item) => (
        <li key={item.dimension} className="dimension-legend__item">
          <span>{DIMENSION_LABEL[item.dimension] ?? item.dimension}</span>
          <span className="mono">{item.score}</span>
        </li>
      ))}
    </ul>
  );
}

function Narrative({ report }: { report: Report }) {
  const ai = report.ai_analysis;
  if (ai.status === 'disabled') {
    return (
      <p className="field__hint">
        Model narrative is disabled for this run. The rule findings below are complete.
      </p>
    );
  }
  if (ai.status === 'error') {
    return (
      <p className="field__hint">
        The model pass failed; rule findings are unaffected.
        {ai.error ? <span className="mono"> {ai.error}</span> : null}
      </p>
    );
  }

  return (
    <div className="narrative">
      {ai.document_type && ai.document_type !== 'unknown' ? (
        <p className="narrative__type">
          Detected type: <strong>{ai.document_type}</strong>
        </p>
      ) : null}
      {ai.executive_summary ? <p>{ai.executive_summary}</p> : null}
      {ai.top_concerns.length > 0 ? (
        <div>
          <h4 className="narrative__heading">Top concerns</h4>
          <ol className="narrative__concerns">
            {ai.top_concerns.map((concern, index) => (
              <li key={`${concern.name}-${index}`}>
                <strong>{concern.name}</strong>
                {concern.why ? <span> — {concern.why}</span> : null}
                {concern.action ? (
                  <div className="narrative__action">Action: {concern.action}</div>
                ) : null}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {ai.negotiation_leverage ? (
        <p>
          <strong>Leverage: </strong>
          {ai.negotiation_leverage}
        </p>
      ) : null}
      {ai.red_flags ? (
        <p>
          <strong>Red flags: </strong>
          {ai.red_flags}
        </p>
      ) : null}
      {ai.overall_verdict ? (
        <p className="narrative__verdict">
          <strong>Verdict: </strong>
          {ai.overall_verdict}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The report overview: score, dimensions, severity counts, missing protections,
 * the model narrative, and coverage. Every optional field is guarded so a
 * partial report cannot render "undefined" or "NaN".
 */
export function OverviewTab({ report }: OverviewTabProps) {
  const coverage = report.coverage;
  const coveragePercent =
    coverage.chars_total > 0
      ? Math.round((coverage.chars_analyzed / coverage.chars_total) * 100)
      : 0;

  return (
    <div className="overview">
      <div className="overview__top">
        <Card className="overview__score">
          <CardBody>
            <RiskGauge score={report.risk_score.overall} level={report.risk_score.level} />
            <p className="overview__caption mono">Weighted rule score · 0–100</p>
            <FindingCounts report={report} />
          </CardBody>
        </Card>

        <Card className="overview__radar">
          <CardHeader title="Risk by dimension" />
          <CardBody>
            <div className="overview__radar-body">
              <Radar dimensions={report.dimensions} />
              <DimensionLegend dimensions={report.dimensions} />
            </div>
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Missing protections"
          subtitle="Clauses a contract of this type should contain."
        />
        <CardBody>
          {report.missing_clauses.length === 0 ? (
            <p className="field__hint">No expected protections were missing.</p>
          ) : (
            <ul className="missing-list">
              {report.missing_clauses.map((clause, index) => (
                <li key={`${clause.id}-${index}`} className="missing-list__item">
                  <div className="missing-list__head">
                    <span className="missing-list__name">{clause.name}</span>
                    <SeverityBadge severity={clause.importance} />
                  </div>
                  <p className="missing-list__why">{clause.rationale}</p>
                  {clause.suggested_clause ? (
                    <details className="missing-list__detail">
                      <summary>Suggested clause</summary>
                      <p>{clause.suggested_clause}</p>
                    </details>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Summary" subtitle="Generated locally from the rule findings." />
        <CardBody>
          <Narrative report={report} />
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Coverage" subtitle="How much of the document the engine read." />
        <CardBody>
          <dl className="coverage-grid">
            <div>
              <dt>Sections</dt>
              <dd className="mono">
                {coverage.sections_analyzed} / {coverage.sections_total}
              </dd>
            </div>
            <div>
              <dt>Characters</dt>
              <dd className="mono">{coveragePercent}%</dd>
            </div>
            <div>
              <dt>Strategy</dt>
              <dd className="mono">{coverage.strategy.replace('_', ' ')}</dd>
            </div>
            <div>
              <dt>Truncated</dt>
              <dd className="mono">{coverage.truncated ? 'yes' : 'no'}</dd>
            </div>
          </dl>
          {coverage.truncated ? (
            <p className="field__hint" role="status">
              <Badge tone="info">Partial</Badge> Part of the document was not read;
              findings may be incomplete.
            </p>
          ) : null}
        </CardBody>
      </Card>
    </div>
  );
}
