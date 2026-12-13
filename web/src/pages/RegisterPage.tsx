import { useMemo, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError, authApi, ensureCsrf } from '../lib/api';
import { useAuth } from '../features/auth/AuthProvider';
import { AuthFrame } from '../features/auth/AuthFrame';
import { PasswordField } from '../features/auth/PasswordField';
import { RecoveryCodes } from '../features/auth/RecoveryCodes';

interface CreatedAccount {
  username: string;
  codes: string[];
}

const CHECKS = [
  { id: 'length', label: 'At least 12 characters' },
  { id: 'case', label: 'Upper and lower case letters' },
  { id: 'digit', label: 'A number' },
  { id: 'symbol', label: 'A symbol' },
] as const;

type CheckId = (typeof CHECKS)[number]['id'];

function evaluatePassword(password: string): { score: number; checks: Record<CheckId, boolean> } {
  const checks: Record<CheckId, boolean> = {
    length: password.length >= 12,
    case: /[a-z]/.test(password) && /[A-Z]/.test(password),
    digit: /\d/.test(password),
    symbol: /[^A-Za-z0-9]/.test(password),
  };
  const classes = [checks.case, checks.digit, checks.symbol].filter(Boolean).length;
  let score = 0;
  if (checks.length) score += 1;
  if (password.length >= 16) score += 1;
  if (classes >= 3) score += 1;
  if (password.length >= 12 && !/(.)\1{2,}/.test(password) && !/0123|1234|2345|3456|4567|5678|6789|abcd|qwer/i.test(password)) {
    score += 1;
  }
  return { score: Math.min(score, 4), checks };
}

const SCORE_LABEL = ['Too weak', 'Weak', 'Fair', 'Good', 'Strong'] as const;

export default function RegisterPage() {
  const { bootstrapRequired } = useAuth();
  const [params] = useSearchParams();

  const [username, setUsername] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [token, setToken] = useState(params.get('bootstrap') ?? '');
  const [invite, setInvite] = useState(params.get('invite') ?? '');
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [created, setCreated] = useState<CreatedAccount | null>(null);

  const strength = useMemo(() => evaluatePassword(password), [password]);
  const mismatch = confirm.length > 0 && password !== confirm;
  const strongEnough = password.length >= 12 && strength.score >= 3;
  const needsBootstrap = bootstrapRequired === true;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setProblems([]);

    if (!strongEnough) {
      setError('Choose a stronger password that meets the checklist.');
      return;
    }
    if (password !== confirm) {
      setError('The two passwords do not match.');
      return;
    }
    if (!accepted) {
      setError('Accept the disclaimer to create an account.');
      return;
    }
    if (needsBootstrap && !token.trim()) {
      setError('Enter the bootstrap token from the install directory.');
      return;
    }
    if (!needsBootstrap && !invite.trim()) {
      setError('Enter the invite code from your administrator.');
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
        bootstrap_token: needsBootstrap ? token.trim() : null,
        invite_code: needsBootstrap ? null : invite.trim(),
        accept_disclaimer: accepted,
      });
      setCreated({ username: result.user.username, codes: result.recovery_codes });
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      const detail = apiError?.details?.problems;
      if (Array.isArray(detail)) {
        setProblems(detail.filter((item): item is string => typeof item === 'string'));
      }
      setError(apiError?.message ?? 'Could not create the account.');
    } finally {
      setBusy(false);
    }
  }

  if (created) {
    return (
      <AuthFrame
        eyebrow="Registration"
        title="Account created"
        lede={`Welcome, ${created.username}. One last step: keep your recovery codes.`}
      >
        <RecoveryCodes username={created.username} codes={created.codes} />
      </AuthFrame>
    );
  }

  return (
    <AuthFrame
      eyebrow="Registration"
      title={needsBootstrap ? 'Create the first administrator' : 'Join this install'}
      lede={
        needsBootstrap
          ? 'The bootstrap token proves you can read the install data directory.'
          : 'An administrator issues an invite code for this install.'
      }
      footer={
        <>
          Already have an account? <Link to="/login">Sign in</Link>.
        </>
      }
    >
      <form className="auth-form" onSubmit={submit} noValidate>
        <div className="auth-field">
          <label htmlFor="register-username">Username</label>
          <input
            id="register-username"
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
          <label htmlFor="register-display">Display name</label>
          <input
            id="register-display"
            name="display_name"
            className="auth-input"
            autoComplete="name"
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </div>

        <div className="auth-field">
          <label htmlFor="register-email">Email (optional)</label>
          <input
            id="register-email"
            name="email"
            className="auth-input"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        {needsBootstrap ? (
          <div className="auth-field">
            <label htmlFor="register-bootstrap">Bootstrap token</label>
            <input
              id="register-bootstrap"
              name="bootstrap_token"
              className="auth-input mono"
              autoComplete="off"
              spellCheck={false}
              required
              value={token}
              onChange={(event) => setToken(event.target.value)}
            />
            <p className="auth-field__hint">
              Read it from <code className="auth-token-path">data/bootstrap.token</code>.
            </p>
          </div>
        ) : (
          <div className="auth-field">
            <label htmlFor="register-invite">Invite code</label>
            <input
              id="register-invite"
              name="invite_code"
              className="auth-input mono"
              autoComplete="off"
              spellCheck={false}
              required
              value={invite}
              onChange={(event) => setInvite(event.target.value)}
            />
            <p className="auth-field__hint">The code is single-use unless stated otherwise.</p>
          </div>
        )}

        <PasswordField
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />

        {password ? (
          <div className="auth-field" aria-live="polite">
            <div className="auth-meter" data-score={strength.score}>
              <span className="auth-meter__bar" />
              <span className="mono auth-meter__label">{SCORE_LABEL[strength.score]}</span>
            </div>
            <ul className="auth-checks mono">
              {CHECKS.map((check) => (
                <li key={check.id} data-ok={strength.checks[check.id]}>
                  {strength.checks[check.id] ? '✓' : '○'} {check.label}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        <div className="auth-field">
          <label htmlFor="register-confirm">Confirm password</label>
          <input
            id="register-confirm"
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
          disabled={
            busy ||
            !username.trim() ||
            !strongEnough ||
            !confirm ||
            !accepted ||
            (needsBootstrap ? !token.trim() : !invite.trim())
          }
        >
          {busy ? 'Creating…' : 'Create account'}
        </button>
      </form>
    </AuthFrame>
  );
}
