import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { analysesApi, documentsApi } from '../../lib/api';
import type { AnalysisSummary, DocumentSummary } from '../../lib/types';
import { queryKeys } from '../../app/queryClient';

export const LIBRARY_PAGE_SIZE = 10;

export interface AnalysisFilters {
  status: string | null;
  limit: number;
  offset: number;
}

/** The server pages analyses; filters map onto real query parameters. */
export function useAnalysesPage(filters: AnalysisFilters) {
  return useQuery({
    queryKey: queryKeys.analyses({
      status: filters.status,
      limit: filters.limit,
      offset: filters.offset,
    }),
    queryFn: () =>
      analysesApi.list({
        ...(filters.status ? { status: filters.status } : {}),
        limit: filters.limit,
        offset: filters.offset,
      }),
  });
}

/**
 * A filename lookup for the analyses on screen.
 *
 * The analyses payload carries a document id, not a name. A single local
 * install has a modest number of documents, so one page of them is fetched and
 * indexed rather than issuing a request per row.
 */
export function useDocumentIndex(enabled = true) {
  return useQuery({
    queryKey: queryKeys.documents({ limit: 100 }),
    queryFn: () => documentsApi.list({ limit: 100 }),
    enabled,
    select: (page: { items: DocumentSummary[] }) => {
      const index = new Map<string, DocumentSummary>();
      for (const document of page.items) index.set(document.id, document);
      return index;
    },
  });
}

export function useDeleteDocument() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => documentsApi.remove(documentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['analyses'] });
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}

export type SortKey = 'newest' | 'oldest' | 'risk_desc' | 'risk_asc';

/** Sort the current page; pagination stays server-side. */
export function sortAnalyses(items: AnalysisSummary[], key: SortKey): AnalysisSummary[] {
  const sorted = [...items];
  const timestamp = (item: AnalysisSummary): number => {
    const value = item.created_at ? Date.parse(item.created_at) : 0;
    return Number.isNaN(value) ? 0 : value;
  };
  const score = (item: AnalysisSummary): number => item.risk_score ?? -1;

  switch (key) {
    case 'oldest':
      return sorted.sort((a, b) => timestamp(a) - timestamp(b));
    case 'risk_desc':
      return sorted.sort((a, b) => score(b) - score(a));
    case 'risk_asc':
      return sorted.sort((a, b) => score(a) - score(b));
    case 'newest':
    default:
      return sorted.sort((a, b) => timestamp(b) - timestamp(a));
  }
}

export function filterByFilename(
  items: AnalysisSummary[],
  index: Map<string, DocumentSummary> | undefined,
  query: string,
): AnalysisSummary[] {
  const needle = query.trim().toLowerCase();
  if (!needle || !index) return items;
  return items.filter((item) => {
    const name = index.get(item.document_id)?.filename ?? '';
    return name.toLowerCase().includes(needle);
  });
}
