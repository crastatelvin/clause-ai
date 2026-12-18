import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  Skeleton,
  Tabs,
} from '../components/ui';
import { Icon } from '../components/ui/Icon';
import ProvidersPanel from '../features/settings/ProvidersPanel';
import { useTheme } from '../app/ThemeProvider';
import { useToast } from '../app/ToastProvider';
import { ApiError } from '../lib/api';
import {
  readSetting,
  useBackups,
  useCreateBackup,
  useDeleteAllData,
  useDeleteRulePack,
  useImportRulePack,
  useOnboardingState,
  useReadiness,
  useResetSettings,
  useRestoreBackup,
  useRulePacks,
  useSettings,
  useUpdateSettings,
} from '../features/settings/hooks';
import type { Depth } from '../lib/types';

type PanelId = 'engine' | 'providers' | 'defaults' | 'rules' | 'data' | 'appearance' | 'about';

const PANELS = [
  { id: 'engine', label: 'Engine' },
  { id: 'providers', label: 'Providers' },
  { id: 'defaults', label: 'Defaults' },
  { id: 'rules', label: 'Rules' },
  { id: 'data', label: 'Data' },
  { id: 'appearance', label: 'Appearance' },
  { id: 'about', label: 'About' },
];

const DEPTHS: Array<{ value: Depth; label: string }> = [
  { value: 'fast', label: 'Fast (rules only)' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'deep', label: 'Deep' },
];

const DELETE_PHRASE = 'DELETE ALL DATA';

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback;
}

function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="field">
      <label className="field__label" htmlFor={id}>
        {label}
      </label>
      {children}
      {hint ? <p className="field__hint">{hint}</p> : null}
    </div>
  );
}

