import { useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ApiError, authApi } from '../../lib/api';
import { useToast } from '../../app/ToastProvider';
import { Card, CardBody, CardHeader } from '../../components/ui';
import { accountKeys, useTokens } from './hooks';

const SCOPES = ['read', 'write', 'export', 'chat', 'admin'] as const;
type Scope = (typeof SCOPES)[number];

export function TokensSection() {
  const toast = useToast();
  const queryClient = useQueryClient();
  const tokens = useTokens();

  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<Scope[]>(['read']);
  const [expires, setExpires] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<{ name: string; token: string } | null>(null);

  function toggleScope(scope: Scope) {
    setScopes((current) =>
      current.includes(scope) ? current.filter((item) => item !== scope) : [...current, scope],
    );
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await authApi.createToken({
        name: name.trim(),
        scopes,
        expires_days: expires ? Number(expires) : null,
      });
      setCreated({ name: result.name, token: result.token });
      setName('');
      setExpires('');
      await queryClient.invalidateQueries({ queryKey: accountKeys.tokens });
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Could not create the token.');
    } finally {
      setBusy(false);
    }
  }

  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast.push('Token copied to the clipboard.');
    } catch {
      toast.push('Copy failed; select the token and copy it manually.', { tone: 'error' });
    }
  }

  async function revoke(id: string) {
    await authApi.deleteToken(id);
    toast.push('API token revoked.');
    await queryClient.invalidateQueries({ queryKey: accountKeys.tokens });
  }

  return (
    <Card className="account-section">
      <CardHeader
        title="API tokens"
        subtitle="For scripts, the CLI, and MCP clients. Shown once when created."
      />
      <CardBody>
        {created ? (
          <div className="account-token">
            <p className="account-note">
              Copy the token for <strong>{created.name}</strong> now. It will not be shown again.
            </p>
            <pre className="auth-codes" aria-label="New API token">
              {created.token}
            </pre>
            <div className="account-actions">
              <button type="button" className="btn" onClick={() => void copy(created.token)}>
                Copy token
              </button>
              <button type="button" className="btn btn-primary" onClick={() => setCreated(null)}>
                Done
              </button>
            </div>
          </div>
        ) : (
          <form className="auth-form" onSubmit={create} noValidate>
            <div className="auth-field">
              <label htmlFor="token-name">Name</label>
              <input
                id="token-name"
                className="auth-input"
                value={name}
                maxLength={100}
                onChange={(event) => setName(event.target.value)}
                placeholder="laptop-cli"
              />
            </div>
            <fieldset className="account-scopes">
              <legend className="auth-field__hint">Scopes</legend>
              {SCOPES.map((scope) => (
                <label key={scope} className="auth-check">
                  <input
                    type="checkbox"
                    checked={scopes.includes(scope)}
                    onChange={() => toggleScope(scope)}
                  />
                  <span className="mono">{scope}</span>
                </label>
              ))}
            </fieldset>
            <div className="auth-field">
              <label htmlFor="token-expiry">Expires in days (optional)</label>
              <input
                id="token-expiry"
                className="auth-input"
                type="number"
                min={1}
                max={365}
                value={expires}
                onChange={(event) => setExpires(event.target.value)}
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
                className="btn btn-primary"
                disabled={busy || !name.trim() || scopes.length === 0}
              >
                {busy ? 'Creating…' : 'Create token'}
              </button>
            </div>
          </form>
        )}

        <ul className="account-list">
          {(tokens.data?.items ?? []).map((token) => (
            <li key={token.id} className="account-list__row">
              <div>
                <p className="mono account-list__main">{token.name}</p>
                <p className="account-list__meta">
                  {token.scopes.join(', ')} · created{' '}
                  {new Date(token.created_at).toLocaleDateString()}
                  {token.last_used_at
                    ? ` · last used ${new Date(token.last_used_at).toLocaleDateString()}`
                    : ' · never used'}
                </p>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => void revoke(token.id)}>
                Revoke
              </button>
            </li>
          ))}
          {tokens.data?.items.length === 0 ? (
            <li className="account-list__meta">No API tokens yet.</li>
          ) : null}
        </ul>
      </CardBody>
    </Card>
  );
}
