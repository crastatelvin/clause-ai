/**
 * Typed client for the ClauseAI API.
 *
 * Every call goes through `request()`, so the error envelope, CSRF header, and
 * credential handling live in one place. The API is same-origin in production
 * and proxied by Vite in development, so paths stay relative and there is no
 * CORS surface.
 *
 * Error envelope (from `engine/clauseai/api/errors.py`)::
 *
 *     {"error": {"code": ..., "message": ..., "details": ..., "request_id": ...}}
 *
 * `ApiError` preserves all four so a page can decide whether to retry, redirect
 * to login (401), or show a field-specific message.
 */

import type {
  ContainerInfo,
  AnalysisAccepted,
  AnalysisCreate,
  AnalysisDetail,
  AnalysisOptions,
  AnalysisPage,
  ApiToken,
  ApiTokenCreate,
  ApiTokenCreated,
  ApiTokenPage,
  AuditPage,
  BackupInfo,
  BackupPage,
  BootstrapStatus,
  CancelResult,
  ChatRequest,
  ChatThreadDetail,
  ChatThreadPage,
  CsrfResponse,
  DeleteResult,
  DocumentPage,
  DocumentSummary,
  Invite,
  InviteCreated,
  InvitePage,
  JobRecord,
  LoginInput,
  LoginResult,
  Me,
  OnboardingComplete,
  OnboardingState,
  ProviderCreateInput,
  ProviderPage,
  ProviderRoutingInput,
  ProviderTestResult,
  ProviderUpdateInput,
  RecoveryCodes,
  RecoveryStatus,
  RegisterInput,
  RegisterResult,
  Report,
  RestoreResult,
  RulePackImported,
  RulePackPage,
  SessionPage,
  SettingsPayload,
  SmokeResult,
  User,
  UserCreate,
  UserPage,
  UserPasswordReset,
  UserPatch,
} from './types';

export const API_PREFIX = '/api/v1';
export const CSRF_COOKIE = 'clause_csrf';
export const CSRF_HEADER = 'X-CSRF-Token';

type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: string;
  /** JSON-serialisable body, or a FormData instance for uploads. */
  body?: unknown;
  query?: Record<string, QueryValue>;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Do not raise the global expired-session handler (used by the auth probe). */
  silent401?: boolean;
}

interface ErrorEnvelope {
  error?: {
    code?: unknown;
    message?: unknown;
    details?: unknown;
    request_id?: unknown;
  };
}

/** A non-2xx API response, decoded from the standard envelope. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown> | undefined;
  readonly requestId: string | undefined;

  constructor(
    status: number,
    code: string,
    message: string,
    details?: Record<string, unknown>,
    requestId?: string,
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }

  /** True when the session expired or the caller is anonymous. */
  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  /** The password-change gate returned by the API. */
  get requiresPasswordChange(): boolean {
    return this.code === 'PASSWORD_CHANGE_REQUIRED';
  }
}

type UnauthorizedHandler = () => void;

let unauthorizedHandler: UnauthorizedHandler | null = null;
let lastUnauthorizedAt = 0;

/**
 * Register the single handler for an expired session.
 *
 * The provider uses it to clear cached data and redirect to login exactly once,
 * even when several parallel requests fail together.
 */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

function notifyUnauthorized(): void {
  if (!unauthorizedHandler) return;
  const now = Date.now();
  if (now - lastUnauthorizedAt < 1000) return;
  lastUnauthorizedAt = now;
  unauthorizedHandler();
}

function isCredentialPath(path: string): boolean {
  return path.startsWith('/auth/login') || path.startsWith('/auth/register');
}

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const normalized = path.startsWith('/') ? path : `/${path}`;
  const base = `${API_PREFIX}${normalized}`;
  if (!query) return base;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null) continue;
    params.set(key, String(value));
  }
  const suffix = params.toString();
  return suffix ? `${base}?${suffix}` : base;
}

