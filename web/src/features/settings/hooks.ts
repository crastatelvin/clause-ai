import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  dataApi,
  healthApi,
  onboardingApi,
  providersApi,
  rulesApi,
  settingsApi,
} from '../../lib/api';
import { queryKeys } from '../../app/queryClient';

export function useSettings() {
  return useQuery({ queryKey: queryKeys.settings, queryFn: settingsApi.get });
}

export function useReadiness() {
  return useQuery({
    queryKey: queryKeys.readiness,
    queryFn: healthApi.ready,
    retry: false,
    staleTime: 0,
  });
}

export function useOnboardingState() {
  return useQuery({
    queryKey: queryKeys.onboarding,
    queryFn: onboardingApi.status,
    retry: false,
  });
}

export function useUpdateSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (patch: Record<string, unknown>) => settingsApi.update(patch),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.settings, payload);
    },
  });
}

export function useResetSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => settingsApi.reset(),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.settings, payload);
    },
  });
}

export function useRulePacks() {
  return useQuery({ queryKey: queryKeys.rules, queryFn: rulesApi.list });
}

export function useImportRulePack() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { content: string; filename: string }) =>
      rulesApi.import(input.content, input.filename),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.rules });
    },
  });
}

export function useDeleteRulePack() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (packId: string) => rulesApi.remove(packId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.rules });
    },
  });
}

export function useBackups() {
  return useQuery({ queryKey: queryKeys.backups, queryFn: dataApi.backups });
}

export function useCreateBackup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => dataApi.createBackup(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.backups });
    },
  });
}

export function useRestoreBackup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => dataApi.restore(name, true),
    onSuccess: () => {
      void queryClient.invalidateQueries();
    },
  });
}

export function useDeleteAllData() {
  return useMutation({
    mutationFn: (confirmation: string) => dataApi.deleteAll(confirmation),
  });
}


export function useProviders() {
  return useQuery({ queryKey: queryKeys.providers, queryFn: providersApi.list });
}

export function useCreateProvider() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: import('../../lib/types').ProviderCreateInput) =>
      providersApi.create(input),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.providers, payload);
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings });
      void queryClient.invalidateQueries({ queryKey: queryKeys.readiness });
    },
  });
}

export function useUpdateProvider() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      providerId,
      patch,
    }: {
      providerId: string;
      patch: import('../../lib/types').ProviderUpdateInput;
    }) => providersApi.update(providerId, patch),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.providers, payload);
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

export function useDeleteProvider() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (providerId: string) => providersApi.remove(providerId),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.providers, payload);
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

export function useTestProvider() {
  return useMutation({
    mutationFn: (providerId: string) => providersApi.test(providerId),
  });
}

export function useUpdateRouting() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: import('../../lib/types').ProviderRoutingInput) =>
      providersApi.routing(input),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.providers, payload);
    },
  });
}

export function useRestoreOffline() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => providersApi.restoreOffline(),
    onSuccess: (payload) => {
      queryClient.setQueryData(queryKeys.providers, payload);
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings });
    },
  });
}

/** Read a nested value from the untyped settings document. */
export function readSetting<T>(
  settings: Record<string, unknown> | undefined,
  path: readonly string[],
  fallback: T,
): T {
  let cursor: unknown = settings;
  for (const key of path) {
    if (!cursor || typeof cursor !== 'object') return fallback;
    cursor = (cursor as Record<string, unknown>)[key];
  }
  return (cursor as T | undefined) ?? fallback;
}
