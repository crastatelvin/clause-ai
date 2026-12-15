import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { onboardingApi } from '../../lib/api';
import { queryKeys } from '../../app/queryClient';
import type { OnboardingState, SmokeResult } from '../../lib/types';

export function useOnboarding() {
  return useQuery({
    queryKey: queryKeys.onboarding,
    queryFn: onboardingApi.status,
    retry: false,
  });
}

function useOnboardingMutation<TArgs>(
  mutationFn: (args: TArgs) => Promise<OnboardingState>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (state) => {
      queryClient.setQueryData(queryKeys.onboarding, state);
    },
  });
}

export function useDetect() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => onboardingApi.detect(),
    onSuccess: (state) => {
      queryClient.setQueryData(queryKeys.onboarding, state);
    },
  });
}

export function useContainerDetection() {
  return useMutation({
    mutationFn: (runtime?: string) => onboardingApi.containers(runtime),
  });
}

export function useSaveStep() {
  return useOnboardingMutation(
    (args: { step: string; values?: Record<string, unknown> }) =>
      onboardingApi.step(args.step, args.values ?? {}),
  );
}

export function useCompleteOnboarding() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => onboardingApi.complete(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.onboarding });
    },
  });
}

export function useResetOnboarding() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => onboardingApi.reset(),
    onSuccess: (state) => {
      queryClient.setQueryData(queryKeys.onboarding, state);
    },
  });
}

export function useSmokeTest() {
  return useMutation<SmokeResult, unknown, boolean>({
    mutationFn: (useLlm: boolean) => onboardingApi.smokeTest(useLlm),
  });
}

interface StepValues {
  step: string;
  values?: Record<string, unknown>;
}

/**
 * Skip the wizard and land on a rules-only configuration.
 *
 * "Rules only" is depth `fast` with the model pass disabled. Detection still
 * runs first because completion requires the environment steps.
 */
export function useSkipOnboarding() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await onboardingApi.detect();
      const steps: StepValues[] = [
        { step: 'runtime' },
        { step: 'models', values: { skipped: true } },
        { step: 'defaults', values: { depth: 'fast' } },
        { step: 'access' },
      ];
      for (const item of steps) {
        await onboardingApi.step(item.step, item.values ?? {});
      }
      return onboardingApi.complete();
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.onboarding });
    },
  });
}

/** Read one section of the untyped onboarding state. */
export function section<K extends string>(
  state: Record<string, unknown> | undefined,
  key: K,
): Record<string, unknown> {
  const value = state?.[key];
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

export function firstIncomplete(state: OnboardingState | undefined): string | null {
  if (!state) return null;
  const next = state.steps.find((step) => !step.complete);
  return next?.id ?? null;
}
