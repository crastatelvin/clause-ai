import { useQuery } from '@tanstack/react-query';
import { analysesApi } from '../../lib/api';
import { queryKeys } from '../../app/queryClient';
import type { Report } from '../../lib/types';
import { isReport } from '../analysis/hooks';

/** Completed analyses that can be compared. */
export function useCompletedAnalyses() {
  return useQuery({
    queryKey: queryKeys.analyses({ status: 'succeeded', limit: 100 }),
    queryFn: () => analysesApi.list({ status: 'succeeded', limit: 100 }),
  });
}

/** Fetch one report only when it is finished; progress frames are ignored. */
export function useReport(analysisId: string | null) {
  return useQuery({
    queryKey: [...queryKeys.analysis(analysisId ?? ''), 'report-only'],
    queryFn: () => analysesApi.get(analysisId as string),
    enabled: Boolean(analysisId),
    select: (value) => (isReport(value) ? (value as Report) : null),
  });
}
