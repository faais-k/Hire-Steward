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
  metadata?: { format?: string; provenance_cells?: Array<{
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
}

export interface TrackedApplicationDetail extends TrackedApplication {
  status_history: ApplicationHistory[];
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

export interface SourceConnectorConfig {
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
}

export interface AiSpendApprovalResponse {
  approved: boolean;
  reservation_token: string;
  expires_at?: string;
  estimated_cost_usd?: number;
}

export interface SystemStatus {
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

export interface UserSettings {
  application_cooldown_days: number;
  daily_submission_cap: number;
  same_company_cooldown_days?: number;
  daily_application_cap?: number;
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
  application_version: number;
  handoff_plan_id?: string | null;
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
