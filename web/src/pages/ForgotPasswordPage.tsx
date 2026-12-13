import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, authApi, ensureCsrf } from '../lib/api';
import { AuthFrame } from '../features/auth/AuthFrame';

const GENERIC_REPLY =
  'If that account exists and has unused recovery codes, a reset is possible with one of them.';

export default function ForgotPasswordPage() {
  const [identifier, setIdentifier] = useState('');
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await ensureCsrf();
      await authApi.forgotPassword(identifier.trim());
      setSent(true);
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      setError(apiError?.message ?? 'Could not reach the server. Try again.');
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <AuthFrame
        eyebrow="Recovery"
        title="Check your recovery codes"
        lede={GENERIC_REPLY}
        footer={
          <>
            Have a code ready? <Link to="/reset-password">Reset the password</Link>. Or{" "}
            <Link to="/login">return to sign in</Link>.
          </>
        }
      >
        <Link
          className="btn btn-primary auth-submit"
          to={`/reset-password?identifier=${encodeURIComponent(identifier.trim())}`}
        >
          Enter a recovery code
        </Link>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame
      eyebrow="Recovery"
      title="Forgot your password?"
      lede="This install has no email. A password can be reset with one of the recovery codes issued when the account was created."
      footer={
        <>
          Remembered it? <Link to="/login">Back to sign in</Link>.
        </>
      }
    >
      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <label htmlFor="forgot-identifier">Username or email</label>
          <input
            id="forgot-identifier"
            name="identifier"
            className="auth-input"
            autoComplete="username"
            autoFocus
            required
            value={identifier}
            onChange={(event) => setIdentifier(event.target.value)}
          />
        </div>

        {error ? (
          <p className="auth-error" role="alert">
            {error}
          </p>
        ) : null}

        <button
          type="submit"
          className="btn btn-primary auth-submit"
          disabled={busy || !identifier.trim()}
        >
          {busy ? 'Checking…' : 'Continue'}
        </button>
      </form>
    </AuthFrame>
  );
}
