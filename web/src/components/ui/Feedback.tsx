import type { ReactNode } from 'react';

const cx = (...parts: Array<string | false | undefined>): string =>
  parts.filter(Boolean).join(' ');

export interface SkeletonProps {
  width?: string | number;
  height?: string | number;
  /** Renders a short text line with a slightly smaller default height. */
  variant?: 'block' | 'text';
  className?: string;
}

/** A placeholder that reserves space while data loads. */
export function Skeleton({ width = '100%', height, variant = 'block', className }: SkeletonProps) {
  return (
    <span
      className={cx('ui-skeleton', variant === 'text' && 'ui-skeleton--text', className)}
      style={{ width, height: height ?? (variant === 'text' ? undefined : '1rem') }}
      aria-hidden="true"
    />
  );
}

export interface EmptyStateProps {
  title: ReactNode;
  body?: ReactNode;
  action?: ReactNode;
  tone?: 'default' | 'error';
}

/** The shared empty and error surface, so both look like the same product. */
export function EmptyState({ title, body, action, tone = 'default' }: EmptyStateProps) {
  return (
    <div className={cx('ui-empty', tone === 'error' && 'ui-empty--error')} role="status">
      <div className="ui-empty__title">{title}</div>
      {body ? <div className="ui-empty__body">{body}</div> : null}
      {action ? <div>{action}</div> : null}
    </div>
  );
}
