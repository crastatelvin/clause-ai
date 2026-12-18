import { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  Dialog,
  EmptyState,
  Skeleton,
} from '../../components/ui';
import { Icon } from '../../components/ui/Icon';
import { ApiError } from '../../lib/api';
import { useToast } from '../../app/ToastProvider';
import type {
  ProviderCreateInput,
  ProviderInfo,
  ProviderPreset,
  ProviderTask,
  ProviderTestResult,
  ProviderUpdateInput,
} from '../../lib/types';
import {
  useCreateProvider,
  useDeleteProvider,
  useProviders,
  useRestoreOffline,
  useTestProvider,
  useUpdateProvider,
  useUpdateRouting,
} from './hooks';

const TASKS: Array<{ id: string; label: string; hint: string }> = [
  { id: 'analysis', label: 'Analysis', hint: 'Full report pass' },
  { id: 'section', label: 'Section', hint: 'Deep section summaries' },
  { id: 'chat', label: 'Chat', hint: 'Grounded Q&A' },
  { id: 'embeddings', label: 'Embeddings', hint: 'Retrieval vectors' },
];

const DEFAULT_TASK_MODEL: Record<string, string> = {
  analysis: 'gpt-4.1-mini',
  section: 'gpt-4.1-mini',
  chat: 'gpt-4.1-mini',
  embeddings: 'text-embedding-3-small',
};

function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function isLoopbackBase(value: string): boolean {
  try {
    const url = new URL(value);
    return ['127.0.0.1', 'localhost', '::1', '[::1]'].includes(url.hostname);
  } catch {
    return false;
  }
}

function isOnlinePreset(preset: ProviderPreset, baseUrl: string): boolean {
  if (preset.id === 'mock') return false;
  const target = baseUrl.trim() || preset.base_url;
  return !isLoopbackBase(target);
}

interface AddDraft {
  presetId: string;
  label: string;
  baseUrl: string;
  apiKey: string;
  apiVersion: string;
  apiKeyHeader: string;
  allowOnline: boolean;
}

interface EditDraft {
  label: string;
  baseUrl: string;
  apiKey: string;
  clearKey: boolean;
  apiVersion: string;
  apiKeyHeader: string;
  enabled: boolean;
  allowOnline: boolean;
}

function addDraftFor(preset: ProviderPreset): AddDraft {
  return {
    presetId: preset.id,
    label: preset.label,
    baseUrl: preset.base_url,
    apiKey: '',
    apiVersion: preset.api_version ?? '',
    apiKeyHeader: preset.api_key_header ?? '',
    allowOnline: false,
  };
}

function editDraftFor(provider: ProviderInfo): EditDraft {
  return {
    label: provider.label,
    baseUrl: provider.base_url,
    apiKey: '',
    clearKey: false,
    apiVersion: provider.api_version ?? '',
    apiKeyHeader: provider.api_key_header ?? '',
    enabled: provider.enabled,
    allowOnline: false,
  };
}

function taskDraft(tasks: Record<string, ProviderTask>): Record<string, { provider: string; model: string }> {
  const draft: Record<string, { provider: string; model: string }> = {};
  for (const task of TASKS) {
    const current = tasks[task.id];
    draft[task.id] = {
      provider: current?.provider ?? '',
      model: current?.model ?? '',
    };
  }
  return draft;
}

