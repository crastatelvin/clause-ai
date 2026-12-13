import { useQuery } from '@tanstack/react-query';
import { authApi } from '../../lib/api';

/** Shared account queries; mutations invalidate these keys. */
export const accountKeys = {
  sessions: ['account', 'sessions'] as const,
  tokens: ['account', 'tokens'] as const,
  recovery: ['account', 'recovery'] as const,
};

export function useSessions() {
  return useQuery({ queryKey: accountKeys.sessions, queryFn: authApi.sessions });
}

export function useTokens() {
  return useQuery({ queryKey: accountKeys.tokens, queryFn: authApi.tokens });
}

export function useRecoveryStatus() {
  return useQuery({ queryKey: accountKeys.recovery, queryFn: authApi.recoveryStatus });
}
