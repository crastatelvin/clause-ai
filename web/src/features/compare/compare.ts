import type { Report, RiskFinding, Severity } from '../../lib/types';

export type RiskStatus = 'added' | 'removed' | 'changed' | 'unchanged';

export interface RiskDelta {
  status: RiskStatus;
  key: string;
  ruleId: string;
  name: string;
  dimension: string;
  leftSeverity: Severity | null;
  rightSeverity: Severity | null;
  escalated: boolean;
}

export interface MissingDelta {
  status: 'added' | 'removed';
  name: string;
  importance: Severity;
}

export interface ScoreDelta {
  left: number;
  right: number;
  delta: number;
  leftLevel: string;
  rightLevel: string;
  improved: boolean;
  levelChanged: boolean;
}

export interface Comparison {
  left: Report;
  right: Report;
  score: ScoreDelta;
  risks: RiskDelta[];
  missing: MissingDelta[];
  newRisks: RiskDelta[];
  resolvedRisks: RiskDelta[];
  changedRisks: RiskDelta[];
  missingAdded: MissingDelta[];
  missingRemoved: MissingDelta[];
}

const SEVERITY_RANK: Record<Severity, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

function normalise(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

function riskKey(risk: RiskFinding): string {
  return `${risk.rule_id}|${normalise(risk.name)}`;
}

function pairByKey<T>(
  left: T[],
  right: T[],
  key: (item: T) => string,
): Array<[T | null, T | null]> {
  const leftBuckets = new Map<string, T[]>();
  const rightBuckets = new Map<string, T[]>();
  const leftOrder: string[] = [];
  const rightOrder: string[] = [];

  for (const item of left) {
    const bucket = key(item);
    if (!leftBuckets.has(bucket)) {
      leftBuckets.set(bucket, []);
      leftOrder.push(bucket);
    }
    leftBuckets.get(bucket)?.push(item);
  }
  for (const item of right) {
    const bucket = key(item);
    if (!rightBuckets.has(bucket)) {
      rightBuckets.set(bucket, []);
      rightOrder.push(bucket);
    }
    rightBuckets.get(bucket)?.push(item);
  }

  const pairs: Array<[T | null, T | null]> = [];
  for (const bucket of leftOrder) {
    const leftItem = leftBuckets.get(bucket)?.shift() ?? null;
    const rightItem = rightBuckets.get(bucket)?.shift() ?? null;
    pairs.push([leftItem, rightItem]);
  }
  for (const bucket of rightOrder) {
    for (const item of rightBuckets.get(bucket) ?? []) {
      pairs.push([null, item]);
    }
  }
  return pairs;
}

function severityRank(severity: Severity | null): number {
  return severity ? SEVERITY_RANK[severity] : 4;
}

/** Diff risk findings by rule and normalised name, mirroring the engine. */
export function diffRisks(left: RiskFinding[], right: RiskFinding[]): RiskDelta[] {
  const deltas: RiskDelta[] = [];
  for (const [leftRisk, rightRisk] of pairByKey(left, right, riskKey)) {
    if (leftRisk && rightRisk) {
      const severityChanged = leftRisk.severity !== rightRisk.severity;
      deltas.push({
        status: severityChanged ? 'changed' : 'unchanged',
        key: riskKey(rightRisk),
        ruleId: rightRisk.rule_id,
        name: rightRisk.name,
        dimension: rightRisk.dimension,
        leftSeverity: leftRisk.severity,
        rightSeverity: rightRisk.severity,
        escalated: SEVERITY_RANK[rightRisk.severity] < SEVERITY_RANK[leftRisk.severity],
      });
    } else if (rightRisk) {
      deltas.push({
        status: 'added',
        key: riskKey(rightRisk),
        ruleId: rightRisk.rule_id,
        name: rightRisk.name,
        dimension: rightRisk.dimension,
        leftSeverity: null,
        rightSeverity: rightRisk.severity,
        escalated: false,
      });
    } else if (leftRisk) {
      deltas.push({
        status: 'removed',
        key: riskKey(leftRisk),
        ruleId: leftRisk.rule_id,
        name: leftRisk.name,
        dimension: leftRisk.dimension,
        leftSeverity: leftRisk.severity,
        rightSeverity: null,
        escalated: false,
      });
    }
  }
  return deltas.sort(
    (a, b) =>
      severityRank(b.rightSeverity ?? b.leftSeverity) -
        severityRank(a.rightSeverity ?? a.leftSeverity) || a.ruleId.localeCompare(b.ruleId),
  );
}

/** Diff missing protections by name. */
export function diffMissing(left: Report, right: Report): MissingDelta[] {
  const leftNames = new Map(left.missing_clauses.map((item) => [normalise(item.name), item]));
  const rightNames = new Map(right.missing_clauses.map((item) => [normalise(item.name), item]));
  const deltas: MissingDelta[] = [];

  for (const [name, item] of rightNames) {
    if (!leftNames.has(name)) {
      deltas.push({ status: 'added', name: item.name, importance: item.importance });
    }
  }
  for (const [name, item] of leftNames) {
    if (!rightNames.has(name)) {
      deltas.push({ status: 'removed', name: item.name, importance: item.importance });
    }
  }
  return deltas;
}

/** Compare two finished reports. Pure: no network, no clock. */
export function compareReports(left: Report, right: Report): Comparison {
  const risks = diffRisks(left.risks, right.risks);
  const missing = diffMissing(left, right);
  const delta = right.risk_score.overall - left.risk_score.overall;

  return {
    left,
    right,
    score: {
      left: left.risk_score.overall,
      right: right.risk_score.overall,
      delta,
      leftLevel: left.risk_score.level,
      rightLevel: right.risk_score.level,
      improved: delta < 0,
      levelChanged: left.risk_score.level !== right.risk_score.level,
    },
    risks,
    missing,
    newRisks: risks.filter((item) => item.status === 'added'),
    resolvedRisks: risks.filter((item) => item.status === 'removed'),
    changedRisks: risks.filter((item) => item.status === 'changed'),
    missingAdded: missing.filter((item) => item.status === 'added'),
    missingRemoved: missing.filter((item) => item.status === 'removed'),
  };
}
