import { QueryClient } from '@tanstack/react-query';
import { ApiError } from '../lib/api';

/**
 * Create the application query client.
 *
 * The defaults are tuned for a local, single-user install: data is refetched on
 * focus because the only writer is this browser, and retries are skipped for
 * client errors (4xx) that a retry cannot fix. A 401 is never retried.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 5 * 60_000,
        refetchOnWindowFocus: true,
        refetchOnReconnect: false,
        retry: (failureCount, error) => {
          if (error instanceof ApiError) {
            if (error.status === 401 || error.status === 403) return false;
            if (error.status >= 400 && error.status < 500) return false;
          }
          return failureCount < 2;
        },
      },
      mutations: {
        retry: false,
      },
    },
  });
}

/** Query keys shared by hooks so cache invalidations stay consistent. */
export const queryKeys = {
  me: ['me'] as const,
  documents: (params: Record<string, unknown> = {}) => ['documents', params] as const,
  analyses: (params: Record<string, unknown> = {}) => ['analyses', params] as const,
  analysis: (id: string) => ['analysis', id] as const,
  analysisEvents: (id: string) => ['analysis-events', id] as const,
  threads: (analysisId: string) => ['threads', analysisId] as const,
  thread: (analysisId: string, threadId: string) =>
    ['thread', analysisId, threadId] as const,
  jobs: (params: Record<string, unknown> = {}) => ['jobs', params] as const,
  job: (id: string) => ['job', id] as const,
  settings: ['settings'] as const,
  providers: ['providers'] as const,
  rules: ['rules'] as const,
  audit: (params: Record<string, unknown> = {}) => ['audit', params] as const,
  users: ['users'] as const,
  onboarding: ['onboarding'] as const,
  sessions: ['sessions'] as const,
  tokens: ['tokens'] as const,
  invites: ['invites'] as const,
  backups: ['backups'] as const,
  readiness: ['readiness'] as const,
} as const;