function readCookie(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) return null;
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const entry = part.trim();
    if (entry.startsWith(prefix)) {
      return decodeURIComponent(entry.slice(prefix.length));
    }
  }
  return null;
}

function isUnsafe(method: string): boolean {
  return ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method.toUpperCase());
}

async function decodeError(response: Response): Promise<ApiError> {
  let payload: ErrorEnvelope | null = null;
  try {
    payload = (await response.json()) as ErrorEnvelope;
  } catch {
    payload = null;
  }
  const envelope = payload?.error;
  const code = typeof envelope?.code === 'string' ? envelope.code : 'HTTP_ERROR';
  const message =
    typeof envelope?.message === 'string' && envelope.message
      ? envelope.message
      : `Request failed with status ${response.status}.`;
  const details =
    envelope?.details && typeof envelope.details === 'object'
      ? (envelope.details as Record<string, unknown>)
      : undefined;
  const requestId =
    typeof envelope?.request_id === 'string' ? envelope.request_id : undefined;
  return new ApiError(response.status, code, message, details, requestId);
}

/**
 * Perform one API request and decode the JSON response.
 *
 * `204 No Content` resolves to `undefined`. A non-2xx response always throws
 * `ApiError`, so callers never need to check `response.ok` themselves.
 */
/**
 * Make sure a CSRF cookie exists before a login or registration POST.
 *
 * The double-submit check needs the readable cookie, and the login page is the
 * first request of a fresh browser session.
 */
export async function ensureCsrf(): Promise<void> {
  if (typeof document === 'undefined') return;
  if (readCookie(CSRF_COOKIE)) return;
  await authApi.csrf();
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers };

  let body: BodyInit | undefined;
  if (options.body instanceof FormData) {
    body = options.body;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = headers['Content-Type'] ?? 'application/json';
    body = JSON.stringify(options.body);
  }

  // Double-submit CSRF: echo the readable cookie on every mutating request.
  if (isUnsafe(method)) {
    const token = readCookie(CSRF_COOKIE);
    if (token) headers[CSRF_HEADER] = token;
  }

  const response = await fetch(buildUrl(path, options.query), {
    method,
    headers,
    body,
    credentials: 'same-origin',
    signal: options.signal,
  });

  if (!response.ok) {
    // A rejected login is not an expired session; every other 401 is.
    if (response.status === 401 && !isCredentialPath(path) && !options.silent401) {
      notifyUnauthorized();
    }
    throw await decodeError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  const text = await response.text();
  if (!text) {
    return undefined as T;
  }
  return JSON.parse(text) as T;
}

// ---------------------------------------------------------------------------
// Server-sent events
// ---------------------------------------------------------------------------

export interface SseEvent<T = unknown> {
  /** The `event:` name; defaults to `message` per the SSE spec. */
  event: string;
  /** The parsed JSON `data:` payload. */
  data: T;
  /** The `id:` field when present (used for replay). */
  id?: string;
}

/**
 * Parse an SSE byte stream into events.
 *
 * Frames are separated by a blank line and may carry `id:`, `event:`, and one
 * or more `data:` lines. The API always sends single-line JSON data, but
 * multiple data lines are joined with newlines per the spec.
 */
export async function* parseSseStream<T = unknown>(
  stream: ReadableStream<Uint8Array>,
): AsyncGenerator<SseEvent<T>, void, void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const raw = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = parseFrame<T>(raw);
        if (event) yield event;
        boundary = buffer.indexOf('\n\n');
      }
    }
    // A well-formed stream ends on a blank line, but do not drop a trailing
    // complete frame if the server closed without one.
    buffer += decoder.decode();
    const tail = parseFrame<T>(buffer.trim());
    if (tail) yield tail;
  } finally {
    reader.releaseLock();
  }
}

