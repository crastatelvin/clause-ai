import type { HTMLAttributes, ReactNode } from 'react';
import type { Severity } from '../../lib/types';

const cx = (...parts: Array<string | false | undefined>): string =>
  parts.filter(Boolean).join(' ');

export type BadgeTone = 'neutral' | 'critical' | 'high' | 'medium' | 'low' | 'info';

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
  children: ReactNode;
}

export function Badge({ tone = 'neutral', className, children, ...rest }: BadgeProps) {
  return (
    <span className={cx('ui-badge', `ui-badge--${tone}`, className)} {...rest}>
      {children}
    </span>
  );
}

export interface SeverityBadgeProps {
  severity: Severity;
  className?: string;
}

const SEVERITY_LABEL: Record<Severity, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
};

/**
 * Severity never relies on colour alone: the badge carries the word as well,
 * which keeps it legible for colour-blind readers and in greyscale print.
 */
export function SeverityBadge({ severity, className }: SeverityBadgeProps) {
  return (
    <Badge tone={severity} className={className}>
      {SEVERITY_LABEL[severity]}
    </Badge>
  );
}
