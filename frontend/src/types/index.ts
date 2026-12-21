export interface PublicBoard {
  source: string;
  board: string;
  employer: string;
  careers_url: string;
  terms_url: string;
}

export interface JobPosting {
  id: string;
  title: string;
  employer_name: string;
  location: string | null;
  workplace_type: 'remote' | 'hybrid' | 'on_site' | null;
  employment_type: string | null;
  description_text: string;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  url: string | null;
  observed_at: string;
  source_name?: string;
  career_stage?: 'early' | 'experienced' | 'unspecified';
  targeting_status?: string;
  targeting_reason?: string | null;
  match_tier?: string;
  match_score?: number;
  match_explanation?: {
    strengths?: string[];
    gaps?: string[];
    raw_score?: number;
    tier?: string;
    missing_critical?: string[];
  };
}

export interface CandidateExperience {
  company: string;
  role: string;
  location?: string;
  start_date: string;
  end_date: string;
  description: string;
}

export interface CandidateEducation {
  institution: string;
  degree: string;
  field_of_study: string;
  start_year: string;
  end_year: string;
}

export interface CandidateProject {
  title: string;
  role: string;
  url?: string;
  description: string;
}

export interface CandidateCertification {
  name: string;
  issuer: string;
  issue_date: string;
}

export interface CandidateProfile {
  id?: string;
  name?: string;
  full_name?: string;
  headline?: string;
  summary?: string;
  contact_info?: {
    email?: string;
    phone?: string;
    location?: string;
    linkedin?: string;
    github?: string;
    portfolio?: string;
    languages?: string[];
  };
  contact_email?: string;
  email?: string;
  phone?: string;
  location?: string;
  linkedin_url?: string;
  github_url?: string;
  portfolio_url?: string;
  skills?: string[] | Array<{ name: string; category?: string; proficiency_level?: string; years_experience?: number }>;
  languages?: string[];
  employment?: CandidateExperience[];
  experiences?: CandidateExperience[];
  education?: CandidateEducation[];
  educations?: CandidateEducation[];
  projects?: CandidateProject[];
  certifications?: CandidateCertification[];
  profile?: Record<string, unknown>;
  completeness?: {
    score?: number;
    percentage?: number;
    is_complete?: boolean;
    missing_elements?: string[];
    strengths?: string[];
    details?: Record<string, boolean>;
  };
}

export interface FactProvenance {
  provenance_id?: string;
  document_version_id: string;
  byte_start: number;
  byte_end: number;
  evidence_hash: string;
  snippet?: string;
  cells?: Array<{
    sheet_name: string | null;
    row_index: number;
    column_index: number;
    cell_reference: string;
  }>;
  created_at?: string;
}

export interface CandidateFact {
  fact_id: string;
  fact_type: string;
  value: Record<string, unknown>;
  verification_state: 'UNREVIEWED' | 'DOCUMENT_SUPPORTED' | 'USER_VERIFIED' | 'CONFLICTED' | 'REJECTED' | 'SUPERSEDED';
  confidence_score?: number;
  created_at?: string;
}

export interface DocumentSection {
  heading: string | null;
  suggested_fact_type?: string | null;
  text: string;
  byte_start: number;
  byte_end: number;
}

export type EvidenceSourceClassification = 'PERSONAL' | 'PUBLIC';

export interface GitHubEvidenceSource {
  repository: string;
  commit_sha: string;
  path: string;
  source_url: string;
}

export interface EvidenceSuggestionSelection {
  document_id: string;
  document_version_id: string;
  original_sha256: string;
  byte_start: number;
  byte_end: number;
}

export interface ParsedDocumentResult {
  document_id: string | null;
  document_version_id: string | null;
  filename: string;
  media_type: string;
  original_sha256: string;
  text_artifact_sha256?: string;
  sections_count?: number;
  sections?: DocumentSection[];
  raw_text: string;
  metadata?: { format?: string; declared_source_classification?: EvidenceSourceClassification; github_source?: GitHubEvidenceSource;
    registered_source?: { label: string; kind: string; relative_path: string; revision: string | null; cloud_processing: 'DENIED' };
    declared_dependencies?: string[];
    page_count?: number; pdf_text_blocks?: Array<{ page: number; bbox: number[]; byte_start: number; byte_end: number }>;
    provenance_cells?: Array<{
    sheet?: string;
    coordinate: string;
    value: string;
    byte_start: number;
    byte_end: number;
  }> };
}

export interface EvidenceDocument {
  document_id: string;
  display_name: string;
  state: 'ACTIVE' | 'RETIRED';
  created_at: string;
  retired_at: string | null;
}

