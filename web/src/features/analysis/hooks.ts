import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { analysesApi } from '../../lib/api';
import type { AnalysisDetail, AnalysisOptions, Report } from '../../lib/types';
import { queryKeys } from '../../app/queryClient';

/** True once the analysis has produced a report rather than a progress frame. */
export function isReport(value: AnalysisDetail | undefined): value is Report {
  return Boolean(value && typeof value === 'object' && 'risk_score' in value);
}

export function isProgress(
  value: AnalysisDetail | undefined,
): value is Extract<AnalysisDetail, { status: string }> {
  return Boolean(value && typeof value === 'object' && 'status' in value && !('risk_score' in value));
}

/**
 * Fetch an analysis. While the job is queued or running the response is a
 * progress frame (HTTP 202), so the query polls until a report or a failure
 * arrives. Polling stops automatically once it is terminal.
 */
export function useAnalysis(analysisId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.analysis(analysisId ?? ''),
    queryFn: () => analysesApi.get(analysisId as string),
    enabled: Boolean(analysisId),
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data && !isReport(data) && 'status' in data) {
        if (data.status === 'queued' || data.status === 'running') return 2000;
      }
      return false;
    },
  });
}

/** Re-run an analysis with the same document and options. */
export function useRerunAnalysis() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (report: Report) => {
      const options: Partial<AnalysisOptions> = { ...report.options };
      return analysesApi.create({ document_id: report.document.id, options });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['analyses'] });
    },
  });
}
