import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, authApi, ensureCsrf } from '../lib/api';
import { useAuth } from '../features/auth/AuthProvider';
import { AuthFrame } from '../features/auth/AuthFrame';
import { PasswordField } from '../features/auth/PasswordField';

interface CreatedAdmin {
  username: string;
  recoveryCodes: string[];
}

function downloadCodes(username: string, codes: string[]) {
  const body = [
    `ClauseAI recovery codes for ${username}`,
    '',
    'Each code works once. Store them somewhere safe and offline.',
    '',
    ...codes,
    '',
  ].join('\n');
  const blob = new Blob([body], { type: 'text/plain' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `clauseai-recovery-${username}.txt`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export default function FirstRunPage() {
  const { bootstrapRequired } = useAuth();

  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [token, setToken] = useState('');
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [created, setCreated] = useState<CreatedAdmin | null>(null);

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
    if (!accepted) {
      setError('Accept the disclaimer to create the first account.');
      return;
    }

    setBusy(true);
    try {
      await ensureCsrf();
      const result = await authApi.register({
        username: username.trim(),
        password,
        email: email.trim() || null,
        display_name: displayName.trim() || null,
        bootstrap_token: token.trim(),
        accept_disclaimer: accepted,
      });
      setCreated({ username: result.user.username, recoveryCodes: result.recovery_codes });
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      const detail = apiError?.details?.problems;
      if (Array.isArray(detail)) {
        setProblems(detail.filter((item): item is string => typeof item === 'string'));
      }
      setError(apiError?.message ?? 'Could not create the administrator account.');
    } finally {
      setBusy(false);
    }
  }

  if (created) {
    return (
      <AuthFrame
        eyebrow="First run"
        title="Administrator created"
        lede="Save these recovery codes now. They are shown once and cannot be retrieved later."
      >
        <div className="auth-done">
          <pre className="auth-codes" aria-label="Recovery codes">
            {created.recoveryCodes.join('\n')}
          </pre>
          <div className="auth-meta">
            <button
              type="button"
              className="btn"
              onClick={() => downloadCodes(created.username, created.recoveryCodes)}
            >
              Download codes
            </button>
            <Link className="btn btn-primary" to="/login">
              Continue to sign in
            </Link>
          </div>
        </div>
      </AuthFrame>
    );
  }

  if (bootstrapRequired === false) {
    return (
      <AuthFrame
        eyebrow="First run"
        title="Setup is already complete"
        lede="This install already has an account. Sign in to continue."
      >
        <Link className="btn btn-primary auth-submit" to="/login">
          Go to sign in
        </Link>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame
      eyebrow="First run"
      title="Create the first administrator"
      lede="This account owns this install. The bootstrap token proves you can read the data directory."
      footer={
        <>
          Already have an account? <Link to="/login">Sign in</Link>.
        </>
      }
    >
      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <label htmlFor="first-username">Username</label>
          <input
            id="first-username"
            name="username"
            className="auth-input"
            autoComplete="username"
            autoFocus
            required
            minLength={3}
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>

        <div className="auth-field">
          <label htmlFor="first-display">Display name</label>
          <input
            id="first-display"
            name="display_name"
            className="auth-input"
            autoComplete="name"
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </div>

        <div className="auth-field">
          <label htmlFor="first-email">Email (optional)</label>
          <input
            id="first-email"
            name="email"
            className="auth-input"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="auth-field">
          <label htmlFor="first-token">Bootstrap token</label>
          <input
            id="first-token"
            name="bootstrap_token"
            className="auth-input mono"
            autoComplete="off"
            spellCheck={false}
            required
            value={token}
            onChange={(event) => setToken(event.target.value)}
          />
          <p className="auth-field__hint">
            Read it from <code className="auth-token-path">data/bootstrap.token</code> in the
            install directory.
          </p>
        </div>

        <PasswordField
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
          hint="At least 12 characters, with a mix of cases, numbers, or symbols."
        />

        <div className="auth-field">
          <label htmlFor="first-confirm">Confirm password</label>
          <input
            id="first-confirm"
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

        <label className="auth-check">
          <input
            type="checkbox"
            checked={accepted}
            onChange={(event) => setAccepted(event.target.checked)}
            required
          />
          <span>
            I understand ClauseAI gives informational analysis, not legal advice, and I
            am responsible for reviewing the result.
          </span>
        </label>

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
          disabled={busy || !username.trim() || !token.trim() || !password || !confirm || !accepted}
        >
          {busy ? 'Creating…' : 'Create administrator'}
        </button>
      </form>
    </AuthFrame>
  );
}
