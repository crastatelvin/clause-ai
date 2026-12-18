import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  type ReactNode,
} from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { authApi, request, setUnauthorizedHandler } from '../../lib/api';
import { queryKeys } from '../../app/queryClient';
import { loginPathFor } from './safeNext';
import type { Me } from '../../lib/types';

export type AuthStatus = 'loading' | 'authenticated' | 'anonymous' | 'loopback';

export interface AuthContextValue {
  status: AuthStatus;
  me: Me | null;
  isAdmin: boolean;
  mustChangePassword: boolean;
  /** True when the install has no accounts yet and must run first-run setup. */
  bootstrapRequired: boolean;
  refresh: () => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * Resolve who the caller is before the app renders.
 *
 * `/auth/me` is strict, so a 401 means either an anonymous account mode or a
 * loopback install. Loopback is detected with the settings endpoint, which the
 * API deliberately opens to anonymous callers only in loopback mode. That keeps
 * a single-user install usable without an account while still guarding local
 * and LAN deployments.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();

  const session = useQuery({
    queryKey: queryKeys.me,
    queryFn: authApi.session,
    retry: false,
    staleTime: 15_000,
  });

  const bootstrap = useQuery({
    queryKey: ['auth', 'bootstrap-status'],
    queryFn: authApi.bootstrapStatus,
    retry: false,
    staleTime: 60_000,
  });

  const bootstrapRequired = bootstrap.data?.required === true;

  const probeEnabled = session.isError && bootstrap.data?.required === false;

  const loopback = useQuery({
    queryKey: ['auth', 'loopback'],
    queryFn: () => request('/settings', { silent401: true }),
    enabled: probeEnabled,
    retry: false,
    staleTime: 60_000,
  });

  // Only a real user payload counts; an empty object from a stub or proxy is not
  // a signed-in session.
  const me = session.data?.user ? session.data : null;

  let status: AuthStatus;
  if (session.isPending || bootstrap.isPending) {
    status = 'loading';
  } else if (me) {
    status = 'authenticated';
  } else if (bootstrapRequired) {
    status = 'anonymous';
  } else if (probeEnabled && loopback.isPending) {
    status = 'loading';
  } else if (loopback.isSuccess) {
    status = 'loopback';
  } else {
    status = 'anonymous';
  }

  // A 401 from any request clears the cache and redirects once. Login and the
  // first-run screen are excluded so a failed sign-in stays on the form.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      queryClient.clear();
      if (location.pathname.startsWith('/login') || location.pathname.startsWith('/first-run')) {
        return;
      }
      navigate(loginPathFor(location), { replace: true });
    });
    return () => setUnauthorizedHandler(null);
  }, [location, navigate, queryClient]);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } catch {
      // Already signed out or the session expired; clear local state anyway.
    }
    queryClient.clear();
    navigate('/login', { replace: true });
  }, [navigate, queryClient]);

  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.me });
  }, [queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      me,
      isAdmin: me?.is_admin ?? false,
      mustChangePassword: me?.user.must_change_password ?? false,
      bootstrapRequired,
      refresh,
      logout,
    }),
    [bootstrapRequired, logout, me, refresh, status],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside an AuthProvider');
  return context;
}

/** Context for shell chrome that can render outside an AuthProvider in tests. */
export function useOptionalAuth(): AuthContextValue | null {
  return useContext(AuthContext);
}
