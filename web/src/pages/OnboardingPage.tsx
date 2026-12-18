import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Badge, Button, Card, CardBody, CardHeader, Skeleton } from '../components/ui';
import { useToast } from '../app/ToastProvider';
import {
  firstIncomplete,
  section,
  useCompleteOnboarding,
  useContainerDetection,
  useDetect,
  useOnboarding,
  useResetOnboarding,
  useSaveStep,
  useSkipOnboarding,
  useSmokeTest,
} from '../features/onboarding/hooks';
import type { OnboardingStep, SmokeResult } from '../lib/types';

const FALLBACK_STEPS: OnboardingStep[] = [
  { id: 'environment', label: 'Environment', complete: false },
  { id: 'isolation', label: 'Isolation', complete: false },
  { id: 'toolchain', label: 'Toolchain', complete: false },
  { id: 'runtime', label: 'Runtime', complete: false },
  { id: 'models', label: 'Models', complete: false },
  { id: 'defaults', label: 'Defaults', complete: false },
  { id: 'access', label: 'Access', complete: false },
  { id: 'smoke', label: 'Smoke test', complete: false },
];

const DEPTHS = [
  { value: 'fast', label: 'Fast — rules only' },
  { value: 'balanced', label: 'Balanced — rules plus one model pass' },
  { value: 'deep', label: 'Deep — section by section' },
];

