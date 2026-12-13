import { useMutation, useQueryClient } from '@tanstack/react-query';
import { analysesApi, documentsApi } from '../../lib/api';
import type { AnalysisAccepted, AnalysisOptions, Depth } from '../../lib/types';

export interface AnalyzeInput {
  file: File;
  depth: Depth;
  jurisdiction: string;
  language: string;
  useLlm: boolean;
  model: string | null;
}

export type AnalyzeStage = 'uploading' | 'queuing';

export interface AnalyzeProgressEvent {
  stage: AnalyzeStage;
}

/**
 * Upload a document and enqueue its analysis.
 *
 * The two calls are sequential and both local: the document is stored, then a
 * job is queued. Any failure surfaces as `ApiError` so the page can map it to a
 * readable message.
 */
export function useAnalyzeDocument(onStage?: (event: AnalyzeProgressEvent) => void) {
  const queryClient = useQueryClient();

  return useMutation<AnalysisAccepted, unknown, AnalyzeInput>({
    mutationFn: async (input) => {
      onStage?.({ stage: 'uploading' });
      const document = await documentsApi.upload(input.file);

      onStage?.({ stage: 'queuing' });
      const options: Partial<AnalysisOptions> = {
        depth: input.depth,
        jurisdiction: input.jurisdiction,
        language: input.language,
        use_llm: input.useLlm,
        model: input.model,
        include_clauses: true,
      };
      return analysesApi.create({ document_id: document.id, options });
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['analyses'] });
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}