export interface EvidenceDocumentVersion {
  document_version_id: string;
  document_id: string;
  blob_hash: string;
  version_number: number;
  filename: string;
  extraction_status: string;
}

export interface ApplicationHistory {
  from_status: string | null;
  to_status: string;
  created_at: string;
  transition_reason: string | null;
}

export interface TrackedApplication {
  id: string;
  job_posting_id: string;
  status: string;
  notes: string | null;
  version: number;
  follow_up_deadline: string | null;
  next_interview_at: string | null;
  applied_at: string | null;
  created_at: string;
  updated_at: string;
  job_title?: string | null;
  employer_name?: string | null;
  job?: JobPosting;
  action_required?: 'GMAIL_DRAFT_READY' | 'GMAIL_DRAFT_REVIEW' | 'MANAGED_FORM_REVIEW' | 'CHROME_FORM_REVIEW' | null;
  form_action_reason?: string | null;
}

export type HostedRankingProvider = 'groq' | 'gemini' | 'openai' | 'anthropic';

export interface DeliveryHistory {
  related_hold: boolean;
  attempts: Array<{
    id: string;
    channel: 'LEVER' | 'GMAIL' | 'GMAIL_DRAFT' | 'BROWSER' | 'MANUAL' | 'SIMULATION';
    state: 'RESERVED' | 'WRITE_INTENT' | 'CONFIRMATION_UNKNOWN' | 'TRANSPORT_ACCEPTED' | 'CONFIRMED'
      | 'ATTESTED' | 'PROVEN_NOT_SENT' | 'SIMULATED' | 'DRAFT_READY' | 'DRAFT_OUTCOME_UNKNOWN';
    created_at: string;
    proof_kind?: 'PROVIDER_CONFIRMED' | 'TRANSPORT_ACCEPTED' | 'CANDIDATE_ATTESTED' | 'SIMULATION' | null;
    proof_sha256?: string | null;
    can_attest: boolean;
  }>;
}

export interface TrackedApplicationDetail extends TrackedApplication {
  status_history: ApplicationHistory[];
  delivery?: DeliveryHistory;
  submitted_resume_snapshot?: string | null;
  submitted_cover_letter_snapshot?: string | null;
}

export interface AnswerBankItem {
  id: string;
  category: string;
  question: string;
  answer: string;
  reuse_consent: boolean;
  is_revoked: boolean;
  created_at: string;
  updated_at: string;
}

export type SourceAction = 'PUBLIC_READ' | 'PUBLIC_FORM_PREVIEW' | 'AUTHORIZED_API_SUBMIT' | 'MANUAL_ONLY' | 'UNSUPPORTED';

export type ProviderOperation = 'DISCOVER_LIST' | 'DISCOVER_HIRING_POST' | 'CHECK_LIVENESS' | 'INSPECT_FORM'
  | 'READ_QUESTIONS' | 'UPLOAD' | 'API_SUBMIT' | 'EXTENSION_SUBMIT' | 'MANAGED_BROWSER_SUBMIT'
  | 'EMAIL_SUBMIT' | 'LOOKUP_RECEIPT' | 'HUMAN_ASSIST' | 'MANUAL_HANDOFF' | 'PLATFORM_NATIVE';

export interface SourceCapability {
  operation: ProviderOperation;
  principal: 'LOCAL_OPERATOR' | 'CANDIDATE' | 'EMPLOYER' | 'PARTNER' | 'PLATFORM';
  tier: 1 | 2 | 3 | 4 | 5;
  channel: string;
  state: 'AVAILABLE' | 'DISABLED' | 'REQUIRES_EXTERNAL_AUTHORITY' | 'UNSUPPORTED' | 'MANUAL_ONLY' | 'REVIEW_REQUIRED';
  reason: string;
  region?: string | null;
  tenant?: string | null;
  contract_version?: string | null;
  endpoint?: string | null;
  method?: 'GET' | null;
  approved_at?: string | null;
  expires_at?: string | null;
}

export interface PostingIdentityEvidence {
  state: 'UNRESOLVED' | 'POSSIBLE' | 'VERIFIED' | 'REJECTED';
  canonical_job_id: string | null;
  verified_match_id?: string | null;
  related_posting_id?: string | null;
  provider?: string | null;
  tenant?: string | null;
  region?: string | null;
  native_posting_id?: string | null;
  reason: string;
}

