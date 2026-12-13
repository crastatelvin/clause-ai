import { useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, authApi } from '../../lib/api';
import { useToast } from '../../app/ToastProvider';
import { Card, CardBody, CardHeader } from '../../components/ui';
import { PasswordField } from '../auth/PasswordField';
import { RecoveryCodes } from '../auth/RecoveryCodes';
import { useAuth } from '../auth/AuthProvider';
import { accountKeys, useRecoveryStatus, useSessions } from './hooks';

function formatWhen(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export function SecuritySection() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const { me, logout } = useAuth();
  const sessions = useSessions();
  const recovery = useRecoveryStatus();

  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [regenPassword, setRegenPassword] = useState('');
  const [regenOpen, setRegenOpen] = useState(false);
  const [newCodes, setNewCodes] = useState<string[] | null>(null);

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (next !== confirm) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      await authApi.changePassword(current, next);
      toast.push('Password changed. Other sessions were signed out.');
      setCurrent('');
      setNext('');
      setConfirm('');
      await queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : null;
      const detail = apiError?.details?.problems;
      setError(
        Array.isArray(detail) && detail.length
          ? detail.filter((item): item is string => typeof item === 'string').join(' ')
          : apiError?.message ?? 'Could not change the password.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function regenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await authApi.regenerateRecovery(regenPassword);
      setNewCodes(result.recovery_codes);
      setRegenPassword('');
      setRegenOpen(false);
      await queryClient.invalidateQueries({ queryKey: accountKeys.recovery });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not create new codes.');
    } finally {
      setBusy(false);
    }
  }

  async function revoke(sessionId: string, isCurrent: boolean) {
    await authApi.revokeSession(sessionId);
    toast.push(isCurrent ? 'Signed out of this session.' : 'Session revoked.');
    if (isCurrent) {
      await logout();
      return;
    }
    await queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
  }

  async function revokeAll() {
    await authApi.revokeAllSessions();
    toast.push('All other sessions were revoked.');
    await queryClient.invalidateQueries({ queryKey: accountKeys.sessions });
  }

  if (newCodes && me) {
    return (
      <Card className="account-section">
        <CardHeader title="New recovery codes" subtitle="The old codes no longer work." />
        <CardBody>
          <RecoveryCodes username={me.user.username} codes={newCodes} next="/account" />
        </CardBody>
      </Card>
    );
  }

  return (
    <Card className="account-section">
      <CardHeader
        title="Security"
        subtitle="Password, recovery codes, and signed-in devices."
      />
      <CardBody>
        <form className="auth-form" onSubmit={changePassword} noValidate>
          <h3 className="serif account-subtitle">Change password</h3>
          <PasswordField
            label="Current password"
            value={current}
            onChange={setCurrent}
            autoComplete="current-password"
            name="current_password"
          />
          <PasswordField
            label="New password"
            value={next}
            onChange={setNext}
            autoComplete="new-password"
            name="new_password"
            hint="At least 12 characters and different from the previous one."
          />
          <PasswordField
            label="Confirm new password"
            value={confirm}
            onChange={setConfirm}
            autoComplete="new-password"
            name="confirm_password"
          />
          {error ? (
            <p className="auth-error" role="alert">
              {error}
            </p>
          ) : null}
          <div className="account-actions">
            <button type="submit" className="btn btn-primary" disabled={busy || !current || !next}>
              {busy ? 'Working…' : 'Change password'}
            </button>
          </div>
        </form>

        <div className="account-block">
          <h3 className="serif account-subtitle">Recovery codes</h3>
          <p className="account-note">
            {recovery.data
              ? `${recovery.data.remaining} of ${recovery.data.total} codes unused.`
              : 'Loading recovery-code status…'}
          </p>
          {regenOpen ? (
            <form className="auth-form" onSubmit={regenerate}>
              <PasswordField
                label="Confirm with your password"
                value={regenPassword}
                onChange={setRegenPassword}
                autoComplete="current-password"
                name="regen_password"
              />
              <div className="account-actions">
                <button type="submit" className="btn btn-primary" disabled={busy || !regenPassword}>
                  Create new codes
                </button>
                <button type="button" className="btn" onClick={() => setRegenOpen(false)}>
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <button type="button" className="btn" onClick={() => setRegenOpen(true)}>
              Regenerate codes
            </button>
          )}
        </div>

        <div className="account-block">
          <div className="account-block__head">
            <h3 className="serif account-subtitle">Sessions</h3>
            {sessions.data && sessions.data.items.length > 1 ? (
              <button type="button" className="btn btn-danger" onClick={revokeAll}>
                Revoke all others
              </button>
            ) : null}
          </div>
          <ul className="account-list">
            {(sessions.data?.items ?? []).map((session) => (
              <li key={session.id} className="account-list__row">
                <div>
                  <p className="mono account-list__main">
                    {session.current ? 'This device' : session.user_agent ?? 'Unknown device'}
                  </p>
                  <p className="account-list__meta">
                    {session.ip ?? 'local'} · last seen {formatWhen(session.last_seen_at)}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void revoke(session.id, session.current)}
                >
                  {session.current ? 'Sign out' : 'Revoke'}
                </button>
              </li>
            ))}
            {sessions.data?.items.length === 0 ? (
              <li className="account-list__meta">No active sessions.</li>
            ) : null}
          </ul>
        </div>
      </CardBody>
    </Card>
  );
}
