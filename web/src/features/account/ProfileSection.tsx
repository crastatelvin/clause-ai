import { useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, authApi } from '../../lib/api';
import { queryKeys } from '../../app/queryClient';
import { useToast } from '../../app/ToastProvider';
import { useAuth } from '../auth/AuthProvider';
import { Card, CardBody, CardHeader } from '../../components/ui';

export function ProfileSection() {
  const { me, refresh } = useAuth();
  const queryClient = useQueryClient();
  const toast = useToast();

  const [displayName, setDisplayName] = useState(me?.user.display_name ?? '');
  const [email, setEmail] = useState(me?.user.email ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await authApi.updateProfile({
        display_name: displayName.trim() || null,
        email: email.trim() || null,
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.me });
      refresh();
      toast.push('Profile saved.');
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not save the profile.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="account-section">
      <CardHeader
        title="Profile"
        subtitle="The name and email shown beside your analyses."
      />
      <CardBody>
      <form className="auth-form" onSubmit={save} noValidate>
        <div className="auth-field">
          <label htmlFor="account-display">Display name</label>
          <input
            id="account-display"
            className="auth-input"
            autoComplete="name"
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </div>
        <div className="auth-field">
          <label htmlFor="account-email">Email</label>
          <input
            id="account-email"
            className="auth-input"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        {error ? (
          <p className="auth-error" role="alert">
            {error}
          </p>
        ) : null}
        <div className="account-actions">
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? 'Saving…' : 'Save profile'}
          </button>
        </div>
      </form>
      </CardBody>
    </Card>
  );
}
