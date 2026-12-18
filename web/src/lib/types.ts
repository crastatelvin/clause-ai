/**
 * Wire types for the ClauseAI API.
 *
 * These mirror the pydantic models in `engine/clauseai/api/schemas.py` and
 * `engine/clauseai/models.py`. They are hand-written on purpose: the API is
 * versioned (`/api/v1`) and a generated client would drag a build step into the
 * offline install. When a schema changes, change the model here in the same
 * commit that changes the server, and the compiler finds every call site.
 *
 * JSON carries timestamps as ISO-8601 strings and enums as their string value.
 */

// --- report contract -------------------------------------------------------

export type Severity = 'critical' | 'high' | 'medium' | 'low';
export type RiskLevel = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
export type Dimension =
  | 'liability'
  | 'termination'
  | 'ip'
  | 'non_compete'
  | 'dispute'
  | 'payment'
  | 'confidentiality'
  | 'warranty'
  | 'force_majeure';
export type AnalysisStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type Depth = 'fast' | 'balanced' | 'deep';
export type FindingSource = 'rule' | 'llm' | 'hybrid';

export interface DocumentInfo {
  id: string;
  filename: string;
  mime: string;
  sha256: string;
  size_bytes: number;
  page_count: number | null;
  word_count: number;
  char_count: number;
  created_at: string;
}

export interface Clause {
  id: string;
  index: number;
  type: string;
  text: string;
  char_start: number;
  char_end: number;
  section: string | null;
  page: number | null;
  word_count: number;
}

export interface Section {
  id: string;
  title: string;
  level: number;
  char_start: number;
  char_end: number;
  page: number | null;
}

export interface Evidence {
  char_start: number;
  char_end: number;
  excerpt: string;
  sentence?: string | null;
  section?: string | null;
}

export interface RiskFinding {
  id: string;
  rule_id: string;
  name: string;
  dimension: Dimension;
  severity: Severity;
  confidence: number;
  evidence: Evidence;
  section?: string | null;
  explanation: string;
  recommendation: string;
  legal_basis?: string | null;
  source: FindingSource;
  tags: string[];
}

export interface MissingClause {
  id: string;
  name: string;
  importance: Severity;
  rationale: string;
  suggested_clause?: string | null;
  detected_by: 'rule' | 'llm';
}

export interface RiskScore {
  overall: number;
  level: RiskLevel;
  counts: Record<Severity, number>;
  formula_version: string;
  explanation: string;
}

export interface DimensionScore {
  dimension: Dimension;
  score: number;
  finding_count: number;
}

export interface Concern {
  name: string;
  why: string;
  action: string;
  clause_ids: string[];
}

export interface AIAnalysis {
  status: 'ok' | 'partial' | 'disabled' | 'error';
  document_type: string;
  executive_summary: string;
  top_concerns: Concern[];
  negotiation_leverage: string;
  red_flags: string;
  overall_verdict: string;
  error: string | null;
}

export interface Coverage {
  sections_total: number;
  sections_analyzed: number;
  chars_total: number;
  chars_analyzed: number;
  truncated: boolean;
  strategy: 'single_pass' | 'map_reduce' | 'rules_only';
}

export interface Provenance {
  app_version: string;
  report_schema: number;
  rules_version: string;
  prompt_version: string;
  provider: string;
  model: string;
  model_digest: string | null;
  generated_at: string;
  duration_ms: number;
}

export interface AnalysisOptions {
  depth: Depth;
  jurisdiction: string;
  language: string;
  use_llm: boolean;
  model: string | null;
  include_clauses: boolean;
}

export interface Report {
  analysis_id: string;
  document: DocumentInfo;
  options: AnalysisOptions;
  risk_score: RiskScore;
  dimensions: DimensionScore[];
  risks: RiskFinding[];
  missing_clauses: MissingClause[];
  clauses: Clause[];
  sections: Section[];
  ai_analysis: AIAnalysis;
  coverage: Coverage;
  provenance: Provenance;
  disclaimer: string;
}

// --- documents -------------------------------------------------------------

export interface DocumentSummary {
  id: string;
  filename: string | null;
  mime: string | null;
  sha256: string | null;
  size_bytes: number | null;
  page_count: number | null;
  word_count: number | null;
  created_at: string | null;
}

export interface DocumentPage {
  items: DocumentSummary[];
  total: number;
  limit: number;
  offset: number;
}

// --- analyses --------------------------------------------------------------

export interface AnalysisCreate {
  document_id: string;
  options?: Partial<AnalysisOptions>;
}