function EnginePanel() {
  const readiness = useReadiness();
  const onboarding = useOnboardingState();
  const [testing, setTesting] = useState(false);

  const test = async (): Promise<void> => {
    setTesting(true);
    try {
      await readiness.refetch();
    } finally {
      setTesting(false);
    }
  };

  const state = onboarding.data?.state as
    | { models?: { analysis?: string; fast?: string; embeddings?: string }; runtime?: { kind?: string; base_url?: string } }
    | undefined;

  return (
    <div className="settings-panel">
      <Card>
        <CardHeader
          title="Local engine"
          subtitle="ClauseAI talks only to the engine on this machine."
          actions={
            <Button variant="primary" loading={testing} onClick={() => void test()}>
              Test connection
            </Button>
          }
        />
        <CardBody>
          {readiness.isPending ? (
            <Skeleton height="4rem" />
          ) : readiness.isError || !readiness.data ? (
            <EmptyState
              tone="error"
              title="Engine unavailable"
              body="The local API did not answer. Start it with `make api` and test again."
            />
          ) : (
            <div className="settings-status">
              <p>
                <Badge tone={readiness.data.status === 'ready' ? 'low' : 'high'}>
                  {readiness.data.status}
                </Badge>
                <span className="mono"> version {readiness.data.version}</span>
              </p>
              <ul className="settings-checks">
                {Object.entries(readiness.data.checks).map(([name, check]) => (
                  <li key={name} className="settings-checks__item">
                    <Badge tone={check.ok ? 'low' : 'critical'}>
                      {check.ok ? 'ok' : 'fail'}
                    </Badge>
                    <span className="settings-checks__name">{name}</span>
                    {check.detail ? <span className="mono field__hint">{check.detail}</span> : null}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </CardBody>
      </Card>

      <Card>
        <CardHeader
          title="Models"
          subtitle="Configured during onboarding; stored in the local config."
        />
        <CardBody>
          {onboarding.isPending ? (
            <Skeleton height="3rem" />
          ) : onboarding.isError ? (
            <p className="field__hint">Model details are available to administrators.</p>
          ) : (
            <dl className="settings-kv">
              <div>
                <dt>Runtime</dt>
                <dd className="mono">{state?.runtime?.kind ?? 'not detected'}</dd>
              </div>
              <div>
                <dt>Endpoint</dt>
                <dd className="mono">{state?.runtime?.base_url ?? '—'}</dd>
              </div>
              <div>
                <dt>Analysis model</dt>
                <dd className="mono">{state?.models?.analysis || 'Not configured'}</dd>
              </div>
              <div>
                <dt>Fast model</dt>
                <dd className="mono">{state?.models?.fast || 'Not configured'}</dd>
              </div>
              <div>
                <dt>Embeddings</dt>
                <dd className="mono">{state?.models?.embeddings || 'Not configured'}</dd>
              </div>
            </dl>
          )}
          <p className="field__hint" style={{ marginTop: 'var(--space-3)' }}>
            Add local runtimes and bring-your-own-key online providers in the Providers
            tab. API keys are encrypted at rest and never displayed again.
          </p>
        </CardBody>
      </Card>
    </div>
  );
}

function DefaultsPanel() {
  const settings = useSettings();
  const update = useUpdateSettings();
  const reset = useResetSettings();
  const toast = useToast();

  const [depth, setDepth] = useState<Depth>('balanced');
  const [language, setLanguage] = useState('en');
  const [maxPages, setMaxPages] = useState(400);
  const [floor, setFloor] = useState(0.45);
  const [redactPii, setRedactPii] = useState(false);

  useEffect(() => {
    if (!settings.data) return;
    const values = settings.data.settings;
    setDepth(readSetting(values, ['analysis', 'depth'], 'balanced') as Depth);
    setLanguage(readSetting(values, ['analysis', 'language'], 'en'));
    setMaxPages(readSetting(values, ['analysis', 'max_document_pages'], 400));
    setFloor(readSetting(values, ['analysis', 'confidence_floor'], 0.45));
    setRedactPii(Boolean(readSetting(values, ['analysis', 'redact_pii'], false)));
  }, [settings.data]);

  const save = (): void => {
    update.mutate(
      {
        analysis: {
          depth,
          language,
          max_document_pages: Number(maxPages),
          confidence_floor: Number(floor),
          redact_pii: redactPii,
        },
      },
      {
        onSuccess: () => toast.push('Defaults saved.', { tone: 'success' }),
        onError: (error) =>
          toast.push(errorMessage(error, 'Could not save defaults.'), { tone: 'error' }),
      },
    );
  };

  if (settings.isPending) return <Skeleton height="8rem" />;
  if (settings.isError) {
    return (
      <EmptyState
        tone="error"
        title="Could not load settings"
        action={<Button onClick={() => void settings.refetch()}>Retry</Button>}
      />
    );
  }

  return (
    <Card>
      <CardHeader
        title="Analysis defaults"
        subtitle="Applied to a new analysis unless the upload form overrides them."
      />
      <CardBody>
        <div className="form-grid">
          <Field id="settings-depth" label="Depth">
            <select
              id="settings-depth"
              className="select"
              value={depth}
              onChange={(event) => setDepth(event.target.value as Depth)}
            >
              {DEPTHS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </Field>

          <Field id="settings-language" label="Language">
            <input
              id="settings-language"
              className="input"
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
            />
          </Field>

          <Field id="settings-pages" label="Maximum pages" hint="Documents above this are rejected.">
            <input
              id="settings-pages"
              className="input"
              type="number"
              min={1}
              value={maxPages}
              onChange={(event) => setMaxPages(Number(event.target.value))}
            />
          </Field>

          <label className="auth-check" htmlFor="settings-redact-pii">
            <input
              id="settings-redact-pii"
              type="checkbox"
              checked={redactPii}
              onChange={(event) => setRedactPii(event.target.checked)}
            />
            <span>
              Redact emails, phone numbers, SSNs, and account numbers before the
              local model sees them. Findings still quote the original document.
            </span>
          </label>

          <Field
            id="settings-floor"
            label="Confidence floor"
            hint="Findings below this confidence are dropped (0–1)."
          >
            <input
              id="settings-floor"
              className="input"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={floor}
              onChange={(event) => setFloor(Number(event.target.value))}
            />
          </Field>
        </div>

        <div className="settings-actions">
          <Button variant="primary" loading={update.isPending} onClick={save}>
            Save defaults
          </Button>
          <Button
            loading={reset.isPending}
            onClick={() =>
              reset.mutate(undefined, {
                onSuccess: () => toast.push('Defaults reset.', { tone: 'success' }),
              })
            }
          >
            Reset to defaults
          </Button>
        </div>
      </CardBody>
    </Card>
  );
}

function RulesPanel() {
  const packs = useRulePacks();
  const importPack = useImportRulePack();
  const deletePack = useDeleteRulePack();
  const toast = useToast();
  const fileRef = useRef<HTMLInputElement>(null);

  const onImport = async (file: File): Promise<void> => {
    const content = await file.text();
    importPack.mutate(
      { content, filename: file.name },
      {
        onSuccess: () => toast.push('Rule pack imported.', { tone: 'success' }),
        onError: (error) =>
          toast.push(errorMessage(error, 'Could not import the rule pack.'), { tone: 'error' }),
      },
    );
  };

  return (
    <Card>
      <CardHeader
        title="Rule packs"
        subtitle="The core pack is built in. Import YAML to add a jurisdiction overlay."
        actions={
          <>
            <input
              ref={fileRef}
              className="ui-visually-hidden"
              type="file"
              accept=".yaml,.yml"
              aria-label="Import rule pack"
              onChange={(event) => {
                const file = event.target.files?.item(0);
                if (file) void onImport(file);
              }}
            />
            <Button loading={importPack.isPending} onClick={() => fileRef.current?.click()}>
              Import YAML
            </Button>
          </>
        }
      />
      <CardBody>
        {packs.isPending ? (
          <Skeleton height="4rem" />
        ) : packs.isError ? (
          <EmptyState tone="error" title="Could not load rule packs" />
        ) : (
          <ul className="settings-list">
            {(packs.data?.items ?? []).map((pack) => (
              <li key={pack.id} className="settings-list__item">
                <div>
                  <span className="settings-list__name">{pack.name}</span>
                  <span className="mono field__hint">
                    {' '}
                    v{pack.version} · {pack.jurisdiction} · {pack.rule_count} rules
                  </span>
                </div>
                {pack.built_in ? (
                  <Badge tone="info">Built in</Badge>
                ) : (
                  <Button
                    size="sm"
                    variant="ghost"
                    loading={deletePack.isPending}
                    onClick={() => deletePack.mutate(pack.id)}
                  >
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}

function DataPanel() {
  const backups = useBackups();
  const create = useCreateBackup();
  const restore = useRestoreBackup();
  const wipe = useDeleteAllData();
  const toast = useToast();
  const [confirmation, setConfirmation] = useState('');
  const [restoreName, setRestoreName] = useState<string | null>(null);

  return (
    <div className="settings-panel">
      <Card>
        <CardHeader
          title="Backups"
          subtitle="A backup copies the database and configuration into this project."
          actions={
            <Button
              loading={create.isPending}
              onClick={() =>
                create.mutate(undefined, {
                  onSuccess: () => toast.push('Backup created.', { tone: 'success' }),
                  onError: (error) =>
                    toast.push(errorMessage(error, 'Could not create a backup.'), {
                      tone: 'error',
                    }),
                })
              }
            >
              Create backup
            </Button>
          }
        />
        <CardBody>
          {backups.isPending ? (
            <Skeleton height="4rem" />
          ) : backups.isError ? (
            <EmptyState tone="error" title="Could not list backups" />
          ) : (backups.data?.items.length ?? 0) === 0 ? (
            <p className="field__hint">No backups yet.</p>
          ) : (
            <ul className="settings-list">
              {backups.data?.items.map((backup) => (
                <li key={backup.name} className="settings-list__item">
                  <div>
                    <span className="settings-list__name mono">{backup.name}</span>
                    <span className="mono field__hint">
                      {' '}
                      · {backup.entries} files · {backup.size_bytes} bytes
                    </span>
                  </div>
                  {restoreName === backup.name ? (
                    <div className="settings-inline-confirm">
                      <span className="field__hint">Restore this backup?</span>
                      <Button
                        size="sm"
                        variant="danger"
                        loading={restore.isPending}
                        onClick={() =>
                          restore.mutate(backup.name, {
                            onSuccess: () =>
                              toast.push('Backup restored. Restart the app.', {
                                tone: 'success',
                              }),
                            onError: (error) =>
                              toast.push(errorMessage(error, 'Restore failed.'), {
                                tone: 'error',
                              }),
                          })
                        }
                      >
                        Restore
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setRestoreName(null)}>
                        Cancel
                      </Button>
                    </div>
                  ) : (
                    <Button size="sm" onClick={() => setRestoreName(backup.name)}>
                      Restore
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>

      <Card className="settings-danger">
        <CardHeader
          title="Delete all data"
          subtitle="Removes documents, analyses, accounts, and settings from this machine."
        />
        <CardBody>
          <Field
            id="settings-delete-confirm"
            label={`Type ${DELETE_PHRASE} to confirm`}
            hint="This cannot be undone unless you have a backup."
          >
            <input
              id="settings-delete-confirm"
              className="input"
              value={confirmation}
              autoComplete="off"
              onChange={(event) => setConfirmation(event.target.value)}
            />
          </Field>
          <div className="settings-actions">
            <Button
              variant="danger"
              disabled={confirmation.trim().toUpperCase() !== DELETE_PHRASE}
              loading={wipe.isPending}
              onClick={() =>
                wipe.mutate(confirmation, {
                  onSuccess: (result) =>
                    toast.push(`Deleted ${result.rows_deleted} rows.`, { tone: 'success' }),
                  onError: (error) =>
                    toast.push(errorMessage(error, 'Delete failed.'), { tone: 'error' }),
                })
              }
            >
              Delete everything
            </Button>
          </div>
        </CardBody>
      </Card>
    </div>
  );
}

function AppearancePanel() {
  const { theme, setTheme } = useTheme();
  return (
    <Card>
      <CardHeader title="Appearance" subtitle="The palette follows this preference." />
      <CardBody>
        <div className="settings-theme" role="radiogroup" aria-label="Theme">
          {(['light', 'dark'] as const).map((option) => (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={theme === option}
              className={`settings-theme__option${theme === option ? ' is-active' : ''}`}
              onClick={() => setTheme(option)}
            >
              <span className={`settings-theme__swatch settings-theme__swatch--${option}`} />
              {option === 'light' ? 'Light (cream)' : 'Dark (espresso)'}
            </button>
          ))}
        </div>
      </CardBody>
    </Card>
  );
}

function AboutPanel() {
  const readiness = useReadiness();
  return (
    <Card>
      <CardHeader title="About ClauseAI" subtitle="Local-first contract risk analysis." />
      <CardBody>
        <dl className="settings-kv">
          <div>
            <dt>Version</dt>
            <dd className="mono">{readiness.data?.version ?? '—'}</dd>
          </div>
          <div>
            <dt>License</dt>
            <dd className="mono">MIT</dd>
          </div>
          <div>
            <dt>Data location</dt>
            <dd className="mono">This machine only</dd>
          </div>
        </dl>
        <p className="field__hint" style={{ marginTop: 'var(--space-3)' }}>
          ClauseAI is not a law firm and does not provide legal advice. Reports are
          decision-support output and must be reviewed by a qualified professional.
        </p>
      </CardBody>
    </Card>
  );
}

export default function SettingsPage() {
  const [panel, setPanel] = useState<PanelId>('engine');

  const content = useMemo(() => {
    switch (panel) {
      case 'providers':
        return <ProvidersPanel />;
      case 'defaults':
        return <DefaultsPanel />;
      case 'rules':
        return <RulesPanel />;
      case 'data':
        return <DataPanel />;
      case 'appearance':
        return <AppearancePanel />;
      case 'about':
        return <AboutPanel />;
      case 'engine':
      default:
        return <EnginePanel />;
    }
  }, [panel]);

  return (
    <section aria-labelledby="settings-heading" className="settings-page">
      <header className="page-header page-header--hero">
        <div>
          <p className="eyebrow">Settings</p>
          <h1 id="settings-heading" className="serif page-header__title">
            Configuration
          </h1>
          <p className="page-header__subtitle">
            Runtime, providers, defaults, rule packs, backups, and appearance.
          </p>
        </div>
        <span className="page-header__pill">
          <Icon name="settings" size={14} />
          Local configuration
        </span>
      </header>

      <div className="settings-shell">
        <Tabs
          label="Settings sections"
          value={panel}
          onChange={(id) => setPanel(id as PanelId)}
          items={PANELS}
        >
          {content}
        </Tabs>
      </div>
    </section>
  );
}
