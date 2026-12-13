import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, authApi } from '../../lib/api';
import { useToast } from '../../app/ToastProvider';
import { Card, CardBody, CardHeader } from '../../components/ui';
import { useAuth } from '../auth/AuthProvider';
import { PasswordField } from '../auth/PasswordField';

export function DangerSection() {
  const { me } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  if (!me) return null;
  const username = me.user.username;

  async function remove(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (confirm !== username) {
      setError('Type your username exactly to confirm.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await authApi.deleteAccount(password, confirm);
      queryClient.clear();
      toast.push('Account deleted.');
      navigate('/login', { replace: true });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not delete the account.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="account-section account-danger">
      <CardHeader
        title="Delete account"
        subtitle="Removes the account and revokes every session and token. This cannot be undone."
      />
      <CardBody>
        {open ? (
          <form className="auth-form" onSubmit={remove} noValidate>
            <PasswordField
              label="Password"
              value={password}
              onChange={setPassword}
              autoComplete="current-password"
              name="delete_password"
            />
            <div className="auth-field">
              <label htmlFor="delete-confirm">
                Type <strong>{username}</strong> to confirm
              </label>
              <input
                id="delete-confirm"
                className="auth-input mono"
                autoComplete="off"
                value={confirm}
                onChange={(event) => setConfirm(event.target.value)}
              />
            </div>
            {error ? (
              <p className="auth-error" role="alert">
                {error}
              </p>
            ) : null}
            <div className="account-actions">
              <button
                type="submit"
                className="btn btn-danger"
                disabled={busy || !password || confirm !== username}
              >
                {busy ? 'Deleting…' : 'Delete this account'}
              </button>
              <button type="button" className="btn" onClick={() => setOpen(false)}>
                Cancel
              </button>
            </div>
          </form>
        ) : (
          <button type="button" className="btn btn-danger" onClick={() => setOpen(true)}>
            Delete account…
          </button>
        )}
      </CardBody>
    </Card>
  );
}