export interface AnalysisAccepted {
  analysis_id: string;
  job_id: string;
}

export interface AnalysisSummary {
  id: string;
  document_id: string;
  status: string;
  depth: string | null;
  jurisdiction: string | null;
  risk_score: number | null;
  risk_level: string | null;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface AnalysisPage {
  items: AnalysisSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface AnalysisProgress {
  analysis_id: string;
  status: string;
  progress: number;
  job_id: string | null;
}

export interface CancelResult {
  analysis_id: string;
  job_id: string;
  cancelled: boolean;
}

/** `GET /analyses/{id}` returns a report once done, otherwise progress. */
export type AnalysisDetail = Report | AnalysisProgress;

// --- chat ------------------------------------------------------------------

export interface ChatMessage {
  id: string;
  thread_id: string;
  role: string;
  content: string;
  citations: string[];
  model: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number | null;
  created_at: string;
}

export interface ChatThreadSummary {
  id: string;
  analysis_id: string;
  title: string | null;
  created_at: string;
}

export interface ChatThreadDetail extends ChatThreadSummary {
  messages: ChatMessage[];
}

export interface ChatThreadPage {
  items: ChatThreadSummary[];
  total: number;
}

export interface ChatRequest {
  message: string;
  thread_id?: string | null;
}

export interface ChatSource {
  [key: string]: unknown;
}

// --- jobs ------------------------------------------------------------------

export interface JobRecord {
  id: string;
  type: string;
  payload: Record<string, unknown>;
  status: string;
  progress: number;
  attempts: number;
  max_attempts: number;
  cancel_requested: boolean;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  lease_until: string | null;
}

// --- auth and accounts -----------------------------------------------------

export type Role = 'admin' | 'analyst' | 'viewer';
export type UserStatus = 'active' | 'disabled';

export interface User {
  id: string;
  username: string;
  email: string | null;
  display_name: string;
  role: Role | string;
  status: UserStatus | string;
  must_change_password: boolean;
  created_at: string | null;
}

export interface UserPage {
  items: User[];
  total: number;
}

export interface BootstrapStatus {
  required: boolean;
}

export interface CsrfResponse {
  csrf_token: string;
}

export interface RegisterInput {
  username: string;
  password: string;
  email?: string | null;
  display_name?: string | null;
  bootstrap_token?: string | null;
  invite_code?: string | null;
  accept_disclaimer?: boolean;
}

export interface RegisterResult {
  user: User;
  recovery_codes: string[];
}

export interface LoginInput {
  identifier: string;
  password: string;
  remember?: boolean;
}

export interface LoginResult {
  user: User;
  csrf_token: string;
  session_id: string;
  expires_at: string;
}

export interface Me {
  user: User;
  session_id: string | null;
  token_id: string | null;
  scopes: string[];
  is_admin: boolean;
}

export interface Session {
  id: string;
  ip: string | null;
  user_agent: string | null;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  current: boolean;
}

export interface SessionPage {
  items: Session[];
}

export interface ApiToken {
  id: string;
  name: string;
  scopes: string[];
  last_used_at: string | null;
  expires_at: string | null;
  created_at: string;
}

export interface ApiTokenCreated extends ApiToken {
  token: string;
}

export interface ApiTokenPage {
  items: ApiToken[];
}

export interface ApiTokenCreate {
  name: string;
  scopes: string[];
  expires_days?: number | null;
}

export interface Invite {
  id: string;
  role: string;
  expires_at: string | null;
  max_uses: number;
  uses: number;
  revoked_at?: string | null;
  created_by?: string | null;
  created_at: string;
  usable?: boolean;
}

export interface InviteCreated extends Invite {
  code: string;
}

export interface InvitePage {
  items: Invite[];
  total: number;
}

export interface RecoveryStatus {
  total: number;
  remaining: number;
}

export interface RecoveryCodes {
  recovery_codes: string[];
}

export interface UserPatch {
  display_name?: string | null;
  email?: string | null;
  role?: Role | null;
  status?: UserStatus | null;
}

export interface UserCreate {
  username: string;
  password: string;
  email?: string | null;
  display_name?: string | null;
  role?: Role;
  must_change_password?: boolean;
}

export interface UserPasswordReset {
  user: User;
  temporary_password: string;
}

// --- settings, rules, audit, health ---------------------------------------

export interface SettingsPayload {
  settings: Record<string, unknown>;
  overrides: Record<string, unknown>;
  updated_at: string | null;
}

export interface RulePackInfo {
  id: string;
  name: string;
  version: string;
  jurisdiction: string;
  source: string | null;
  enabled: boolean;
  built_in: boolean;
  rule_count: number;
  protection_count: number;
}

export interface RulePackPage {
  items: RulePackInfo[];
}

export interface RulePackImported {
  pack: RulePackInfo;
}

export interface AuditEvent {
  id: string;
  user_id: string | null;
  action: string;
  entity: string | null;
  entity_id: string | null;
  meta: Record<string, unknown>;
  ip: string | null;
  created_at: string;
}

export interface AuditPage {
  items: AuditEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface ReadinessCheck {
  ok: boolean;
  detail: string | null;
}

export interface Readiness {
  status: string;
  version: string;
  checks: Record<string, ReadinessCheck>;
}

// --- onboarding ------------------------------------------------------------

export type OnboardingStatus =
  | 'not_started'
  | 'in_progress'
  | 'complete'
  | 'skipped';

export interface OnboardingStep {
  id: string;
  label: string;
  complete: boolean;
}

export interface ContainerInfo {
  runtime: 'docker' | 'kiri' | 'podman' | null;
  available: boolean;
  version: string | null;
  rootless: boolean | null;
  compose: string | null;
  install_command: string | null;
  error: string | null;
}

export interface OnboardingState {
  status: OnboardingStatus | string;
  steps: OnboardingStep[];
  state: Record<string, unknown>;
}

export interface OnboardingComplete {
  status: string;
  completed_at: string | null;
  state: Record<string, unknown>;
}

export interface SmokeResult {
  document: string;
  clauses: number;
  risks: number;
  missing_clauses: number;
  risk_score: number;
  risk_level: string;
  ai_status: string;
  duration_ms: number;
  use_llm: boolean;
}


// --- providers (BYOK) ------------------------------------------------------

export interface ProviderPreset {
  id: string;
  label: string;
  type: string;
  base_url: string;
  description: string;
  local: boolean;
  requires_key: boolean;
  requires_base_url: boolean;
  api_version: string | null;
  api_key_header: string | null;
  embedding_supported: boolean;
  task_models: Record<string, string>;
  model_hints: Record<string, string[]>;
}

export interface ProviderInfo {
  id: string;
  label: string;
  type: string;
  base_url: string;
  enabled: boolean;
  local: boolean;
  preset: string | null;
  source: string;
  removable: boolean;
  has_api_key: boolean;
  api_key_hint: string | null;
  api_version: string | null;
  api_key_header: string | null;
  capabilities: string[];
  requires_key: boolean;
  embedding_supported: boolean;
  model_hints: Record<string, string[]>;
}

export interface ProviderTask {
  provider: string;
  model: string;
  temperature?: number;
  max_tokens?: number;
  context?: number;
  timeout_s?: number;
  dimensions?: number | null;
  batch_size?: number;
}

export interface ProviderPage {
  presets: ProviderPreset[];
  providers: ProviderInfo[];
  tasks: Record<string, ProviderTask>;
  offline: boolean;
  online_active: string[];
  can_restore_offline: boolean;
  updated_at: string | null;
}

export interface ProviderCreateInput {
  preset: string;
  provider_id?: string;
  label?: string;
  base_url?: string;
  api_key?: string;
  api_version?: string;
  api_key_header?: string;
  enabled?: boolean;
  allow_online?: boolean;
}

export interface ProviderUpdateInput {
  label?: string;
  base_url?: string;
  api_key?: string;
  clear_api_key?: boolean;
  api_version?: string;
  api_key_header?: string;
  enabled?: boolean;
  allow_online?: boolean;
}

export interface ProviderTestResult {
  ok: boolean;
  provider: string;
  version: string | null;
  models: string[];
  model_count: number;
  error: string | null;
  duration_ms: number;
}

export interface ProviderRoutingInput {
  tasks: Record<string, { provider: string; model: string }>;
  allow_online?: boolean;
}

// --- backups ---------------------------------------------------------------

export interface BackupInfo {
  name: string;
  created_at: string;
  size_bytes: number;
  database_schema: string | null;
  entries: number;
}

export interface BackupPage {
  items: BackupInfo[];
  backup_dir: string;
}

export interface RestoreResult {
  name: string;
  database_schema: string | null;
  files_restored: number;
  config_restored: string[];
  onboarding_restored: boolean;
  restart_required: boolean;
}

export interface DeleteResult {
  rows_deleted: number;
  files_removed: number;
  onboarding_reset: boolean;
  confirmation: string;
}
