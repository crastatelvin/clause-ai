import { useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError, authApi, ensureCsrf } from '../lib/api';
import { AuthFrame } from '../features/auth/AuthFrame';
import { PasswordField } from '../features/auth/PasswordField';

export default function ResetPasswordPage() {
  const [params] = useSearchParams();
  const [identifier, setIdentifier] = useState(params.get('identifier') ?? '');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [done, setDone] = useState(false);

  const mismatch = confirm.length > 0 && password !== confirm;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setProblems([]);
    if (password !== confirm) {
      setError('The two passwords do not match.');
      return;
    }
    if (password.length < 12) {
      setError('The password must be at least 12 characters.');
      return;
    }
    setBusy(true);
    try {
      await ensureCsrf();
      await authApi.resetPassword(identifier.trim(), code.trim(), password);
      setDone(true);
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      const detail = apiError?.details?.problems;
      if (Array.isArray(detail)) {
        setProblems(detail.filter((item): item is string => typeof item === 'string'));
      }
      if (apiError?.status === 401) {
        // Deliberately the same reply the server gives for an unknown account,
        // an inactive account, and a wrong code.
        setError('Invalid code or account.');
      } else {
        setError(apiError?.message ?? 'Could not reset the password. Try again.');
      }
    } finally {
      setBusy(false);
    }
  }

  if (done) {
    return (
      <AuthFrame
        eyebrow="Recovery"
        title="Password changed"
        lede="Every session was signed out. Use the new password to sign in again."
      >
        <Link className="btn btn-primary auth-submit" to="/login">
          Go to sign in
        </Link>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame
      eyebrow="Recovery"
      title="Reset with a recovery code"
      lede="Each code works once. A successful reset signs out every session on the account."
      footer={
        <>
          No code? <Link to="/forgot-password">Start recovery again</Link>. Or{" "}
          <Link to="/login">return to sign in</Link>.
        </>
      }
    >
      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <label htmlFor="reset-identifier">Username or email</label>
          <input
            id="reset-identifier"
            name="identifier"
            className="auth-input"
            autoComplete="username"
            autoFocus
            required
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </div>

        <div className="auth-field">
          <label htmlFor="reset-code">Recovery code</label>
          <input
            id="reset-code"
            name="recovery_code"
            className="auth-input mono"
            autoComplete="off"
            spellCheck={false}
            required
            value={code}
            onChange={(event) => setCode(event.target.value)}
          />
          <p className="auth-field__hint">One code from the list saved at registration.</p>
        </div>

        <PasswordField
          label="New password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          hint="At least 12 characters and different from the previous password."
        />

        <div className="auth-field">
          <label htmlFor="reset-confirm">Confirm new password</label>
          <input
            id="reset-confirm"
            name="confirm"
            className="auth-input"
            type="password"
            autoComplete="new-password"
            required
            aria-invalid={mismatch}
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
          />
          {mismatch ? (
            <p className="auth-field__hint" role="alert">
              The two passwords do not match.
            </p>
          ) : null}
        </div>

        {error ? (
          <div className="auth-error" role="alert">
            <span>{error}</span>
            {problems.length > 0 ? (
              <ul>
                {problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        <button
          type="submit"
          className="btn btn-primary auth-submit"
          disabled={busy || !identifier.trim() || !code.trim() || !password || !confirm}
        >
          {busy ? 'Resetting…' : 'Reset password'}
        </button>
      </form>
    </AuthFrame>
  );
}
