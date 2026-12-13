import type { ReactNode } from 'react';
import { Button } from './Button';
import { EmptyState } from './Feedback';

export interface ErrorStateProps {
  title?: string;
  body?: ReactNode;
  /** Shows a Retry button when provided. */
  onRetry?: () => void;
  retryLabel?: string;
  retrying?: boolean;
}

/**
 * The shared failure surface. Every page uses it so a load error looks the same
 * and always offers the same recovery path.
 */
export function ErrorState({
  title = 'Something went wrong',
  body,
  onRetry,
  retryLabel = 'Retry',
  retrying = false,
}: ErrorStateProps) {
  return (
    <EmptyState
      tone="error"
      title={title}
      body={body}
      action={
        onRetry ? (
          <Button variant="primary" loading={retrying} onClick={onRetry}>
            {retryLabel}
          </Button>
        ) : undefined
      }
    />
  );
}
