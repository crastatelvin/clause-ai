import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Button,
  Card,
  CardBody,
  Dialog,
  EmptyState,
  Skeleton,
} from '../components/ui';
import { useDocumentIndex, useAnalysesPage, useDeleteDocument, filterByFilename, sortAnalyses, LIBRARY_PAGE_SIZE } from '../features/library/hooks';
import type { SortKey } from '../features/library/hooks';
import { AnalysisTable } from '../features/library/AnalysisTable';
import { useToast } from '../app/ToastProvider';
import type { AnalysisSummary } from '../lib/types';

const STATUS_OPTIONS = [
  { value: '', label: 'All statuses' },
  { value: 'queued', label: 'Queued' },
  { value: 'running', label: 'Running' },
  { value: 'succeeded', label: 'Complete' },
  { value: 'failed', label: 'Failed' },
  { value: 'cancelled', label: 'Cancelled' },
];

const SORT_OPTIONS: Array<{ value: SortKey; label: string }> = [
  { value: 'newest', label: 'Newest first' },
  { value: 'oldest', label: 'Oldest first' },
  { value: 'risk_desc', label: 'Highest risk' },
  { value: 'risk_asc', label: 'Lowest risk' },
];

export default function LibraryPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [status, setStatus] = useState('');
  const [sort, setSort] = useState<SortKey>('newest');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const [pendingDelete, setPendingDelete] = useState<AnalysisSummary | null>(null);

  const analyses = useAnalysesPage({
    status: status || null,
    limit: LIBRARY_PAGE_SIZE,
    offset: page * LIBRARY_PAGE_SIZE,
  });
  const documents = useDocumentIndex(analyses.isSuccess);
  const deleteDocument = useDeleteDocument();

  const documentNames = useMemo(() => {
    const names = new Map<string, string>();
    documents.data?.forEach((document, id) => {
      names.set(id, document.filename ?? id);
    });
    return names;
  }, [documents.data]);

  const rows = useMemo(() => {
    const items = analyses.data?.items ?? [];
    return sortAnalyses(filterByFilename(items, documents.data, search), sort);
  }, [analyses.data, documents.data, search, sort]);

  const total = analyses.data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / LIBRARY_PAGE_SIZE));
  const hasFilters = Boolean(search.trim() || status);

  const confirmDelete = (): void => {
    if (!pendingDelete) return;
    deleteDocument.mutate(pendingDelete.document_id, {
      onSuccess: () => {
        toast.push('Analysis deleted.', { tone: 'success' });
        setPendingDelete(null);
      },
      onError: () => {
        toast.push('Could not delete the analysis.', { tone: 'error' });
      },
    });
  };

  return (
    <section aria-labelledby="library-heading">
      <header className="page-header">
        <div>
          <p className="mono eyebrow">Library</p>
          <h1 id="library-heading" className="serif page-header__title">
            Analyses
          </h1>
          <p className="page-header__subtitle">
            Every contract you have analyzed on this machine.
          </p>
        </div>
        <Button variant="primary" onClick={() => navigate('/upload')}>
          New analysis
        </Button>
      </header>

      <Card className="library-controls">
        <CardBody>
          <div className="library-controls__row">
            <div className="library-controls__search">
              <label className="ui-visually-hidden" htmlFor="library-search">
                Search by document name
              </label>
              <input
                id="library-search"
                className="input"
                type="search"
                placeholder="Search documents…"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setPage(0);
                }}
              />
            </div>
            <div>
              <label className="ui-visually-hidden" htmlFor="library-status">
                Filter by status
              </label>
              <select
                id="library-status"
                className="select"
                value={status}
                onChange={(event) => {
                  setStatus(event.target.value);
                  setPage(0);
                }}
              >
                {STATUS_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="ui-visually-hidden" htmlFor="library-sort">
                Sort analyses
              </label>
              <select
                id="library-sort"
                className="select"
                value={sort}
                onChange={(event) => setSort(event.target.value as SortKey)}
              >
                {SORT_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </CardBody>
      </Card>

      {analyses.isPending ? (
        <div className="library-loading" aria-busy="true">
          <Skeleton height="2.5rem" />
          <Skeleton height="2.5rem" />
          <Skeleton height="2.5rem" />
        </div>
      ) : analyses.isError ? (
        <EmptyState
          tone="error"
          title="Could not load analyses"
          body="The local engine did not respond. Check that it is running, then retry."
          action={
            <Button variant="primary" onClick={() => void analyses.refetch()}>
              Retry
            </Button>
          }
        />
      ) : total === 0 && !hasFilters ? (
        <EmptyState
          title="No analyses yet"
          body="Upload a contract and ClauseAI will produce a risk report on this machine."
          action={
            <Button variant="primary" onClick={() => navigate('/upload')}>
              Upload a contract
            </Button>
          }
        />
      ) : rows.length === 0 ? (
        <EmptyState
          title="No matching analyses"
          body="No analysis matches the current search and filters."
          action={
            <Button
              onClick={() => {
                setSearch('');
                setStatus('');
                setPage(0);
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <>
          <Card>
            <AnalysisTable
              items={rows}
              documentNames={documentNames}
              onOpen={(analysis) => navigate(`/analysis/${analysis.id}`)}
              onDelete={setPendingDelete}
            />
          </Card>

          <nav className="library-pager" aria-label="Pagination">
            <Button
              size="sm"
              onClick={() => setPage((current) => Math.max(0, current - 1))}
              disabled={page === 0}
            >
              Previous
            </Button>
            <span className="library-pager__status mono">
              Page {page + 1} of {pageCount}
            </span>
            <Button
              size="sm"
              onClick={() => setPage((current) => Math.min(pageCount - 1, current + 1))}
              disabled={page + 1 >= pageCount}
            >
              Next
            </Button>
          </nav>
        </>
      )}

      <Dialog
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete analysis?"
        footer={
          <>
            <Button onClick={() => setPendingDelete(null)}>Cancel</Button>
            <Button
              variant="danger"
              loading={deleteDocument.isPending}
              onClick={confirmDelete}
            >
              Delete
            </Button>
          </>
        }
      >
        This removes the document and all of its analyses from this machine. The
        source file is deleted too.
      </Dialog>
    </section>
  );
}
