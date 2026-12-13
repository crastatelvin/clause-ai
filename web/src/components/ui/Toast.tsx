import type { ReactNode } from 'react';

export type ToastTone = 'info' | 'success' | 'warning' | 'error';

export interface ToastItemProps {
  tone?: ToastTone;
  children: ReactNode;
  onDismiss?: () => void;
}

/** A presentational toast. The queue lives in `app/ToastProvider`. */
export function ToastItem({ tone = 'info', children, onDismiss }: ToastItemProps) {
  return (
    <div className={`toast toast-${tone}`} role="alert">
      <span className="toast-message">{children}</span>
      {onDismiss ? (
        <button
          type="button"
          className="toast-dismiss"
          aria-label="Dismiss notification"
          onClick={onDismiss}
        >
          ×
        </button>
      ) : null}
    </div>
  );
}

export interface ProgressBarProps {
  value: number;
  max?: number;
  label?: string;
}

/** A determinate progress bar; the label is exposed to assistive tech. */
export function ProgressBar({ value, max = 100, label }: ProgressBarProps) {
  const clamped = Math.max(0, Math.min(value, max));
  const percent = max > 0 ? Math.round((clamped / max) * 100) : 0;
  return (
    <div
      className="ui-progress"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={clamped}
      aria-label={label}
    >
      <div className="ui-progress__bar" style={{ width: `${percent}%` }} />
    </div>
  );
}