function parseFrame<T>(raw: string): SseEvent<T> | null {
  const frame = raw.replace(/\r\n/g, '\n');
  if (!frame.trim()) return null;
  let event = 'message';
  let id: string | undefined;
  const data: string[] = [];

  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue;
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '');
    if (field === 'event') event = value;
    else if (field === 'id') id = value;
    else if (field === 'data') data.push(value);
  }

  if (data.length === 0) return null;
  const payload = data.join('\n');
  let parsed: T;
  try {
    parsed = JSON.parse(payload) as T;
  } catch {
    parsed = payload as unknown as T;
  }
  return id === undefined ? { event, data: parsed } : { event, data: parsed, id };
}

/**
 * Open an SSE endpoint with a POST body (chat) or a plain GET (job progress).
 *
 * `EventSource` cannot send a POST body or a CSRF header, so the client uses
 * `fetch` and parses the stream itself. `signal` aborts the request and closes
 * the connection.
 */
export async function openSse<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<AsyncGenerator<SseEvent<T>, void, void>> {
  const method = (options.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = { Accept: 'text/event-stream', ...options.headers };

  let body: BodyInit | undefined;
  if (options.body !== undefined) {
    headers['Content-Type'] = headers['Content-Type'] ?? 'application/json';
    body = JSON.stringify(options.body);
  }
  if (isUnsafe(method)) {
    const token = readCookie(CSRF_COOKIE);
    if (token) headers[CSRF_HEADER] = token;
  }

  const response = await fetch(buildUrl(path, options.query), {
    method,
    headers,
    body,
    credentials: 'same-origin',
    signal: options.signal,
  });

  if (!response.ok) {
    throw await decodeError(response);
  }
  if (!response.body) {
    throw new ApiError(response.status, 'INTERNAL', 'The server returned an empty stream.');
  }
  return parseSseStream<T>(response.body);
}

// ---------------------------------------------------------------------------
// Resource groups
// ---------------------------------------------------------------------------

export const authApi = {
  csrf: () => request<CsrfResponse>('/auth/csrf'),
  bootstrapStatus: () => request<BootstrapStatus>('/auth/bootstrap-status'),
  register: (input: RegisterInput) =>
    request<RegisterResult>('/auth/register', { method: 'POST', body: input }),
  login: (input: LoginInput) =>
    request<LoginResult>('/auth/login', { method: 'POST', body: input }),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  me: () => request<Me>('/auth/me'),
  /** Probe the session without triggering the global 401 redirect. */
  session: () => request<Me>('/auth/me', { silent401: true }),
  deleteAccount: (password: string, confirmUsername: string) =>
    request<void>('/auth/me', {
      method: 'DELETE',
      body: { password, confirm_username: confirmUsername },
    }),
  updateProfile: (patch: { display_name?: string | null; email?: string | null }) =>
    request<User>('/auth/me', { method: 'PATCH', body: patch }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('/auth/password', {
      method: 'POST',
      body: { current_password: currentPassword, new_password: newPassword },
    }),
  forgotPassword: (identifier: string) =>
    request<void>('/auth/password/forgot', {
      method: 'POST',
      body: { identifier },
    }),
  resetPassword: (identifier: string, recoveryCode: string, newPassword: string) =>
    request<void>('/auth/password/reset', {
      method: 'POST',
      body: { identifier, recovery_code: recoveryCode, new_password: newPassword },
    }),
  recoveryStatus: () => request<RecoveryStatus>('/auth/recovery-codes'),
  regenerateRecovery: (password: string) =>
    request<RecoveryCodes>('/auth/recovery-codes', {
      method: 'POST',
      body: { password },
    }),
  sessions: () => request<SessionPage>('/auth/sessions'),
  revokeSession: (sessionId: string) =>
    request<void>(`/auth/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' }),
  revokeAllSessions: () => request<void>('/auth/sessions/revoke-all', { method: 'POST' }),
  tokens: () => request<ApiTokenPage>('/auth/tokens'),
  createToken: (input: ApiTokenCreate) =>
    request<ApiTokenCreated>('/auth/tokens', { method: 'POST', body: input }),
  deleteToken: (tokenId: string) =>
    request<void>(`/auth/tokens/${encodeURIComponent(tokenId)}`, { method: 'DELETE' }),
  invites: () => request<InvitePage>('/auth/invites'),
  createInvite: (role: string, expiresHours = 72, maxUses = 1) =>
    request<InviteCreated>('/auth/invites', {
      method: 'POST',
      body: { role, expires_hours: expiresHours, max_uses: maxUses },
    }),
  revokeInvite: (inviteId: string) =>
    request<void>(`/auth/invites/${encodeURIComponent(inviteId)}`, { method: 'DELETE' }),
} as const;

export const documentsApi = {
  list: (params: { q?: string; limit?: number; offset?: number } = {}) =>
    request<DocumentPage>('/documents', { query: params }),
  get: (documentId: string) =>
    request<DocumentSummary>(`/documents/${encodeURIComponent(documentId)}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file, file.name);
    return request<DocumentSummary>('/documents', { method: 'POST', body: form });
  },
  remove: (documentId: string) =>
    request<void>(`/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' }),
} as const;

export const analysesApi = {
  create: (input: AnalysisCreate) =>
    request<AnalysisAccepted>('/analyses', { method: 'POST', body: input }),
  list: (
    params: { document_id?: string; status?: string; limit?: number; offset?: number } = {},
  ) => request<AnalysisPage>('/analyses', { query: params }),
  /** A finished report, or 202 progress while the job runs. */
  get: (analysisId: string) =>
    request<AnalysisDetail>(`/analyses/${encodeURIComponent(analysisId)}`),
  cancel: (analysisId: string) =>
    request<CancelResult>(`/analyses/${encodeURIComponent(analysisId)}/cancel`, {
      method: 'POST',
    }),
  events: (analysisId: string, after = 0) =>
    openSse<Record<string, unknown>>(
      `/analyses/${encodeURIComponent(analysisId)}/events`,
      { query: { after } },
    ),
  exportUrl: (analysisId: string, format: 'json' | 'md' | 'pdf' | 'docx') =>
    buildUrl(`/analyses/${encodeURIComponent(analysisId)}/export`, { format }),
} as const;

export const chatApi = {
  threads: (analysisId: string, limit = 50) =>
    request<ChatThreadPage>(`/analyses/${encodeURIComponent(analysisId)}/threads`, {
      query: { limit },
    }),
  thread: (analysisId: string, threadId: string) =>
    request<ChatThreadDetail>(
      `/analyses/${encodeURIComponent(analysisId)}/threads/${encodeURIComponent(threadId)}`,
    ),
  deleteThread: (analysisId: string, threadId: string) =>
    request<void>(
      `/analyses/${encodeURIComponent(analysisId)}/threads/${encodeURIComponent(threadId)}`,
      { method: 'DELETE' },
    ),
  stream: (analysisId: string, input: ChatRequest, signal?: AbortSignal) =>
    openSse<Record<string, unknown>>(`/analyses/${encodeURIComponent(analysisId)}/chat`, {
      method: 'POST',
      body: input,
      signal,
    }),
} as const;

export const jobsApi = {
  list: (params: { status?: string; type?: string; limit?: number; offset?: number } = {}) =>
    request<JobRecord[]>('/jobs', { query: params }),
  get: (jobId: string) => request<JobRecord>(`/jobs/${encodeURIComponent(jobId)}`),
  events: (jobId: string, after = 0) =>
    openSse<Record<string, unknown>>(`/jobs/${encodeURIComponent(jobId)}/events`, {
      query: { after },
    }),
} as const;

export const settingsApi = {
  get: () => request<SettingsPayload>('/settings'),
  update: (patch: Record<string, unknown>) =>
    request<SettingsPayload>('/settings', { method: 'PUT', body: patch }),
  reset: () => request<SettingsPayload>('/settings', { method: 'DELETE' }),
} as const;

export const providersApi = {
  list: () => request<ProviderPage>('/providers'),
  create: (input: ProviderCreateInput) =>
    request<ProviderPage>('/providers', { method: 'POST', body: input }),
  update: (providerId: string, patch: ProviderUpdateInput) =>
    request<ProviderPage>(`/providers/${encodeURIComponent(providerId)}`, {
      method: 'PUT',
      body: patch,
    }),
  remove: (providerId: string) =>
    request<ProviderPage>(`/providers/${encodeURIComponent(providerId)}`, {
      method: 'DELETE',
    }),
  test: (providerId: string) =>
    request<ProviderTestResult>(`/providers/${encodeURIComponent(providerId)}/test`, {
      method: 'POST',
    }),
  routing: (input: ProviderRoutingInput) =>
    request<ProviderPage>('/providers/routing', { method: 'PUT', body: input }),
  restoreOffline: () =>
    request<ProviderPage>('/providers/offline', { method: 'POST' }),
} as const;

export const rulesApi = {
  list: () => request<RulePackPage>('/rules'),
  get: (packId: string) =>
    request<RulePackImported['pack'] & { yaml: string }>(
      `/rules/${encodeURIComponent(packId)}`,
    ),
  import: (content: string, filename: string) =>
    request<RulePackImported>('/rules/import', {
      method: 'POST',
      body: { content, filename },
    }),
  remove: (packId: string) =>
    request<void>(`/rules/${encodeURIComponent(packId)}`, { method: 'DELETE' }),
} as const;

export const auditApi = {
  list: (
    params: {
      action?: string;
      entity?: string;
      entity_id?: string;
      limit?: number;
      offset?: number;
    } = {},
  ) => request<AuditPage>('/audit', { query: params }),
} as const;

export const usersApi = {
  list: () => request<UserPage>('/users'),
  create: (input: UserCreate) =>
    request<User>('/users', { method: 'POST', body: input }),
  update: (userId: string, patch: UserPatch) =>
    request<User>(`/users/${encodeURIComponent(userId)}`, { method: 'PATCH', body: patch }),
  remove: (userId: string) =>
    request<void>(`/users/${encodeURIComponent(userId)}`, { method: 'DELETE' }),
  resetPassword: (userId: string) =>
    request<UserPasswordReset>(`/users/${encodeURIComponent(userId)}/password`, {
      method: 'POST',
    }),
} as const;

export const onboardingApi = {
  status: () => request<OnboardingState>('/onboarding/status'),
  detect: () => request<OnboardingState>('/onboarding/detect', { method: 'POST' }),
  containers: (runtime?: string) =>
    request<ContainerInfo>(
      `/onboarding/containers${runtime ? `?runtime=${encodeURIComponent(runtime)}` : ''}`,
    ),
  step: (step: string, values: Record<string, unknown> = {}) =>
    request<OnboardingState>('/onboarding/step', { method: 'POST', body: { step, values } }),
  complete: () =>
    request<OnboardingComplete>('/onboarding/complete', { method: 'POST' }),
  reset: () => request<OnboardingState>('/onboarding/reset', { method: 'POST' }),
  smokeTest: (useLlm = false) =>
    request<SmokeResult>('/onboarding/smoke-test', {
      method: 'POST',
      body: { use_llm: useLlm },
    }),
} as const;

export const dataApi = {
  backups: () => request<BackupPage>('/data/backups'),
  createBackup: () => request<BackupInfo>('/data/backups', { method: 'POST' }),
  restore: (name: string, confirm = false) =>
    request<RestoreResult>('/data/restore', { method: 'POST', body: { name, confirm } }),
  deleteAll: (confirmation: string) =>
    request<DeleteResult>('/data/delete-all', {
      method: 'POST',
      body: { confirmation },
    }),
} as const;

export const healthApi = {
  ready: () => request<import('./types').Readiness>('/readyz'),
} as const;

/** Convenience re-export so a page can import the report type from here. */
export type { Report, AnalysisOptions, Invite, ApiToken };