function ProviderRow({
  provider,
  testing,
  testResult,
  removing,
  onTest,
  onEdit,
  onRemove,
  onCancelRemove,
}: {
  provider: ProviderInfo;
  testing: boolean;
  testResult?: ProviderTestResult;
  removing: boolean;
  onTest: () => void;
  onEdit: () => void;
  onRemove: () => void;
  onCancelRemove: () => void;
}) {
  return (
    <li className="providers-list__item">
      <div className="providers-list__main">
        <span className={`providers-list__glyph${provider.local ? '' : ' is-online'}`} aria-hidden="true">
          <Icon name={provider.local ? 'shield' : 'cloud'} size={17} />
        </span>
        <div className="providers-list__copy">
          <div className="providers-list__title">
            <span className="providers-list__name">{provider.label}</span>
            <Badge tone={provider.local ? 'low' : 'medium'}>
              {provider.local ? 'Local' : 'Online'}
            </Badge>
            {!provider.enabled ? <Badge tone="neutral">Disabled</Badge> : null}
            {provider.has_api_key ? <Badge tone="info">Key saved</Badge> : null}
          </div>
          <p className="providers-list__meta mono">{provider.base_url || 'No endpoint'}</p>
          <p className="providers-list__meta">
            {provider.type}
            {provider.api_key_hint ? ` · ${provider.api_key_hint}` : ''}
            {provider.source === 'config' ? ' · from config' : ' · saved in settings'}
          </p>
        </div>
      </div>
      <div className="providers-list__actions">
        <Button size="sm" variant="ghost" loading={testing} onClick={onTest}>
          Test
        </Button>
        <Button size="sm" variant="ghost" onClick={onEdit}>
          Edit
        </Button>
        {provider.removable ? (
          removing ? (
            <span className="settings-inline-confirm">
              <Button size="sm" variant="danger" onClick={onRemove}>
                Remove
              </Button>
              <Button size="sm" variant="ghost" onClick={onCancelRemove}>
                Cancel
              </Button>
            </span>
          ) : (
            <Button size="sm" variant="ghost" onClick={onRemove}>
              Remove
            </Button>
          )
        ) : null}
      </div>
      {testResult ? (
        <p
          className={`providers-list__test${testResult.ok ? ' is-ok' : ' is-error'}`}
          role="status"
        >
          {testResult.ok
            ? `Reachable · ${testResult.model_count} model${testResult.model_count === 1 ? '' : 's'} · ${testResult.duration_ms} ms`
            : testResult.error ?? 'Connection failed.'}
        </p>
      ) : null}
    </li>
  );
}

