import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ProgressBar,
} from '../components/ui';
import { Icon } from '../components/ui/Icon';
import { FileDrop } from '../features/upload/FileDrop';
import {
  DEPTH_OPTIONS,
  JURISDICTION_OPTIONS,
  LANGUAGE_OPTIONS,
  formatBytes,
  validateFile,
} from '../features/upload/options';
import { useAnalyzeDocument, type AnalyzeStage } from '../features/upload/hooks';
import { documentsApi } from '../lib/api';
import { queryKeys } from '../app/queryClient';
import { useToast } from '../app/ToastProvider';
import { ApiError } from '../lib/api';
import type { Depth } from '../lib/types';

const STAGE_LABEL: Record<AnalyzeStage, string> = {
  uploading: 'Uploading and parsing the document…',
  queuing: 'Queuing the analysis job…',
};

const FLOW_STEPS = [
  { id: 1, label: 'Select', hint: 'Add a contract' },
  { id: 2, label: 'Configure', hint: 'Depth and law' },
  { id: 3, label: 'Analyze', hint: 'Local engine' },
];

export default function UploadPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | undefined>();
  const [depth, setDepth] = useState<Depth>('balanced');
  const [jurisdiction, setJurisdiction] = useState('generic');
  const [language, setLanguage] = useState('en');
  const [model, setModel] = useState('');
  const [stage, setStage] = useState<AnalyzeStage | null>(null);

  const analyze = useAnalyzeDocument((event) => setStage(event.stage));

  const recent = useQuery({
    queryKey: queryKeys.documents({ recent: true }),
    queryFn: () => documentsApi.list({ limit: 5 }),
  });

  const depthHint = useMemo(
    () => DEPTH_OPTIONS.find((option) => option.value === depth)?.hint ?? '',
    [depth],
  );

  const onFile = (selected: File | null): void => {
    if (!selected) {
      setFile(null);
      setFileError(undefined);
      return;
    }
    const result = validateFile(selected);
    if (!result.ok) {
      setFile(null);
      setFileError(result.message);
      return;
    }
    setFile(selected);
    setFileError(undefined);
  };

  const submit = (event: React.FormEvent): void => {
    event.preventDefault();
    if (!file) {
      setFileError('Choose a contract file first.');
      return;
    }
    const result = validateFile(file);
    if (!result.ok) {
      setFileError(result.message);
      return;
    }

    analyze.mutate(
      {
        file,
        depth,
        jurisdiction,
        language,
        useLlm: depth !== 'fast',
        model: model.trim() ? model.trim() : null,
      },
      {
        onSuccess: (accepted) => {
          toast.push('Analysis queued.', { tone: 'success' });
          navigate(`/analysis/${accepted.analysis_id}`);
        },
        onError: (error) => {
          setStage(null);
          const message =
            error instanceof ApiError ? error.message : 'The upload could not be completed.';
          setFileError(message);
          toast.push(message, { tone: 'error' });
        },
      },
    );
  };

  const busy = analyze.isPending;
  const activeStep = file ? (busy ? 3 : 2) : 1;

  return (
    <section aria-labelledby="upload-heading" className="upload-page">
      <header className="page-header page-header--hero">
        <div>
          <p className="eyebrow">New analysis</p>
          <h1 id="upload-heading" className="serif page-header__title">
            Analyze a contract
          </h1>
          <p className="page-header__subtitle">
            The document never leaves this machine. Everything runs against the local
            model.
          </p>
        </div>
        <span className="page-header__pill">
          <Icon name="shield" size={14} />
          Local-only pipeline
        </span>
      </header>

      <ol className="flow-steps" aria-label="Analysis steps">
        {FLOW_STEPS.map((step) => {
          const done = step.id < activeStep;
          const active = step.id === activeStep;
          return (
            <li
              key={step.id}
              className={`flow-step${active ? ' is-active' : ''}${done ? ' is-done' : ''}`}
            >
              <span className="flow-step__dot mono">
                {done ? <Icon name="check" size={13} /> : `0${step.id}`}
              </span>
              <span className="flow-step__copy">
                <span className="flow-step__label">{step.label}</span>
                <span className="flow-step__hint">{step.hint}</span>
              </span>
            </li>
          );
        })}
      </ol>

      <form onSubmit={submit} className="upload-grid" noValidate>
        <div className="upload-grid__main">
          <Card className="upload-card">
            <CardHeader
              title="Select the contract"
              subtitle="One PDF, DOCX, plain text, or Markdown file at a time."
            />
            <CardBody>
              <FileDrop
                file={file}
                onFile={onFile}
                invalidMessage={fileError}
                disabled={busy}
              />
            </CardBody>
          </Card>

          <Card className="upload-card">
            <CardHeader
              title="Analysis parameters"
              subtitle="Defaults suit most contracts; change them when the law or depth matters."
            />
            <CardBody>
              <div className="form-grid">
                <div className="field">
                  <label className="field__label" htmlFor="upload-depth">
                    Depth
                  </label>
                  <div className="select-wrap">
                    <select
                      id="upload-depth"
                      className="select"
                      value={depth}
                      disabled={busy}
                      onChange={(event) => setDepth(event.target.value as Depth)}
                    >
                      {DEPTH_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                    <Icon name="chevron-down" size={14} />
                  </div>
                  <p className="field__hint">{depthHint}</p>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="upload-jurisdiction">
                    Jurisdiction
                  </label>
                  <div className="select-wrap">
                    <select
                      id="upload-jurisdiction"
                      className="select"
                      value={jurisdiction}
                      disabled={busy}
                      onChange={(event) => setJurisdiction(event.target.value)}
                    >
                      {JURISDICTION_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                    <Icon name="chevron-down" size={14} />
                  </div>
                  <p className="field__hint">Overlay applied on top of the core rule pack.</p>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="upload-language">
                    Language
                  </label>
                  <div className="select-wrap">
                    <select
                      id="upload-language"
                      className="select"
                      value={language}
                      disabled={busy}
                      onChange={(event) => setLanguage(event.target.value)}
                    >
                      {LANGUAGE_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                    <Icon name="chevron-down" size={14} />
                  </div>
                  <p className="field__hint">Language used for findings and the narrative.</p>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="upload-model">
                    Model override
                  </label>
                  <input
                    id="upload-model"
                    className="input"
                    type="text"
                    placeholder="Use the configured default"
                    value={model}
                    disabled={busy}
                    onChange={(event) => setModel(event.target.value)}
                  />
                  <p className="field__hint">Leave blank to use the configured model.</p>
                </div>
              </div>
            </CardBody>
          </Card>

          {busy && stage ? (
            <Card aria-live="polite" className="upload-progress-card">
              <CardBody>
                <div className="upload-progress">
                  <span className="upload-progress__pulse" aria-hidden="true" />
                  <div className="upload-progress__copy">
                    <p className="field__label">{STAGE_LABEL[stage]}</p>
                    <p className="field__hint">Preparing the document for the local engine.</p>
                  </div>
                </div>
                <ProgressBar value={stage === 'uploading' ? 45 : 80} label="Upload progress" />
              </CardBody>
            </Card>
          ) : null}

          <div className="upload-actions">
            <Button
              type="submit"
              variant="primary"
              size="lg"
              loading={busy}
              leading={!busy ? <Icon name="spark" size={16} /> : undefined}
              disabled={!file}
            >
              {busy ? 'Analyzing…' : 'Start analysis'}
            </Button>
            <p className="upload-actions__note">
              You can leave this page; the analysis continues in the background.
            </p>
          </div>
        </div>

        <aside className="upload-grid__aside" aria-labelledby="recent-heading">
          <Card>
            <CardHeader
              title={<span id="recent-heading">Recent documents</span>}
              subtitle="Already on this machine"
            />
            <CardBody>
              {recent.isPending ? (
                <p className="field__hint">Loading…</p>
              ) : recent.isError ? (
                <EmptyState tone="error" title="Could not load documents" />
              ) : (recent.data?.items.length ?? 0) === 0 ? (
                <p className="field__hint">Nothing uploaded yet.</p>
              ) : (
                <ul className="recent-list">
                  {recent.data?.items.map((document) => (
                    <li key={document.id} className="recent-list__item">
                      <span className="recent-list__icon" aria-hidden="true">
                        <Icon name="file" size={15} />
                      </span>
                      <span className="recent-list__copy">
                        <span className="recent-list__name">
                          {document.filename ?? document.id}
                        </span>
                        <span className="recent-list__meta mono">
                          {typeof document.size_bytes === 'number'
                            ? formatBytes(document.size_bytes)
                            : ''}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>

          <div className="privacy-note">
            <span className="privacy-note__icon" aria-hidden="true">
              <Icon name="shield" size={17} />
            </span>
            <div>
              <strong>Local by design.</strong>
              <p>
                Files are stored on this machine and sent only to the local engine. No
                cloud model, no telemetry.
              </p>
            </div>
          </div>

          <div className="upload-aside-facts">
            <div>
              <span className="mono">Rule engine</span>
              <strong>Deterministic findings</strong>
            </div>
            <div>
              <span className="mono">Narrative</span>
              <strong>Local Ollama model</strong>
            </div>
            <div>
              <span className="mono">Exports</span>
              <strong>JSON · MD · PDF · DOCX</strong>
            </div>
          </div>
        </aside>
      </form>
    </section>
  );
}