export interface SourceConnectorConfig {
  supported_actions?: SourceAction[];
  capabilities?: SourceCapability[];
  source_name: string;
  display_name: string;
  capability_status: string;
  is_enabled: boolean;
  is_read_only: boolean;
  rate_limit_requests_per_minute: number;
  min_poll_interval_seconds: number;
  terms_reviewed_at: string | null;
  terms_review_reference: string | null;
  live_fetching_enabled: boolean;
  notes?: string;
}

export interface SourceSubscription {
  capabilities?: SourceCapability[];
  live_board_allowed?: boolean;
  id: string;
  source_name: string;
  employer_handle: string;
  display_name: string | null;
  is_enabled: boolean;
  last_successful_run_at: string | null;
  circuit_breaker_reason: string | null;
}

export interface SourceSyncResult {
  status: 'COMPLETED';
  source_name: string;
  display_name: string;
  message: string;
  subscription_id: string;
  run_id: string;
  jobs_ingested: number;
  jobs_updated: number;
  jobs_seen: number;
  pages_processed: number;
}

export interface AiStatus {
  provider_configuration_error?: string | null;
  hosted_drafting_available?: boolean;
  hosted_provider_consents?: Partial<Record<HostedRankingProvider, string>>;
  hosted_draft_consent_version?: string;
  active_mode?: string;
  provider_mode: string;
  anthropic_configured: boolean;
  openai_configured: boolean;
  paid_ai_enabled: boolean;
  live_inference_authorized?: boolean;
  budget_cap_usd: number;
  committed_spend_usd: number;
  active_reservations_usd?: number;
  remaining_budget_usd?: number;
}

export type CheckableAiProvider = 'groq' | 'gemini' | 'openai' | 'anthropic' | 'ollama';
export type AiConnectionStatus = 'NOT_CONFIGURED' | 'CONFIGURED_UNVERIFIED' | 'VERIFIED' | 'UNAVAILABLE' | 'AUTH_FAILED' | 'RATE_LIMITED';

export interface AiProviderInfo {
  provider_id: string;
  name: string;
  status: string; // ACTIVE_DEFAULT, CONFIGURED_UNVERIFIED, FENCED, NEEDS_CONFIGURATION, NEEDS_KEY
  circuit_state: 'CLOSED' | 'OPEN' | 'HALF_OPEN';
  is_available: boolean;
  requires_key: boolean;
  has_key: boolean;
  cost_per_evaluation_usd?: number;
  description?: string;
  models?: string[];
  base_url?: string;
  connection_status?: AiConnectionStatus;
}

export interface AiSpendApprovalResponse {
  approved: boolean;
  reservation_token: string;
  expires_at?: string;
  estimated_cost_usd?: number;
}

export interface SystemStatus {
  workspace_mode?: 'controlled' | 'candidate';
  status: string;
  database?: {
    connected: boolean;
    version?: string;
  };
  storage?: {
    writable: boolean;
    path: string;
  };
  loopback_enforced: boolean;
  worker?: {
    status: string;
    controllable?: boolean;
    last_heartbeat?: string;
    active_tasks?: number;
  };
  scheduler?: {
    status: string;
    timezone?: string;
    next_run?: string;
  };
  queue?: {
    counts_available: boolean;
    pending: number;
    failed: number;
  };
  redis?: {
    configured: boolean;
    connected: boolean;
    error?: string | null;
  };
}

export interface ActivityEvent {
  id: string | number;
  type: string;
  title: string;
  detail: string;
  timestamp: string | null;
  metadata?: Record<string, unknown>;
}

export interface BackgroundTask {
  id: string;
  task_type: string;
  status: string;
  idempotency_key?: string;
  attempts_count: number;
  max_attempts: number;
  created_at: string;
  discovery_outcome?: {
    status: 'COMPLETED' | 'DEFERRED' | 'FAILED' | 'PARTIAL' | 'SKIPPED';
    boards_completed?: number;
    boards_failed?: number;
    boards_skipped?: number;
    boards_deferred?: number;
    jobs_ingested?: number;
    jobs_updated?: number;
  } | null;
}

export interface CampaignSettings {
  enabled: boolean;
  scheduled: boolean;
  paused?: boolean;
  schedule_hour?: number;
  revision: number;
  candidate_limit: number;
  updated_at: string;
  automatic_packet_freeze?: boolean;
}

export interface ApplicationRoute {
  channel: 'MANAGED_BROWSER' | 'CHROME_ASSISTED' | 'GMAIL_DRAFT' | 'AUTHORIZED_ATS_API' | 'MANUAL_HANDOFF' | 'UNSUPPORTED';
  reason: string;
  destination?: string | null;
  recipient?: string | null;
  controlled?: boolean;
}

