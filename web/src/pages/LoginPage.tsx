import { useEffect, useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, authApi, ensureCsrf } from '../lib/api';
import { queryKeys } from '../app/queryClient';
import { useAuth } from '../features/auth/AuthProvider';
import { AuthFrame } from '../features/auth/AuthFrame';
import { PasswordField } from '../features/auth/PasswordField';
import { safeNext } from '../features/auth/safeNext';

function formatWait(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return `${minutes}:${String(rest).padStart(2, '0')}`;
}

export default function LoginPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const { bootstrapRequired } = useAuth();

  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [remember, setRemember] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryAfter, setRetryAfter] = useState(0);

  useEffect(() => {
    if (retryAfter <= 0) return undefined;
    const timer = window.setInterval(() => {
      setRetryAfter((current) => (current > 1 ? current - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [retryAfter > 0]);

  if (bootstrapRequired) return <Navigate to="/first-run" replace />;

  const locked = retryAfter > 0;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || locked) return;
    setBusy(true);
    setError(null);
    try {
      await ensureCsrf();
      await authApi.login({
        identifier: identifier.trim(),
        password,
        remember,
      });
      try {
        const me = await authApi.me();
        queryClient.setQueryData(queryKeys.me, me);
      } catch (probe) {
        // A temporary password still has to be changed before /me is allowed.
        if (probe instanceof ApiError && probe.code === 'PASSWORD_CHANGE_REQUIRED') {
          navigate('/account', { replace: true });
          return;
        }
        throw probe;
      }
      navigate(safeNext(params.get('next')), { replace: true });
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      if (apiError?.status === 429) {
        const seconds = Number(apiError.details?.retry_after ?? 60);
        setRetryAfter(Number.isFinite(seconds) ? Math.max(1, Math.ceil(seconds)) : 60);
        setError('Too many sign-in attempts from this address.');
      } else if (apiError?.status === 401) {
        setError('Incorrect username or password.');
      } else {
        setError(apiError?.message ?? 'Sign-in failed. Check the server and try again.');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthFrame
      eyebrow="Sign in"
      title="Welcome back"
      lede="Use the account for this install. The session stays on this machine."
      footer={
        <>
          No account yet? <Link to="/register">Register with an invite</Link>. Forgot
          your password? <Link to="/forgot-password">Recover access</Link>.
        </>
      }
    >
      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <label htmlFor="login-identifier">Username or email</label>
          <input
            id="login-identifier"
            name="identifier"
            className="auth-input"
            type="text"
            autoComplete="username"
            autoFocus
            required
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </div>

        <PasswordField
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />

        <label className="auth-check">
          <input
            type="checkbox"
            checked={remember}
            onChange={(event) => setRemember(event.target.checked)}
          />
          <span>Keep me signed in on this device</span>
        </label>

        {error ? (
          <p className="auth-error" role="alert">
            {error}
          </p>
        ) : null}
        {locked ? (
          <p className="auth-field__hint" role="status" aria-live="polite">
            Try again in {formatWait(retryAfter)}.
          </p>
        ) : null}

        <button
          type="submit"
          className="btn btn-primary auth-submit"
          disabled={busy || locked || !identifier.trim() || !password}
        >
          {busy ? 'Signing in…' : locked ? `Try again in ${formatWait(retryAfter)}` : 'Sign in'}
        </button>
      </form>
    </AuthFrame>
  );
}
