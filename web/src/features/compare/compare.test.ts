import { describe, expect, it } from 'vitest';
import goldenJson from '../analysis/__fixtures__/golden-nda.json';
import { compareReports, diffMissing, diffRisks } from './compare';
import type { Report, RiskFinding } from '../../lib/types';

function report(): Report {
  return structuredClone(goldenJson) as unknown as Report;
}

function finding(overrides: Partial<RiskFinding> & { id: string; rule_id: string }): RiskFinding {
  return {
    name: 'Uncapped liability',
    dimension: 'liability',
    severity: 'high',
    confidence: 0.9,
    evidence: { char_start: 0, char_end: 10, excerpt: 'x' },
    explanation: 'x',
    recommendation: 'y',
    source: 'rule',
    tags: [],
    ...overrides,
  };
}

describe('diffRisks', () => {
  it('classifies added, removed, and severity-changed findings', () => {
    const left: RiskFinding[] = [
      finding({ id: 'l1', rule_id: 'keep', name: 'Kept risk', severity: 'high' }),
      finding({ id: 'l2', rule_id: 'gone', name: 'Resolved risk', severity: 'medium' }),
      finding({ id: 'l3', rule_id: 'bump', name: 'Escalating risk', severity: 'medium' }),
    ];
    const right: RiskFinding[] = [
      finding({ id: 'r1', rule_id: 'keep', name: 'Kept risk', severity: 'high' }),
      finding({ id: 'r2', rule_id: 'fresh', name: 'New risk', severity: 'critical' }),
      finding({ id: 'r3', rule_id: 'bump', name: 'Escalating risk', severity: 'critical' }),
    ];

    const result = diffRisks(left, right);
    const byRule = new Map(result.map((item) => [item.ruleId, item]));

    expect(byRule.get('fresh')?.status).toBe('added');
    expect(byRule.get('gone')?.status).toBe('removed');
    expect(byRule.get('keep')?.status).toBe('unchanged');
    expect(byRule.get('bump')?.status).toBe('changed');
    expect(byRule.get('bump')?.escalated).toBe(true);
  });
});

describe('diffMissing', () => {
  it('reports gaps that appeared and gaps that closed', () => {
    const left = report();
    const right = report();
    right.missing_clauses = right.missing_clauses.slice(1);
    right.missing_clauses.push({
      id: 'new',
      name: 'Audit Rights',
      importance: 'high',
      rationale: 'Needed.',
      detected_by: 'rule',
    });

    const deltas = diffMissing(left, right);
    expect(deltas.some((item) => item.status === 'added' && item.name === 'Audit Rights')).toBe(
      true,
    );
    expect(deltas.some((item) => item.status === 'removed')).toBe(true);
  });
});

describe('compareReports', () => {
  it('computes the score delta and partitions risks', () => {
    const left = report();
    const right = report();
    right.risk_score = {
      ...right.risk_score,
      overall: Math.max(0, left.risk_score.overall - 15),
      level: 'HIGH',
    };
    right.risks = left.risks.map((item, index) =>
      index === 0 ? { ...item, severity: 'critical' } : item,
    );
    right.risks.push(
      finding({ id: 'new', rule_id: 'new', name: 'Brand new risk', severity: 'low' }),
    );

    const comparison = compareReports(left, right);
    expect(comparison.score.left).toBe(left.risk_score.overall);
    expect(comparison.score.right).toBe(right.risk_score.overall);
    expect(comparison.score.delta).toBeLessThan(0);
    expect(comparison.score.improved).toBe(true);
    expect(comparison.newRisks.map((item) => item.name)).toContain('Brand new risk');
    expect(comparison.changedRisks.length).toBeGreaterThan(0);
  });
});