export interface CampaignCandidate {
  id: string;
  posting_id: string;
  snapshot_id: string;
  job_title: string;
  application_route?: ApplicationRoute | null;
  task_status: string | null;
  delivery_state?: 'EXECUTING' | 'RECONCILE' | 'TRACKING' | 'ACTION_NEEDED' | 'STOPPED' | null;
  stage: 'DISCOVERED' | 'MATCHED' | 'POLICY_CHECKED' | 'READY_FOR_REVIEW' | 'REVIEW_REQUIRED' | 'BLOCKED' | 'STALE' | 'STOPPED';
  reason_code: string | null;
  fit_tier: string | null;
  fit_score: number | null;
  updated_at: string;
}

export interface CampaignStatus extends CampaignSettings {
  candidates: CampaignCandidate[];
  latest_run: {
    task_id: string;
    status: string;
    phase: 'APPROVED_BOARD_POLL' | 'LOCAL_SCAN';
    outcome: string | null;
  } | null;
  packet_validation: {
    candidate_id: string;
    plan_id: string | null;
  state: 'ACTION_NEEDED' | 'VALIDATED' | 'EXECUTING' | 'RECONCILE' | 'TRACKING';
    reason_code: string | null;
    packet_sha256: string | null;
    application_id: string | null;
    application_status: string | null;
    dispatches: Array<{
      channel: 'GMAIL' | 'LEVER' | 'BROWSER';
      plan_id: string;
      status: 'QUEUED' | 'ACCEPTED' | 'CONFIRMED' | 'REJECTED' | 'CONFIRMATION_UNKNOWN';
      provider_id: string | null;
    }>;
  } | null;
}

export interface CampaignDraft {
  candidate_id: string;
  posting_id: string;
  snapshot_id: string;
  review_state: 'UNREVIEWED';
  resume_markdown: string;
  cover_letter_markdown: string;
  fact_hashes: Record<string, string>;
  frozen_packet?: { plan_id: string; packet_hash: string; review_state: 'UNREVIEWED' | 'USER_REVIEWED' } | null;
}

export interface DeliveryConnection {
  provider: 'GMAIL' | 'LEVER';
  ownership: 'CANDIDATE' | 'EMPLOYER';
  operation: 'SEND_APPLICATION_EMAIL' | 'SUBMIT_APPLICATION';
  state: 'NOT_CONFIGURED' | 'AVAILABLE' | 'REVOKED' | 'CONFIGURATION_CHANGED';
  revision: string;
}

export interface GmailConnectionStatus {
  state: 'not_configured' | 'unavailable' | 'connecting' | 'disconnected' | 'connect_failed' | 'connected' | 'expired' | 'revocation_pending';
  error: string | null;
  send_available?: boolean;
}

export interface GmailReview {
  recipient: string;
  subject: string;
  body: string;
  attachment_name: string;
  attachment_sha256: string;
  message_sha256: string;
}

export interface GmailDelivery {
  plan_id: string;
  status: 'ACCEPTED' | 'REJECTED' | 'CONFIRMATION_UNKNOWN';
  provider_message_id: string | null;
  error_code: string | null;
}

export interface LeverReview {
  site: string;
  posting_id: string;
  applicant_name: string;
  applicant_email: string;
  cover_letter: string;
  resume_pdf_sha256: string;
  submission_sha256: string;
}

export interface LeverDelivery {
  plan_id: string;
  status: 'CONFIRMED' | 'REJECTED' | 'CONFIRMATION_UNKNOWN';
  provider_application_id: string | null;
  error_code: string | null;
}

export interface LeverDeliveryView {
  configured: boolean;
  delivery: LeverDelivery | null;
}

export interface BrowserDelivery extends Omit<LeverDelivery, 'status'> {
  id: string;
  status: LeverDelivery['status'] | 'QUEUED';
  task_id: string | null;
  receipt_sha256: string | null;
  review_available?: boolean;
  phase?: 'QUEUED' | 'FILLING' | 'SUBMITTING' | 'RECONCILING' | 'COMPLETE' | 'STOPPED';
}

export interface ChromeFormPreview {
  status: 'CHROME_PREVIEW';
  destination: string;
  employer: string;
  posting_id: string;
  name: string;
  email: string;
  packet_fingerprint: string;
  expires_at_ms: number;
  resume_sha256: string;
  cover_letter_sha256: string;
  approved_answers: Array<{ question: string; answer: string; category: string }>;
}