export default function ProvidersPanel() {
  const query = useProviders();
  const createProvider = useCreateProvider();
  const updateProvider = useUpdateProvider();
  const deleteProvider = useDeleteProvider();
  const testProvider = useTestProvider();
  const updateRouting = useUpdateRouting();
  const restoreOffline = useRestoreOffline();
  const toast = useToast();

  const page = query.data;
  const presets = page?.presets ?? [];
  const [addOpen, setAddOpen] = useState(false);
  const [addDraft, setAddDraft] = useState<AddDraft>(() => addDraftFor(presets[0] ?? {
    id: 'openai', label: 'OpenAI', type: 'openai_compat', base_url: 'https://api.openai.com/v1',
    description: '', local: false, requires_key: true, requires_base_url: false,
    api_version: null, api_key_header: null, embedding_supported: true,
    task_models: {}, model_hints: {},
  }));
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);
  const [removeId, setRemoveId] = useState<string | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult>>({});
  const [routing, setRouting] = useState<Record<string, { provider: string; model: string }>>({});

  const presetsById = useMemo(
    () => Object.fromEntries(presets.map((preset) => [preset.id, preset])),
    [presets],
  );
  const selectedPreset = presetsById[addDraft.presetId];
  const editingProvider = page?.providers.find((item) => item.id === editingId) ?? null;
  const addablePresets = useMemo(
    () =>
      presets.filter(
        (preset) =>
          preset.id === 'custom' ||
          !(page?.providers ?? []).some(
            (provider) => provider.id === preset.id || provider.preset === preset.id,
          ),
      ),
    [presets, page],
  );

  useEffect(() => {
    if (!page) return;
    setRouting(taskDraft(page.tasks));
  }, [page]);

  useEffect(() => {
    if (!addOpen || !presets.length) return;
    if (!presetsById[addDraft.presetId]) {
      const first = presets[0];
      if (first) setAddDraft(addDraftFor(first));
    }
  }, [addOpen, addDraft.presetId, presets, presetsById]);

  if (query.isPending) return <Skeleton height="12rem" />;
  if (query.isError || !page) {
    return (
      <EmptyState
        tone="error"
        title="Could not load providers"
        body="The provider configuration endpoint did not answer."
        action={<Button onClick={() => void query.refetch()}>Retry</Button>}
      />
    );
  }

  const addIsOnline = selectedPreset ? isOnlinePreset(selectedPreset, addDraft.baseUrl) : false;
  const addDisabled =
    createProvider.isPending ||
    !selectedPreset ||
    (selectedPreset.requires_base_url && !addDraft.baseUrl.trim()) ||
    (selectedPreset.requires_key && !addDraft.apiKey.trim()) ||
    (addIsOnline && !addDraft.allowOnline);

  const editIsOnline = editingProvider
    ? editDraft
      ? !isLoopbackBase(editDraft.baseUrl) && editingProvider.type !== 'mock'
      : !editingProvider.local
    : false;
  const editNeedsConsent = Boolean(editIsOnline && editDraft?.enabled && page.offline);

  function openAdd(): void {
    const first = addablePresets[0] ?? presets[0];
    if (first) setAddDraft(addDraftFor(first));
    setAddOpen(true);
  }

  function selectPreset(presetId: string): void {
    const preset = presetsById[presetId];
    if (preset) setAddDraft(addDraftFor(preset));
  }

  function submitAdd(event: React.FormEvent): void {
    event.preventDefault();
    if (!selectedPreset || addDisabled) return;
    const input: ProviderCreateInput = {
      preset: selectedPreset.id,
      label: addDraft.label.trim() || selectedPreset.label,
      base_url: addDraft.baseUrl.trim() || undefined,
      api_key: addDraft.apiKey.trim() || undefined,
      api_version: addDraft.apiVersion.trim() || undefined,
      api_key_header: addDraft.apiKeyHeader.trim() || undefined,
      allow_online: addIsOnline ? addDraft.allowOnline : false,
    };
    createProvider.mutate(input, {
      onSuccess: () => {
        toast.push(`${input.label} saved.`, { tone: 'success' });
        setAddOpen(false);
      },
      onError: (error) =>
        toast.push(messageOf(error, 'Could not save the provider.'), { tone: 'error' }),
    });
  }

  function openEdit(provider: ProviderInfo): void {
    setEditingId(provider.id);
    setEditDraft(editDraftFor(provider));
  }

  function submitEdit(event: React.FormEvent): void {
    event.preventDefault();
    if (!editingProvider || !editDraft || !page) return;
    const patch: ProviderUpdateInput = {
      label: editDraft.label.trim(),
      base_url: editDraft.baseUrl.trim(),
      enabled: editDraft.enabled,
      api_version: editDraft.apiVersion.trim(),
      api_key_header: editDraft.apiKeyHeader.trim(),
      allow_online: editNeedsConsent ? editDraft.allowOnline : !page.offline,
    };
    if (editDraft.apiKey.trim()) patch.api_key = editDraft.apiKey.trim();
    if (editDraft.clearKey) patch.clear_api_key = true;
    if (editNeedsConsent && !editDraft.allowOnline) {
      toast.push('Confirm online processing before saving.', { tone: 'error' });
      return;
    }
    updateProvider.mutate(
      { providerId: editingProvider.id, patch },
      {
        onSuccess: () => {
          toast.push('Provider updated.', { tone: 'success' });
          setEditingId(null);
          setEditDraft(null);
        },
        onError: (error) =>
          toast.push(messageOf(error, 'Could not update the provider.'), { tone: 'error' }),
      },
    );
  }

  function runTest(providerId: string): void {
    setTestingId(providerId);
    testProvider
      .mutateAsync(providerId)
      .then((result) => {
        setTestResults((current) => ({ ...current, [providerId]: result }));
      })
      .catch((error: unknown) => {
        setTestResults((current) => ({
          ...current,
          [providerId]: {
            ok: false,
            provider: providerId,
            version: null,
            models: [],
            model_count: 0,
            error: messageOf(error, 'Connection failed.'),
            duration_ms: 0,
          },
        }));
      })
      .finally(() => setTestingId(null));
  }

  function remove(providerId: string): void {
    deleteProvider.mutate(providerId, {
      onSuccess: () => {
        toast.push('Provider removed.', { tone: 'success' });
        setRemoveId(null);
      },
      onError: (error) =>
        toast.push(messageOf(error, 'Could not remove the provider.'), { tone: 'error' }),
    });
  }

  function saveRouting(): void {
    if (!page) return;
    const selectedOnline = Object.values(routing).some((item) => {
      const provider = page.providers.find((candidate) => candidate.id === item.provider);
      return Boolean(provider && !provider.local);
    });
    updateRouting.mutate(
      { tasks: routing, allow_online: selectedOnline },
      {
        onSuccess: () => toast.push('Task routing saved.', { tone: 'success' }),
        onError: (error) =>
          toast.push(messageOf(error, 'Could not save routing.'), { tone: 'error' }),
      },
    );
  }

  const enabledProviders = page.providers.filter((item) => item.enabled);

  return (
    <div className="settings-panel providers-panel">
      <Card>
        <CardHeader
          title="Provider access"
          subtitle="Local models stay the default. Bring your own key for an online provider only when you choose to."
          actions={
            <Badge tone={page.offline ? 'low' : 'high'}>
              {page.offline ? 'Offline enforced' : 'Online enabled'}
            </Badge>
          }
        />
        <CardBody>
          <div className={`providers-banner${page.offline ? ' is-local' : ' is-online'}`}>
            <span className="providers-banner__icon" aria-hidden="true">
              <Icon name={page.offline ? 'lock' : 'cloud'} size={17} />
            </span>
            <div>
              {page.offline ? (
                <>
                  <strong>Nothing leaves this machine.</strong>
                  <p>
                    Online providers are blocked by the offline guard. Adding one requires explicit
                    approval and switches offline mode off for future analyses.
                  </p>
                </>
              ) : (
                <>
                  <strong>Online processing is enabled.</strong>
                  <p>
                    Contract text can be sent to{' '}
                    {page.online_active.length ? page.online_active.join(', ') : 'no active online provider'}.
                    Keys are stored encrypted on this machine and are never displayed again.
                  </p>
                </>
              )}
            </div>
            {page.can_restore_offline ? (
              <Button
                size="sm"
                loading={restoreOffline.isPending}
                onClick={() =>
                  restoreOffline.mutate(undefined, {
                    onSuccess: () => toast.push('Offline-only mode restored.', { tone: 'success' }),
                    onError: (error) =>
                      toast.push(messageOf(error, 'Could not restore offline mode.'), { tone: 'error' }),
                  })
                }
              >
                Restore offline mode
              </Button>
            ) : null}
          </div>
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Configured providers"
          subtitle="Local runtimes and bring-your-own-key online endpoints."
          actions={
            <Button variant="primary" leading={<Icon name="plus" size={15} />} onClick={openAdd}>
              Add provider
            </Button>
          }
        />
        <CardBody>
          <ul className="providers-list">
            {page.providers.map((provider) => (
              <ProviderRow
                key={provider.id}
                provider={provider}
                testing={testingId === provider.id}
                testResult={testResults[provider.id]}
                removing={removeId === provider.id}
                onTest={() => runTest(provider.id)}
                onEdit={() => openEdit(provider)}
                onRemove={() => {
                  if (removeId === provider.id) remove(provider.id);
                  else setRemoveId(provider.id);
                }}
                onCancelRemove={() => setRemoveId(null)}
              />
            ))}
          </ul>
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Task routing"
          subtitle="Pick the provider and model for each task. Models are free text so new ids work without an upgrade."
        />
        <CardBody>
          <div className="providers-routing">
            {TASKS.map((task) => {
              const value = routing[task.id] ?? { provider: '', model: '' };
              const choices = enabledProviders.filter(
                (item) => task.id !== 'embeddings' || item.embedding_supported,
              );
              const activeProvider = page.providers.find((item) => item.id === value.provider);
              const hints = activeProvider?.model_hints?.[task.id] ?? [];
              const tested = testResults[value.provider]?.models ?? [];
              const listId = `provider-models-${task.id}`;
              return (
                <div key={task.id} className="providers-routing__row">
                  <div className="providers-routing__label">
                    <label className="field__label" htmlFor={`routing-provider-${task.id}`}>
                      {task.label}
                    </label>
                    <p className="field__hint">{task.hint}</p>
                  </div>
                  <select
                    id={`routing-provider-${task.id}`}
                    className="select"
                    value={value.provider}
                    onChange={(event) =>
                      setRouting((current) => ({
                        ...current,
                        [task.id]: {
                          provider: event.target.value,
                          model:
                            current[task.id]?.model ||
                            DEFAULT_TASK_MODEL[task.id] ||
                            '',
                        },
                      }))
                    }
                  >
                    {choices.map((provider) => (
                      <option key={provider.id} value={provider.id}>
                        {provider.label}
                      </option>
                    ))}
                  </select>
                  <input
                    className="input mono"
                    aria-label={`${task.label} model`}
                    list={listId}
                    value={value.model}
                    placeholder="model id"
                    onChange={(event) =>
                      setRouting((current) => ({
                        ...current,
                        [task.id]: { provider: value.provider, model: event.target.value },
                      }))
                    }
                  />
                  <datalist id={listId}>
                    {[...new Set([...hints, ...tested])].map((model) => (
                      <option key={model} value={model} />
                    ))}
                  </datalist>
                </div>
              );
            })}
          </div>
          <div className="settings-actions">
            <Button variant="primary" loading={updateRouting.isPending} onClick={saveRouting}>
              Save routing
            </Button>
          </div>
        </CardBody>
      </Card>

      <Dialog open={addOpen} onClose={() => setAddOpen(false)} title="Add a provider">
        <form className="auth-form providers-form" onSubmit={submitAdd} noValidate>
          <div className="field">
            <label className="field__label" htmlFor="provider-preset">
              Provider
            </label>
            <select
              id="provider-preset"
              className="select"
              value={addDraft.presetId}
              onChange={(event) => selectPreset(event.target.value)}
            >
              {addablePresets.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label} · {preset.local ? 'local' : 'online'}
                </option>
              ))}
            </select>
            {selectedPreset ? <p className="field__hint">{selectedPreset.description}</p> : null}
          </div>
          <div className="field">
            <label className="field__label" htmlFor="provider-label">
              Display name
            </label>
            <input
              id="provider-label"
              className="input"
              value={addDraft.label}
              onChange={(event) => setAddDraft((draft) => ({ ...draft, label: event.target.value }))}
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="provider-base-url">
              Endpoint URL
            </label>
            <input
              id="provider-base-url"
              className="input mono"
              value={addDraft.baseUrl}
              placeholder="https://…/v1"
              onChange={(event) =>
                setAddDraft((draft) => ({ ...draft, baseUrl: event.target.value }))
              }
            />
            {selectedPreset?.requires_base_url ? (
              <p className="field__hint">Required for this provider.</p>
            ) : null}
          </div>
          <div className="field">
            <label className="field__label" htmlFor="provider-api-key">
              API key {selectedPreset?.requires_key ? '' : '(optional)'}
            </label>
            <input
              id="provider-api-key"
              className="input mono"
              type="password"
              autoComplete="off"
              value={addDraft.apiKey}
              placeholder={selectedPreset?.requires_key ? 'Paste your key' : 'Not needed for local runtimes'}
              onChange={(event) =>
                setAddDraft((draft) => ({ ...draft, apiKey: event.target.value }))
              }
            />
            <p className="field__hint">
              Encrypted at rest on this machine and never shown again after saving.
            </p>
          </div>
          <details className="providers-advanced">
            <summary>Advanced options</summary>
            <div className="form-grid">
              <div className="field">
                <label className="field__label" htmlFor="provider-api-version">
                  API version
                </label>
                <input
                  id="provider-api-version"
                  className="input mono"
                  value={addDraft.apiVersion}
                  placeholder="e.g. 2024-10-21"
                  onChange={(event) =>
                    setAddDraft((draft) => ({ ...draft, apiVersion: event.target.value }))
                  }
                />
              </div>
              <div className="field">
                <label className="field__label" htmlFor="provider-key-header">
                  Key header
                </label>
                <input
                  id="provider-key-header"
                  className="input mono"
                  value={addDraft.apiKeyHeader}
                  placeholder="Authorization (Bearer) by default"
                  onChange={(event) =>
                    setAddDraft((draft) => ({ ...draft, apiKeyHeader: event.target.value }))
                  }
                />
              </div>
            </div>
          </details>
          {addIsOnline ? (
            <label className="auth-check providers-consent" htmlFor="provider-allow-online">
              <input
                id="provider-allow-online"
                type="checkbox"
                checked={addDraft.allowOnline}
                onChange={(event) =>
                  setAddDraft((draft) => ({ ...draft, allowOnline: event.target.checked }))
                }
              />
              <span>
                I understand contract text will leave this machine and be sent to{' '}
                {addDraft.label || selectedPreset?.label || 'this provider'}.
              </span>
            </label>
          ) : null}
          <div className="settings-actions">
            <Button type="submit" variant="primary" loading={createProvider.isPending} disabled={addDisabled}>
              Save provider
            </Button>
            <Button type="button" onClick={() => setAddOpen(false)}>
              Cancel
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={editingProvider !== null}
        onClose={() => {
          setEditingId(null);
          setEditDraft(null);
        }}
        title={`Configure ${editingProvider?.label ?? 'provider'}`}
      >
        {editingProvider && editDraft ? (
          <form className="auth-form providers-form" onSubmit={submitEdit} noValidate>
            <div className="field">
              <label className="field__label" htmlFor="edit-provider-label">
                Display name
              </label>
              <input
                id="edit-provider-label"
                className="input"
                value={editDraft.label}
                onChange={(event) =>
                  setEditDraft((draft) => (draft ? { ...draft, label: event.target.value } : draft))
                }
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="edit-provider-base-url">
                Endpoint URL
              </label>
              <input
                id="edit-provider-base-url"
                className="input mono"
                value={editDraft.baseUrl}
                onChange={(event) =>
                  setEditDraft((draft) =>
                    draft ? { ...draft, baseUrl: event.target.value } : draft,
                  )
                }
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="edit-provider-api-key">
                Replace API key
              </label>
              <input
                id="edit-provider-api-key"
                className="input mono"
                type="password"
                autoComplete="off"
                value={editDraft.apiKey}
                placeholder={
                  editingProvider.has_api_key
                    ? `${editingProvider.api_key_hint ?? 'saved key'} — leave blank to keep`
                    : 'No key saved'
                }
                onChange={(event) =>
                  setEditDraft((draft) =>
                    draft ? { ...draft, apiKey: event.target.value } : draft,
                  )
                }
              />
              {editingProvider.has_api_key ? (
                <label className="auth-check" htmlFor="edit-provider-clear-key">
                  <input
                    id="edit-provider-clear-key"
                    type="checkbox"
                    checked={editDraft.clearKey}
                    onChange={(event) =>
                      setEditDraft((draft) =>
                        draft ? { ...draft, clearKey: event.target.checked, apiKey: '' } : draft,
                      )
                    }
                  />
                  <span>Remove the saved API key</span>
                </label>
              ) : null}
            </div>
            <details className="providers-advanced">
              <summary>Advanced options</summary>
              <div className="form-grid">
                <div className="field">
                  <label className="field__label" htmlFor="edit-provider-api-version">
                    API version
                  </label>
                  <input
                    id="edit-provider-api-version"
                    className="input mono"
                    value={editDraft.apiVersion}
                    onChange={(event) =>
                      setEditDraft((draft) =>
                        draft ? { ...draft, apiVersion: event.target.value } : draft,
                      )
                    }
                  />
                </div>
                <div className="field">
                  <label className="field__label" htmlFor="edit-provider-key-header">
                    Key header
                  </label>
                  <input
                    id="edit-provider-key-header"
                    className="input mono"
                    value={editDraft.apiKeyHeader}
                    onChange={(event) =>
                      setEditDraft((draft) =>
                        draft ? { ...draft, apiKeyHeader: event.target.value } : draft,
                      )
                    }
                  />
                </div>
              </div>
            </details>
            <label className="auth-check" htmlFor="edit-provider-enabled">
              <input
                id="edit-provider-enabled"
                type="checkbox"
                checked={editDraft.enabled}
                onChange={(event) =>
                  setEditDraft((draft) =>
                    draft ? { ...draft, enabled: event.target.checked } : draft,
                  )
                }
              />
              <span>Enabled for routing</span>
            </label>
            {editNeedsConsent ? (
              <label className="auth-check providers-consent" htmlFor="edit-provider-allow-online">
                <input
                  id="edit-provider-allow-online"
                  type="checkbox"
                  checked={editDraft.allowOnline}
                  onChange={(event) =>
                    setEditDraft((draft) =>
                      draft ? { ...draft, allowOnline: event.target.checked } : draft,
                    )
                  }
                />
                <span>Allow online processing for this provider.</span>
              </label>
            ) : null}
            <div className="settings-actions">
              <Button
                type="submit"
                variant="primary"
                loading={updateProvider.isPending}
                disabled={editDraft.clearKey && !editingProvider.has_api_key}
              >
                Save changes
              </Button>
              <Button
                type="button"
                onClick={() => {
                  setEditingId(null);
                  setEditDraft(null);
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        ) : null}
      </Dialog>
    </div>
  );
}
