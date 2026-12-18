import { useEffect } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  Card,
  CardBody,
  EmptyState,
  ErrorState,
  ProgressBar,
  Skeleton,
  Tabs,
} from '../components/ui';
import { AnalysisHeader, FindingCounts } from '../features/analysis/AnalysisHeader';
import { Icon } from '../components/ui/Icon';
import { isReport, useAnalysis, useRerunAnalysis } from '../features/analysis/hooks';
import { OverviewTab } from '../features/analysis/OverviewTab';
import { FindingsTab } from '../features/findings/FindingsTab';
import { DocumentViewer } from '../features/document/DocumentViewer';
import { ChatTab } from '../features/chat/ChatTab';
import type { LocateDetail } from '../features/findings/locate';
import { useToast } from '../app/ToastProvider';
import { ApiError } from '../lib/api';
import type { AnalysisOptions, Report } from '../lib/types';

const TABS = ['overview', 'findings', 'document', 'chat', 'compare', 'export'] as const;
type TabId = (typeof TABS)[number];

function isTab(value: string | undefined): value is TabId {
  return Boolean(value && (TABS as readonly string[]).includes(value));
}

const TAB_LABEL: Record<TabId, string> = {
  overview: 'Overview',
  findings: 'Findings',
  document: 'Document',
  chat: 'Chat',
  compare: 'Compare',
  export: 'Export',
};

function tabItems(report: Report) {
  return TABS.map((id) => ({
    id,
    label: TAB_LABEL[id],
    badge: id === 'findings' ? report.risks.length : undefined,
  }));
}

function TabPlaceholder({ tab }: { tab: TabId }) {
  return (
    <EmptyState
      title={`${TAB_LABEL[tab]} arrives in the next milestone`}
      body="The report data is loaded; this panel is wired up in a following item."
    />
  );
}

export default function AnalysisPage() {
  const params = useParams<{ analysisId: string; tab?: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const toast = useToast();
  const analysisId = params.analysisId;
  const tab: TabId = isTab(params.tab) ? params.tab : 'overview';

  const pendingLocate = (location.state as { locate?: LocateDetail } | null)?.locate;
  const query = useAnalysis(analysisId);
  const rerun = useRerunAnalysis();

  // Keep the URL canonical: /analysis/:id means the overview tab.
  useEffect(() => {
    if (!params.tab && analysisId) {
      navigate(`/analysis/${analysisId}/overview`, { replace: true });
    }
  }, [analysisId, navigate, params.tab]);

  const goToTab = (id: string): void => {
    if (!analysisId || !isTab(id)) return;
    navigate(`/analysis/${analysisId}/${id}`);
  };

  if (query.isPending) {
    return (
      <section aria-busy="true" className="analysis-loading">
        <Skeleton height="5rem" />
        <Skeleton height="2rem" width="40%" />
        <Skeleton height="12rem" />
      </section>
    );
  }

  if (query.isError) {
    const error = query.error;
    const message =
      error instanceof ApiError ? error.message : 'The analysis could not be loaded.';
    return (
      <ErrorState
        title="Could not load the analysis"
        body={message}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;
  if (!isReport(data)) {
    // Queued or running: show a determinate-ish progress panel and keep polling.
    const status = data?.status ?? 'queued';
    return (
      <section className="analysis-progress" aria-live="polite">
        <Card>
          <CardBody>
            <p className="mono eyebrow">Analysis {status}</p>
            <h1 className="serif analysis-header__title">Analyzing locally…</h1>
            <p className="field__hint">
              This can take a minute on CPU. You can leave and come back.
            </p>
            <ProgressBar value={data?.progress ?? 0} label="Analysis progress" />
          </CardBody>
        </Card>
      </section>
    );
  }

  const report = data;

  const onRerun = (): void => {
    rerun.mutate(report, {
      onSuccess: (accepted) => {
        toast.push('Re-running the analysis.', { tone: 'success' });
        navigate(`/analysis/${accepted.analysis_id}`);
      },
      onError: () => toast.push('Could not start a new run.', { tone: 'error' }),
    });
  };

  const options = report.options as AnalysisOptions;

  return (
    <section aria-labelledby="analysis-title" className={`analysis-page analysis-page--${tab}`}>
      <nav className="analysis-breadcrumb" aria-label="Breadcrumb">
        <Link to="/library" className="analysis-breadcrumb__back">
          <Icon name="arrow-right" size={14} className="analysis-breadcrumb__back-icon" />
          Library
        </Link>
        <span className="analysis-breadcrumb__sep" aria-hidden="true">/</span>
        <span className="mono">{report.analysis_id.slice(0, 8)}</span>
      </nav>

      <div className="analysis-page__sticky">
        <AnalysisHeader report={report} onRerun={onRerun} rerunning={rerun.isPending} />
      </div>

      <div className="analysis-page__body">
        <div className="analysis-page__tally">
          <FindingCounts report={report} />
        </div>

        <Tabs
          label="Report sections"
          value={tab}
          onChange={goToTab}
          items={tabItems(report)}
        >
          {tab === 'overview' ? (
            <OverviewTab report={report} />
          ) : tab === 'findings' ? (
            <FindingsTab analysisId={report.analysis_id} findings={report.risks} />
          ) : tab === 'document' ? (
            <DocumentViewer
              analysisId={report.analysis_id}
              clauses={report.clauses}
              sections={report.sections}
              findings={report.risks}
              initialLocate={pendingLocate}
            />
          ) : tab === 'chat' ? (
            <ChatTab
              analysisId={report.analysis_id}
              clauses={report.clauses}
              onCitation={(detail) =>
                navigate(`/analysis/${report.analysis_id}/document`, {
                  state: { locate: detail },
                })
              }
            />
          ) : (
            <TabPlaceholder tab={tab} />
          )}
        </Tabs>

        <p className="analysis-page__provenance mono">
          Depth {options.depth} · {report.coverage.sections_analyzed}/
          {report.coverage.sections_total} sections · schema {report.provenance.report_schema}
        </p>
      </div>

      <h2 id="analysis-title" className="ui-visually-hidden">
        Analysis of {report.document.filename}
      </h2>
    </section>
  );
}
