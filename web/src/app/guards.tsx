import { Link, Navigate, Outlet, useLocation, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { EmptyState } from '../components/ui';
import { onboardingApi } from '../lib/api';
import { queryKeys } from './queryClient';
import { useAuth } from '../features/auth/AuthProvider';
import { loginPathFor, safeNext } from '../features/auth/safeNext';

function AuthLoading() {
  return (
    <div className="auth-loading" role="status" aria-live="polite">
      <span className="ui-btn__spinner" aria-hidden="true" />
      <span>Checking your session…</span>
    </div>
  );
}

/**
 * Gate the product surface. Anonymous callers go to first-run when the install
 * has no accounts, otherwise to login with a same-origin return path.
 */
export function RequireAuth() {
  const { status, bootstrapRequired } = useAuth();
  const location = useLocation();

  if (status === 'loading') return <AuthLoading />;
  if (status === 'anonymous') {
    return <Navigate to={bootstrapRequired ? '/first-run' : loginPathFor(location)} replace />;
  }
  return <Outlet />;
}

/** Administrator-only pages; loopback installs are implicitly trusted. */
export function RequireAdmin() {
  const { status, isAdmin } = useAuth();

  if (status === 'loading') return <AuthLoading />;
  if (status === 'loopback' || (status === 'authenticated' && isAdmin)) {
    return <Outlet />;
  }
  return (
    <EmptyState
      tone="error"
      title="Administrator access required"
      body="Your account does not have permission to open this page."
      action={
        <Link className="btn btn-primary" to="/library">
          Back to library
        </Link>
      }
    />
  );
}

/** Keep signed-in users away from the login and registration forms. */
export function RedirectIfAuthed() {
  const { status } = useAuth();
  const [params] = useSearchParams();

  if (status === 'loading') return <AuthLoading />;
  if (status === 'authenticated' || status === 'loopback') {
    return <Navigate to={safeNext(params.get('next'))} replace />;
  }
  return <Outlet />;
}

/**
 * Send an unfinished install to the wizard.
 *
 * Fails open when the status cannot be read (for example a non-admin account),
 * because the API already refuses what that account cannot do.
 */
export function RequireOnboarding() {
  const { status } = useAuth();
  const onboarding = useQuery({
    queryKey: queryKeys.onboarding,
    queryFn: onboardingApi.status,
    retry: false,
    staleTime: 30_000,
  });

  if (status === 'loading' || onboarding.isPending) return <AuthLoading />;
  if (onboarding.isError) return <Outlet />;
  // Loopback installs are single-user and may never create an account, so the
  // wizard stays optional there. Anonymous callers are handled by RequireAuth.
  if (status === 'anonymous' || status === 'loopback') return <Outlet />;

  const value = onboarding.data?.status;
  if (value === 'in_progress' || value === 'not_started') {
    return <Navigate to="/onboarding" replace />;
  }
  return <Outlet />;
}

export { AuthLoading };