function value(state: Record<string, unknown>, key: string, fallback = ''): string {
  const found = state[key];
  return typeof found === 'string' ? found : fallback;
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

function Continue({ onClick, loading }: { onClick: () => void; loading: boolean }) {
  return (
    <div className="settings-actions">
      <Button variant="primary" loading={loading} onClick={onClick}>
        Continue
      </Button>
    </div>
  );
}

function DetectedPanel({
  state,
  onContinue,
  loading,
}: {
  state: Record<string, unknown>;
  onContinue: () => void;
  loading: boolean;
}) {
  const entries = Object.entries(state).filter(([, item]) => item !== null && item !== undefined);
  return (
    <div>
      <dl className="settings-kv">
        {entries.length === 0 ? (
          <div>
            <dt>Detection</dt>
            <dd className="mono">run to populate</dd>
          </div>
        ) : (
          entries.map(([key, item]) => (
            <div key={key}>
              <dt>{key.replace(/_/g, ' ')}</dt>
              <dd className="mono">{String(item)}</dd>
            </div>
          ))
        )}
      </dl>
      <Continue onClick={onContinue} loading={loading} />
    </div>
  );
}

function RuntimePanel({
  state,
  onContinue,
  loading,
}: {
  state: Record<string, unknown>;
  onContinue: (values: Record<string, unknown>) => void;
  loading: boolean;
}) {
  const [kind, setKind] = useState(value(state, 'kind', 'ollama'));
  const [baseUrl, setBaseUrl] = useState(value(state, 'base_url', 'http://127.0.0.1:11435'));
  const [execution, setExecution] = useState(
    value(state, 'execution', 'project-local') as string,
  );
  const [containerRuntime, setContainerRuntime] = useState('docker');
  const detection = useContainerDetection();
  const container = detection.data;

  return (
    <div>
      <div className="form-grid">
        <Field
          id="onb-execution"
          label="Where should the app run?"
          hint="Project-local uses this machine directly. Containers add OS-level isolation."
        >
          <select
            id="onb-execution"
            className="input"
            value={execution}
            onChange={(event) => setExecution(event.target.value)}
          >
            <option value="project-local">Project-local (Tier 1)</option>
            <option value="containers">Containers (Tier 2)</option>
          </select>
        </Field>
        {execution === 'containers' ? (
          <Field
            id="onb-container-runtime"
            label="Container runtime"
            hint="ClauseAI never installs a runtime without your confirmation."
          >
            <select
              id="onb-container-runtime"
              className="input"
              value={containerRuntime}
              onChange={(event) => setContainerRuntime(event.target.value)}
            >
              <option value="docker">Docker</option>
              <option value="podman">Podman (rootless)</option>
              <option value="kiri">Kiri (beta)</option>
            </select>
          </Field>
        ) : null}
        <Field id="onb-runtime-kind" label="Model runtime" hint="Ollama on the loopback interface.">
          <input
            id="onb-runtime-kind"
            className="input"
            value={kind}
            onChange={(event) => setKind(event.target.value)}
          />
        </Field>
        <Field id="onb-runtime-url" label="Base URL" hint="A loopback address on this machine.">
          <input
            id="onb-runtime-url"
            className="input"
            value={baseUrl}
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </Field>
      </div>

      {execution === 'containers' ? (
        <div className="onboarding-container">
          <Button
            variant="secondary"
            loading={detection.isPending}
            onClick={() => detection.mutate(containerRuntime)}
          >
            Check availability
          </Button>
          {container ? (
            container.available ? (
              <p className="field__hint" role="status">
                {container.runtime} {container.version} detected
                {container.rootless ? ' (rootless)' : ''}. No runtime install is
                needed.
              </p>
            ) : (
              <div role="alert" className="onboarding-container__missing">
                <p>
                  {container.error ?? `${containerRuntime} was not detected.`}
                </p>
                {container.install_command ? (
                  <>
                    <p className="field__hint">
                      Install it yourself when you are ready; this app does not run
                      the installer.
                    </p>
                    <code className="auth-token-path">{container.install_command}</code>
                    <Button
                      variant="ghost"
                      onClick={() => setExecution('project-local')}
                    >
                      Use project-local instead
                    </Button>
                  </>
                ) : null}
              </div>
            )
          ) : (
            <p className="field__hint">
              Choose a runtime and check availability before continuing.
            </p>
          )}
        </div>
      ) : null}

      <Continue
        onClick={() =>
          onContinue({
            kind,
            base_url: baseUrl,
            managed_by_clauseai: true,
            execution,
            container: container ?? null,
          })
        }
        loading={loading}
      />
    </div>
  );
}

function ModelsPanel({
  state,
  onContinue,
  loading,
}: {
  state: Record<string, unknown>;
  onContinue: (values: Record<string, unknown>) => void;
  loading: boolean;
}) {
  const [analysis, setAnalysis] = useState(value(state, 'analysis', 'qwen2.5:7b-instruct-q4_K_M'));
  const [fast, setFast] = useState(value(state, 'fast', 'qwen2.5:3b-instruct-q4_K_M'));
  const [embeddings, setEmbeddings] = useState(value(state, 'embeddings', 'nomic-embed-text'));
  return (
    <div>
      <div className="form-grid">
        <Field id="onb-model-analysis" label="Analysis model">
          <input
            id="onb-model-analysis"
            className="input"
            value={analysis}
            onChange={(event) => setAnalysis(event.target.value)}
          />
        </Field>
        <Field id="onb-model-fast" label="Fast / section model">
          <input
            id="onb-model-fast"
            className="input"
            value={fast}
            onChange={(event) => setFast(event.target.value)}
          />
        </Field>
        <Field id="onb-model-embed" label="Embeddings model">
          <input
            id="onb-model-embed"
            className="input"
            value={embeddings}
            onChange={(event) => setEmbeddings(event.target.value)}
          />
        </Field>
      </div>
      <Continue
        onClick={() => onContinue({ analysis, fast, embeddings })}
        loading={loading}
      />
    </div>
  );
}

function DefaultsPanel({
  state,
  onContinue,
  loading,
}: {
  state: Record<string, unknown>;
  onContinue: (values: Record<string, unknown>) => void;
  loading: boolean;
}) {
  const [depth, setDepth] = useState(value(state, 'depth', 'balanced'));
  const [jurisdiction, setJurisdiction] = useState(value(state, 'jurisdiction', 'generic'));
  const [language, setLanguage] = useState(value(state, 'language', 'en'));
  return (
    <div>
      <div className="form-grid">
        <Field id="onb-depth" label="Default depth">
          <select
            id="onb-depth"
            className="select"
            value={depth}
            onChange={(event) => setDepth(event.target.value)}
          >
            {DEPTHS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>
        <Field id="onb-jurisdiction" label="Default jurisdiction">
          <input
            id="onb-jurisdiction"
            className="input"
            value={jurisdiction}
            onChange={(event) => setJurisdiction(event.target.value)}
          />
        </Field>
        <Field id="onb-language" label="Language">
          <input
            id="onb-language"
            className="input"
            value={language}
            onChange={(event) => setLanguage(event.target.value)}
          />
        </Field>
      </div>
      <Continue
        onClick={() => onContinue({ depth, jurisdiction, language })}
        loading={loading}
      />
    </div>
  );
}

function AccessPanel({
  state,
  onContinue,
  loading,
}: {
  state: Record<string, unknown>;
  onContinue: (values: Record<string, unknown>) => void;
  loading: boolean;
}) {
  const [mode, setMode] = useState(value(state, 'mode', 'loopback'));
  const [policy, setPolicy] = useState(value(state, 'registration_policy', 'invite'));
  return (
    <div>
      <div className="form-grid">
        <Field
          id="onb-access-mode"
          label="Access mode"
          hint="Loopback is single-machine; LAN requires accounts."
        >
          <select
            id="onb-access-mode"
            className="select"
            value={mode}
            onChange={(event) => setMode(event.target.value)}
          >
            <option value="loopback">Loopback only</option>
            <option value="local">Local with accounts</option>
            <option value="lan">LAN with accounts</option>
          </select>
        </Field>
        <Field id="onb-access-policy" label="Registration">
          <select
            id="onb-access-policy"
            className="select"
            value={policy}
            onChange={(event) => setPolicy(event.target.value)}
          >
            <option value="invite">Invite only</option>
            <option value="bootstrap">Bootstrap token</option>
            <option value="closed">Closed</option>
            <option value="open">Open</option>
          </select>
        </Field>
      </div>
      <Continue
        onClick={() => onContinue({ mode, registration_policy: policy })}
        loading={loading}
      />
    </div>
  );
}

function SmokePanel({
  onContinue,
  loading,
}: {
  onContinue: () => void;
  loading: boolean;
}) {
  const smoke = useSmokeTest();
  const [result, setResult] = useState<SmokeResult | null>(null);

  return (
    <div>
      <p className="field__hint">
        Run the bundled sample NDA through the engine. This confirms the rule pack
        and, optionally, the model.
      </p>
      <div className="settings-actions">
        <Button
          variant="secondary"
          loading={smoke.isPending}
          onClick={() =>
            smoke.mutate(true, {
              onSuccess: (value) => setResult(value),
            })
          }
        >
          Run smoke test
        </Button>
      </div>
      {smoke.isError ? (
        <p className="field__error" role="alert">
          The smoke test failed. You can still finish; analyses may be slower.
        </p>
      ) : null}
      {result ? (
        <dl className="settings-kv" style={{ marginTop: 'var(--space-4)' }}>
          <div>
            <dt>Risk score</dt>
            <dd className="mono">
              {result.risk_score} ({result.risk_level})
            </dd>
          </div>
          <div>
            <dt>Findings</dt>
            <dd className="mono">{result.risks}</dd>
          </div>
          <div>
            <dt>Missing clauses</dt>
            <dd className="mono">{result.missing_clauses}</dd>
          </div>
          <div>
            <dt>Duration</dt>
            <dd className="mono">{result.duration_ms} ms</dd>
          </div>
        </dl>
      ) : null}
      <Continue onClick={onContinue} loading={loading} />
    </div>
  );
}

export default function OnboardingPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const status = useOnboarding();
  const detect = useDetect();
  const saveStep = useSaveStep();
  const complete = useCompleteOnboarding();
  const reset = useResetOnboarding();
  const skip = useSkipOnboarding();
  const [current, setCurrent] = useState<string | null>(null);

  const steps = status.data?.steps ?? FALLBACK_STEPS;
  const allRequired = steps
    .filter((step) => step.id !== 'smoke')
    .every((step) => step.complete);

  useEffect(() => {
    if (!status.data) return;
    if (status.data.status === 'completed') {
      setCurrent('done');
      return;
    }
    if (current === null) setCurrent(firstIncomplete(status.data) ?? 'done');
  }, [current, status.data]);

  const state = status.data?.state ?? {};

  const advance = (id: string, values: Record<string, unknown> = {}): void => {
    saveStep.mutate(
      { step: id, values },
      {
        onSuccess: (next) => {
          setCurrent(firstIncomplete(next) ?? 'done');
        },
        onError: () =>
          toast.push('That step could not be saved. Check the values.', { tone: 'error' }),
      },
    );
  };

  const finish = (): void => {
    complete.mutate(undefined, {
      onSuccess: () => {
        toast.push('Setup complete.', { tone: 'success' });
        navigate('/library');
      },
      onError: () => toast.push('Finish the required steps first.', { tone: 'error' }),
    });
  };

  const doSkip = (): void => {
    skip.mutate(undefined, {
      onSuccess: () => {
        toast.push('Skipped setup — analyses will use rules only.', { tone: 'info' });
        navigate('/library');
      },
      onError: () => toast.push('Could not skip setup.', { tone: 'error' }),
    });
  };

  const panel = useMemo(() => {
    if (!current) return <Skeleton height="8rem" />;
    if (current === 'done') {
      return (
        <div>
          <p>
            {allRequired
              ? 'ClauseAI is configured. You can change any of this later in Settings.'
              : 'Setup is not finished yet. Complete the remaining steps or skip.'}
          </p>
          <div className="settings-actions">
            <Button
              variant="primary"
              loading={complete.isPending}
              disabled={!allRequired}
              onClick={finish}
            >
              Finish setup
            </Button>
            <Button loading={reset.isPending} onClick={() => reset.mutate()}>
              Start over
            </Button>
          </div>
        </div>
      );
    }
    if (
      current === 'environment' ||
      current === 'isolation' ||
      current === 'toolchain'
    ) {
      return (
        <div>
          <div className="settings-actions" style={{ marginTop: 0 }}>
            <Button
              variant="secondary"
              loading={detect.isPending}
              onClick={() => detect.mutate()}
            >
              Re-run detection
            </Button>
          </div>
          <DetectedPanel
            state={section(state, current)}
            onContinue={() => advance(current)}
            loading={saveStep.isPending}
          />
        </div>
      );
    }
    switch (current) {
      case 'runtime':
        return (
          <RuntimePanel
            state={section(state, 'runtime')}
            onContinue={(values) => advance('runtime', values)}
            loading={saveStep.isPending}
          />
        );
      case 'models':
        return (
          <ModelsPanel
            state={section(state, 'models')}
            onContinue={(values) => advance('models', values)}
            loading={saveStep.isPending}
          />
        );
      case 'defaults':
        return (
          <DefaultsPanel
            state={section(state, 'defaults')}
            onContinue={(values) => advance('defaults', values)}
            loading={saveStep.isPending}
          />
        );
      case 'access':
        return (
          <AccessPanel
            state={section(state, 'access')}
            onContinue={(values) => advance('access', values)}
            loading={saveStep.isPending}
          />
        );
      case 'smoke':
        return <SmokePanel onContinue={() => advance('smoke')} loading={saveStep.isPending} />;
      default:
        return <Skeleton height="8rem" />;
    }
  }, [
    allRequired,
    complete.isPending,
    current,
    detect,
    finish,
    reset,
    saveStep.isPending,
    state,
  ]);

  if (status.isPending) {
    return (
      <main className="onboarding">
        <Skeleton height="12rem" />
      </main>
    );
  }

  if (status.isError) {
    return (
      <main className="onboarding">
        <h1 className="serif page-header__title">Setup</h1>
        <p className="field__hint">
          Onboarding is available to administrators on this install.
        </p>
        <Button onClick={() => navigate('/library')}>Back to library</Button>
      </main>
    );
  }

  const activeId = current ?? 'environment';
  const completedSteps = steps.filter((step) => step.complete).length;
  const progressPercent = steps.length ? Math.round((completedSteps / steps.length) * 100) : 0;

  return (
    <main className="onboarding" aria-labelledby="onboarding-heading">
      <header className="onboarding__header">
        <div>
          <p className="eyebrow">First run</p>
          <h1 id="onboarding-heading" className="serif page-header__title">
            Set up ClauseAI
          </h1>
          <p className="page-header__subtitle">
            Everything stays on this machine. You can change these choices later.
          </p>
        </div>
        <div className="onboarding__header-actions">
          <div className="onboarding__progress" aria-label={`${completedSteps} of ${steps.length} steps complete`}>
            <span className="mono">{completedSteps} / {steps.length} complete</span>
            <span className="onboarding__progress-track">
              <span style={{ width: `${progressPercent}%` }} />
            </span>
          </div>
          <Button variant="ghost" loading={skip.isPending} onClick={doSkip}>
            Skip — rules only
          </Button>
        </div>
      </header>

      <div className="onboarding__layout">
        <nav aria-label="Setup steps" className="onboarding__rail">
          <p className="onboarding__rail-label mono">Setup sequence</p>
          <ol className="stepper">
            {steps.map((step) => {
              const active = step.id === activeId;
              return (
                <li
                  key={step.id}
                  className={`stepper__item${step.complete ? ' is-complete' : ''}${
                    active ? ' is-active' : ''
                  }`}
                >
                  <span className="stepper__dot" aria-hidden="true">
                    {step.complete ? '✓' : ''}
                  </span>
                  <span className="stepper__label">{step.label}</span>
                  {active ? <Badge tone="info">current</Badge> : null}
                </li>
              );
            })}
          </ol>
        </nav>

        <Card>
          <CardHeader
            title={
              activeId === 'done'
                ? 'Done'
                : steps.find((step) => step.id === activeId)?.label ?? 'Setup'
            }
            subtitle={
              activeId === 'done'
                ? 'Summary'
                : 'Complete this step to continue.'
            }
          />
          <CardBody>{panel}</CardBody>
        </Card>
      </div>
    </main>
  );
}
