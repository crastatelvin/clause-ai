import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Button, Card, CardBody, CardHeader, EmptyState, SeverityBadge } from '../components/ui';
import { Icon } from '../components/ui/Icon';
import { useCompletedAnalyses, useReport } from '../features/compare/hooks';
import { compareReports, type Comparison, type RiskDelta } from '../features/compare/compare';
import { useDocumentIndex } from '../features/library/hooks';
import type { Severity } from '../lib/types';

const SEVERITY_ORDER: Severity[] = ['critical', 'high', 'medium', 'low'];

function severityOf(value: Severity | null): Severity {
  return value ?? 'low';
}

function RiskRow({ delta }: { delta: RiskDelta }) {
  const left = delta.leftSeverity;
  const right = delta.rightSeverity;
  return (
    <li className="compare-risk">
      <SeverityBadge severity={severityOf(right ?? left)} />
      <span className="compare-risk__name">{delta.name}</span>
      <span className="compare-risk__change mono">
        {left ?? '—'} → {right ?? '—'}
      </span>
      {delta.escalated ? <Badge tone="critical">Escalated</Badge> : null}
    </li>
  );
}

function ComparisonView({ comparison }: { comparison: Comparison }) {
  const { score } = comparison;
  const direction = score.delta === 0 ? 'unchanged' : score.improved ? 'improved' : 'worse';

  return (
    <div className="compare">
      <Card>
        <CardBody>
          <div className="compare-score">
            <div>
              <p className="mono eyebrow">Before</p>
              <p className="compare-score__value mono">{score.left}</p>
              <p className="mono field__hint">{comparison.left.document.filename}</p>
            </div>
            <div className={`compare-score__delta compare-score__delta--${direction}`}>
              <span className="mono">
                {score.delta > 0 ? '+' : ''}
                {score.delta}
              </span>
              <span className="field__hint">
                {score.levelChanged ? `${score.leftLevel} → ${score.rightLevel}` : direction}
              </span>
            </div>
            <div>
              <p className="mono eyebrow">After</p>
              <p className="compare-score__value mono">{score.right}</p>
              <p className="mono field__hint">{comparison.right.document.filename}</p>
            </div>
          </div>
        </CardBody>
      </Card>

      <div className="compare__grid">
        <Card>
          <CardHeader
            title="New risks"
            subtitle="Present after the change, not before."
            actions={<Badge tone="critical">{comparison.newRisks.length}</Badge>}
          />
          <CardBody>
            {comparison.newRisks.length === 0 ? (
              <p className="field__hint">No new risks.</p>
            ) : (
              <ul className="compare-list">
                {comparison.newRisks.map((delta) => (
                  <RiskRow key={delta.key} delta={delta} />
                ))}
              </ul>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Resolved risks"
            subtitle="Gone or fixed after the change."
            actions={<Badge tone="low">{comparison.resolvedRisks.length}</Badge>}
          />
          <CardBody>
            {comparison.resolvedRisks.length === 0 ? (
              <p className="field__hint">No resolved risks.</p>
            ) : (
              <ul className="compare-list">
                {comparison.resolvedRisks.map((delta) => (
                  <RiskRow key={delta.key} delta={delta} />
                ))}
              </ul>
            )}
          </CardBody>
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Changed severity"
          subtitle="The same risk, at a different level."
          actions={<Badge tone="info">{comparison.changedRisks.length}</Badge>}
        />
        <CardBody>
          {comparison.changedRisks.length === 0 ? (
            <p className="field__hint">No severity changes.</p>
          ) : (
            <ul className="compare-list">
              {comparison.changedRisks.map((delta) => (
                <RiskRow key={delta.key} delta={delta} />
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader title="Missing protections" subtitle="Gaps added or closed." />
        <CardBody>
          {comparison.missing.length === 0 ? (
            <p className="field__hint">No protection gaps changed.</p>
          ) : (
            <ul className="compare-list">
              {comparison.missing.map((delta) => (
                <li key={`${delta.status}-${delta.name}`} className="compare-risk">
                  <Badge tone={delta.status === 'added' ? 'high' : 'low'}>
                    {delta.status === 'added' ? 'New gap' : 'Closed gap'}
                  </Badge>
                  <span className="compare-risk__name">{delta.name}</span>
                  <SeverityBadge severity={delta.importance} />
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>
    </div>
  );
}

export default function ComparePage() {
  const [params, setParams] = useSearchParams();
  const leftId = params.get('a');
  const rightId = params.get('b');

  const analyses = useCompletedAnalyses();
  const documents = useDocumentIndex(analyses.isSuccess);
  const left = useReport(leftId);
  const right = useReport(rightId);

  const names = useMemo(() => {
    const map = new Map<string, string>();
    documents.data?.forEach((document, id) => map.set(id, document.filename ?? id));
    return map;
  }, [documents.data]);

  const comparison = useMemo(() => {
    if (left.data && right.data) return compareReports(left.data, right.data);
    return null;
  }, [left.data, right.data]);

  const setSide = (side: 'a' | 'b', value: string): void => {
    const next = new URLSearchParams(params);
    if (value) next.set(side, value);
    else next.delete(side);
    setParams(next, { replace: true });
  };

  const options = analyses.data?.items ?? [];

  if (analyses.isPending) {
    return <p className="field__hint">Loading analyses…</p>;
  }

  if (analyses.isError) {
    return (
      <EmptyState
        tone="error"
        title="Could not load analyses"
        action={<Button onClick={() => void analyses.refetch()}>Retry</Button>}
      />
    );
  }

  if (options.length < 2) {
    return (
      <EmptyState
        title="Not enough analyses to compare"
        body="Analyze two versions of a contract to see what changed in the risk profile."
        action={
          <Link className="btn btn-primary" to="/upload">
            New analysis
          </Link>
        }
      />
    );
  }

  return (
    <section aria-labelledby="compare-heading">
      <header className="page-header page-header--hero">
        <div>
          <p className="eyebrow">Compare</p>
          <h1 id="compare-heading" className="serif page-header__title">
            Contract versions
          </h1>
          <p className="page-header__subtitle">
            See which risks appeared, resolved, or changed severity.
          </p>
        </div>
        <span className="page-header__pill">
          <Icon name="compare" size={14} />
          Version diff
        </span>
      </header>

      <Card className="compare-picker-card">
        <CardBody>
          <div className="compare-picker">
            <div className="field compare-picker__side">
              <label className="field__label" htmlFor="compare-left">
                <span className="compare-picker__badge mono">A</span>
                Before
              </label>
              <div className="select-wrap">
                <select
                  id="compare-left"
                  className="select"
                  value={leftId ?? ''}
                  onChange={(event) => setSide('a', event.target.value)}
                >
                  <option value="">Choose an analysis…</option>
                  {options.map((item) => (
                    <option key={item.id} value={item.id}>
                      {names.get(item.document_id) ?? item.id} · {item.risk_score ?? '—'}
                    </option>
                  ))}
                </select>
                <Icon name="chevron-down" size={14} />
              </div>
            </div>

            <span className="compare-picker__swap" aria-hidden="true">
              <Icon name="compare" size={17} />
            </span>

            <div className="field compare-picker__side">
              <label className="field__label" htmlFor="compare-right">
                <span className="compare-picker__badge compare-picker__badge--after mono">B</span>
                After
              </label>
              <div className="select-wrap">
                <select
                  id="compare-right"
                  className="select"
                  value={rightId ?? ''}
                  onChange={(event) => setSide('b', event.target.value)}
                >
                  <option value="">Choose an analysis…</option>
                  {options.map((item) => (
                    <option key={item.id} value={item.id}>
                      {names.get(item.document_id) ?? item.id} · {item.risk_score ?? '—'}
                    </option>
                  ))}
                </select>
                <Icon name="chevron-down" size={14} />
              </div>
            </div>
          </div>
        </CardBody>
      </Card>

      {!leftId || !rightId ? (
        <EmptyState
          title="Pick two analyses"
          body="Choose a before and an after version above to see what changed."
          action={
            <Button
              variant="secondary"
              onClick={() => document.getElementById('compare-left')?.focus()}
            >
              Choose analyses
            </Button>
          }
        />
      ) : left.isPending || right.isPending ? (
        <p className="field__hint">Loading reports…</p>
      ) : left.isError || right.isError ? (
        <EmptyState
          tone="error"
          title="Could not load the reports"
          body="One of the analyses is not finished or could not be read."
        />
      ) : !comparison ? (
        <EmptyState
          title="Reports not ready"
          body="Both analyses must be complete before comparing."
        />
      ) : (
        <ComparisonView comparison={comparison} />
      )}

      <p className="compare-scale mono">
        Severity scale used above: {SEVERITY_ORDER.join(' → ')}.
      </p>
    </section>
  );
}