export type BrowserReview = { status: 'ACTION_NEEDED'; reason: string; action_url?: string; question?: string } | {
  status: 'PREVIEW';
  review_token: string;
  form_sha256: string;
  destination: string;
  employer: string;
  posting_id: string;
  disclosure: string;
  fields: Array<{ name: string; label: string; source: string; answer?: string }>;
  name: string;
  email: string;
  resume_sha256: string;
  cover_letter_sha256: string;
};

export type ChromeFormAction = 'CHROME_REQUIRED_FIELDS' | 'CHROME_FORM_CHANGED' | 'CHROME_REVIEW_AND_COMPLETE';

export interface BrowserQuestionReview {
  channel: 'MANAGED_BROWSER' | 'CHROME_ASSISTED';
  form_sha256: string;
  question: string;
  answer: string | null;
  revision: number;
  editable: boolean;
}

export interface BrowserSitePermission {
  available: boolean;
  destination: string | null;
  action: 'INSPECT' | 'SUBMIT' | null;
  expires_at_ms: number | null;
}

export interface EmployerApplicationQuestions {
  posting_id: string;
  snapshot_id: string;
  observed_at: string;
  form_sha256?: string;
  revision?: number;
  status?: 'NEEDS_ACTION' | 'READY_FOR_HANDOFF' | 'STALE';
  answers?: Record<string, string>;
  writable_questions?: number[];
  review_required: boolean;
  data_consent_review_required: boolean;
  questions: Array<{
    label: string;
    required: boolean;
    category: 'STANDARD' | 'CUSTOM' | 'LOCATION' | 'COMPLIANCE' | 'DEMOGRAPHIC';
    review_required: boolean;
    fields: Array<{ name: string; kind: string; options: string[] }>;
  }>;
}

export interface UserSettings {
  application_cooldown_days: number;
  daily_submission_cap: number | null;
  same_company_cooldown_days?: number;
  daily_application_cap?: number | null;
  remote_compensation_floor_inr_monthly?: string | null;
  onsite_hybrid_compensation_floor_inr_monthly?: string | null;
  target_roles?: string[];
  target_locations?: string[];
  workplace_arrangements?: string[];
  sponsorship_requirement?: string;
  visa_sponsorship_required?: string | boolean;
  auto_tailor_resume?: boolean;
  auto_tailor_enabled?: boolean;
  dry_run_simulation_mode?: boolean;
  simulation_mode?: boolean;
  ai_provider_mode?: string;
  ai_operation_mode?: string;
  ai_budget_limit_usd?: number;
  ai_budget_cap_usd?: number;
  allow_broadened_roles?: boolean;
  minimum_compensation?: {
    amount: string;
    currency?: string;
    period?: string;
    version?: number;
  };
}

export interface ImportPreviewResponse {
  is_valid: boolean;
  checksum_verified: boolean;
  preview_token: string;
  warnings: string[];
  collision_counts?: Record<string, number>;
  new_counts?: Record<string, number>;
}

export interface InterviewQuestion {
  id: string;
  text: string;
  category: 'technical' | 'behavioral' | 'situational';
  role?: string;
  tips?: string[];
  rubric_criteria?: string[];
}

export interface InterviewEvaluationResult {
  attempt_id: string;
  timestamp: string;
  question_id: string;
  score: number;
  category_scores: {
    technical_depth: number;
    clarity_structure: number;
    relevance: number;
    evidence_grounding: number;
    [key: string]: number;
  };
  strengths: string[];
  gaps: string[];
  suggestions: string[];
  evidence_alignment: {
    matched_facts?: string[];
    citations_count?: number;
    alignment_score?: number;
    [key: string]: unknown;
  };
  evaluation_mode?: string;
  cost_usd?: number;
}

export interface PracticeSessionRecord {
  id: string;
  question: InterviewQuestion;
  candidate_answer: string;
  evaluation: Omit<InterviewEvaluationResult, 'attempt_id' | 'timestamp'>;
  duration_seconds: number;
  word_count: number;
  timestamp: string;
}

export interface ManualHandoffPacket {
  application_id: string;
  delivery?: DeliveryHistory;
  application_version: number;
  handoff_plan_id?: string | null;
  gmail_dispatch_plan_id?: string | null;
  lever_dispatch_plan_id?: string | null;
  browser_dispatch_plan_id?: string | null;
  browser_delivery_controlled?: boolean | null;
  application_route?: ApplicationRoute | null;
  job_title: string;
  employer_handle: string;
  destination_url?: string;
  resume_markdown: string;
  cover_letter_markdown: string;
  answers: Array<{
    question_id?: string;
    question: string;
    answer: string;
    category?: string;
  }>;
  material_status: string;
  review_required: boolean;
  unresolved_gates: string[];
  instructions?: string;
}
