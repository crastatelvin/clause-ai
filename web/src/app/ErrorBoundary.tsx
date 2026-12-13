import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
  /** Optional custom fallback; receives the error and a reset callback. */
  fallback?: (error: Error, reset: () => void) => ReactNode;
}

interface State {
  error: Error | null;
}

/**
 * Catches render-time failures so a single broken panel cannot blank the app.
 *
 * Errors are logged locally (never sent anywhere): the product is offline and
 * a crash log that leaves the machine would break that promise. Users get a
 * recover button that re-mounts the subtree.
 */
export class ErrorBoundary extends Component<Props, State> {
  override state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  override componentDidCatch(error: Error, info: ErrorInfo): void {
    // Keep the stack in the local console for debugging; do not report it.
    console.error('Unhandled UI error', error, info.componentStack);
  }

  private reset = (): void => {
    this.setState({ error: null });
  };

  override render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;

    if (this.props.fallback) {
      return this.props.fallback(error, this.reset);
    }

    return (
      <div className="error-boundary" role="alert">
        <h1 className="serif">Something went wrong</h1>
        <p>
          The screen failed to render. Your data is safe on this machine — reload
          or try the action again.
        </p>
        <pre className="error-boundary-detail mono">{error.message}</pre>
        <div className="error-boundary-actions">
          <button type="button" className="btn btn-primary" onClick={this.reset}>
            Try again
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => window.location.reload()}
          >
            Reload
          </button>
        </div>
      </div>
    );
  }
}
