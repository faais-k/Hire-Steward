import type {
  JobPosting,
  TrackedApplication,
  TrackedApplicationDetail,
  CandidateProfile,
  CandidateFact,
  FactProvenance,
  ParsedDocumentResult,
  EvidenceDocument,
  EvidenceDocumentVersion,
  EvidenceSourceClassification,
  EvidenceSuggestionSelection,
  AnswerBankItem,
  SourceConnectorConfig,
  SourceCapability,
  PostingIdentityEvidence,
  SourceSubscription,
  SourceSyncResult,
  PublicBoard,
  AiStatus,
  AiProviderInfo,
  AiConnectionStatus,
  CheckableAiProvider,
  HostedRankingProvider,
  AiSpendApprovalResponse,
  SystemStatus,
  ActivityEvent,
  UserSettings,
  ImportPreviewResponse,
  BackgroundTask,
  CampaignDraft,
  CampaignSettings,
  CampaignStatus,
  GmailConnectionStatus,
  DeliveryConnection,
  GmailDelivery,
  GmailReview,
  LeverDelivery,
  BrowserDelivery,
  BrowserReview,
  LeverDeliveryView,
  LeverReview,
  EmployerApplicationQuestions,
  InterviewQuestion,
  InterviewEvaluationResult,
  PracticeSessionRecord,
  ManualHandoffPacket,
} from '../types';

export interface AiAnswer {
  answer: string;
  source: string;
  evidence_gaps?: string[];
  verification_warning: string | null;
  provenance: Array<{
    fact_id: string;
    document_version_id: string;
    byte_start: number;
    byte_end: number;
  }>;
}

type JobListItem = Omit<Partial<JobPosting>, 'workplace_type'> & Pick<JobPosting, 'id' | 'title'> & {
  employer_handle?: string;
  last_observed_at?: string;
  created_at?: string;
  canonical_url?: string | null;
  workplace_type?: JobPosting['workplace_type'] | 'onsite';
  assessment?: { fit_tier: string; overall_score: number | null };
};

function normalizePosting(job: JobListItem): JobPosting {
  return {
    ...job,
    employer_name: job.employer_name || job.employer_handle || '',
    observed_at: job.last_observed_at ?? job.observed_at ?? job.created_at ?? '',
    location: job.location ?? null,
    workplace_type: job.workplace_type === 'onsite' ? 'on_site' : job.workplace_type ?? null,
    employment_type: job.employment_type ?? null,
    description_text: job.description_text ?? '',
    salary_min: job.salary_min ?? null,
    salary_max: job.salary_max ?? null,
    salary_currency: job.salary_currency ?? null,
    url: job.url ?? job.canonical_url ?? null,
    match_tier: job.assessment ? job.assessment.fit_tier : job.match_tier,
    match_score: job.assessment ? job.assessment.overall_score ?? undefined : job.match_score,
  };
}

type RequirementEvaluation = {
  requirement_id: string;
  text: string;
  status: string;
  explanation: string;
};

export interface JobDetail {
  candidate_application_url?: string | null;
  application_contact?: { address: string; source_url: string; observed_at: string } | null;
  job_identity?: PostingIdentityEvidence | null;
  possible_reposts?: { posting_id: string; source_name: string; description_similarity: number }[];
  capabilities?: SourceCapability[];
  posting?: Pick<JobListItem, 'id' | 'source_name' | 'employer_name' | 'employer_handle' | 'last_observed_at'> & {
    source_verification_status: string;
    lifecycle_status: string;
    is_synthetic_fixture: boolean;
  };
  snapshot: { description_plain: string | null; canonical_url: string | null; apply_url?: string | null; level?: string | null };
  assessment: {
    overall_explanation?: string;
    confidence_level?: string;
    heuristic_notice?: string | null;
    qualification_gaps: string[];
    uncertainties: string[];
    required_evaluations: RequirementEvaluation[];
    preferred_evaluations: RequirementEvaluation[];
    structural_evaluations: RequirementEvaluation[];
  };
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public message: string,
    public data?: unknown
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function requestResponse(endpoint: string, options: RequestInit = {}): Promise<Response> {
  const url = endpoint.startsWith('http') ? endpoint : endpoint;
  const headers = new Headers(options.headers || {});
  
  if (!headers.has('Content-Type') && !(options.body instanceof Uint8Array) && !(options.body instanceof Blob)) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await window.fetch(url, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let errorData: unknown;
    try {
      errorData = await response.json();
    } catch {
      errorData = await response.text();
    }
    const msg = typeof errorData === 'object' && errorData !== null && 'detail' in errorData
      ? String((errorData as { detail: unknown }).detail)
      : `Request failed with status ${response.status}`;
    throw new ApiError(response.status, msg, errorData);
  }
  return response;
}

async function request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
  const response = await requestResponse(endpoint, options);
  // Handle empty responses
  if (response.status === 204) {
    return {} as T;
  }

  return response.json();
}

export interface GmailDraftReview {
  mailbox: string;
  recipient: string;
  subject: string;
  body: string;
  message_sha256: string;
  resume_sha256: string;
  cover_letter_sha256: string;
}

export interface StandingLeverAuthority {
  id: string;
  site: string;
  revision: number;
  state: 'ACTIVE' | 'PAUSED' | 'REVOKED';
  daily_cap: number;
  minimum_fit: number;
  expires_at: string;
  used_today: number;
}

export interface StandingLeverStatus {
  enabled: boolean;
  configured: boolean;
  authorities: StandingLeverAuthority[];
}

type GmailDraftCheck = 'PRESENT' | 'CONTENT_MATCHED' | 'CONTENT_CHANGED' | 'NOT_FOUND' | 'UNKNOWN';

export interface GmailDraftRecord {
  plan_id: string;
  state: string;
  draft_id: string | null;
  error: string | null;
  gmail_url: string | null;
  last_check?: GmailDraftCheck | null;
}

export interface EvidenceSource {
  id: string;
  label: string;
  root: string;
  kind: string;
  active: boolean;
  extensions: string[];
  selected_paths: string[];
  task_status: string | null;
  file_count: number;
  history: Array<{
    finished_at: string; state: string; revision: string | null;
    imported: number; removed: number; unchanged: number; errors: number; error_code: string | null;
  }>;
  file_errors: Array<{ relative_path: string; error_code: string }>;
}

export const api = {
  async getEvidenceSources(signal?: AbortSignal): Promise<EvidenceSource[]> {
    return request('/api/v1/evidence/sources', { cache: 'no-store', referrerPolicy: 'same-origin', signal });
  },
  async registerEvidenceSource(root: string, kind: string, extensions: string[], selectedPaths: string[]): Promise<EvidenceSource> {
    return request('/api/v1/evidence/sources', {
      method: 'POST', body: JSON.stringify({ root, kind, extensions, selected_paths: selectedPaths, confirm_local_use: true }),
    });
  },
  async syncEvidenceSource(id: string, full = false): Promise<EvidenceSource> {
    return request(`/api/v1/evidence/sources/${encodeURIComponent(id)}/sync`, {
      method: 'POST', body: JSON.stringify({ full }),
    });
  },
  async removeEvidenceSource(id: string): Promise<EvidenceSource> {
    return request(`/api/v1/evidence/sources/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },
  // Jobs
  async getJobs(params?: { search?: string; workplace?: string; tier?: string; sort?: string; includeFiltered?: boolean;
    source?: string; careerStage?: string; activeOnly?: boolean; offset?: number; signal?: AbortSignal }): Promise<{ items: JobPosting[]; total: number; demo_fixtures_available?: boolean }> {
    const q = new URLSearchParams();
    if (params?.search) q.append('search', params.search);
    if (params?.workplace) q.append('workplace_type', params.workplace === 'on_site' ? 'onsite' : params.workplace);
    if (params?.tier) q.append('tier', params.tier);
    if (params?.sort) q.append('sort_by', params.sort);
    if (params?.includeFiltered) q.append('include_filtered', 'true');
    if (params?.source) q.append('source_name', params.source);
    if (params?.careerStage) q.append('career_stage', params.careerStage);
    if (params?.activeOnly) q.append('lifecycle_status', 'ACTIVE');
    if (params?.offset) q.append('offset', String(params.offset));
    const qs = q.toString();
    const response = await request<{ items: JobListItem[]; total: number; demo_fixtures_available?: boolean }>(
      `/api/v1/jobs${qs ? `?${qs}` : ''}`, { signal: params?.signal },
    );
    return {
      ...response,
      items: response.items.map(normalizePosting),
    };
  },

  async getJob(id: string, signal?: AbortSignal): Promise<JobDetail> {
    return request<JobDetail>(`/api/v1/jobs/${encodeURIComponent(id)}`, { signal });
  },

  async loadGreenhouseApplicationQuestions(postingId: string): Promise<EmployerApplicationQuestions> {
    return request('/api/v1/sources/greenhouse/postings/' + encodeURIComponent(postingId) + '/application-questions', {
      method: 'POST',
    });
  },

  async createJob(job: Partial<JobPosting>): Promise<JobPosting> {
    const created = await request<JobListItem>('/api/v1/jobs', {
      method: 'POST',
      body: JSON.stringify({ ...job, workplace_type: job.workplace_type === 'on_site' ? 'onsite' : job.workplace_type }),
    });
    return normalizePosting(created);
  },

  async seedJobs(): Promise<{ postings_seeded: number; message: string }> {
    return request<{ postings_seeded: number; message: string }>('/api/v1/jobs/seed-fixtures', {
      method: 'POST',
    });
  },

  // Applications
  async getApplications(): Promise<TrackedApplication[]> {
    return request<TrackedApplication[]>('/api/v1/applications');
  },

  async getApplication(id: string): Promise<TrackedApplicationDetail> {
    return request<TrackedApplicationDetail>(`/api/v1/applications/${encodeURIComponent(id)}`);
  },

  async createApplication(data: { job_posting_id: string; notes?: string }): Promise<TrackedApplication> {
    return request<TrackedApplication>('/api/v1/applications', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async updateApplicationDetails(id: string, data: {
    expected_version: number;
    follow_up_deadline?: string | null;
    next_interview_at?: string | null;
    notes?: string;
  }): Promise<TrackedApplicationDetail> {
    return request<TrackedApplicationDetail>(`/api/v1/applications/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  async updateApplicationStatus(id: string, target_status: string, note?: string): Promise<TrackedApplication> {
    return request<TrackedApplication>(`/api/v1/applications/${encodeURIComponent(id)}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ target_status, note }),
    });
  },

  // Candidate Profile & Ingestion
  async getCandidateKnowledge(): Promise<{ version_sha256: string; verified_facts: unknown[]; facts_to_review: unknown[] }> {
    return request('/api/v1/profile/knowledge', { cache: 'no-store', referrerPolicy: 'same-origin' });
  },

  async getProfile(): Promise<CandidateProfile> {
    return request<CandidateProfile>('/api/v1/profile');
  },

  async updateProfile(profile: Partial<CandidateProfile>): Promise<CandidateProfile> {
    return request<CandidateProfile>('/api/v1/profile', {
      method: 'PUT',
      body: JSON.stringify(profile),
    });
  },

  async parseDocument(
    fileBytes: Uint8Array, filename: string, sourceClassification?: EvidenceSourceClassification,
  ): Promise<ParsedDocumentResult> {
    const fallback = filename.replace(/[^\x20-\x7E]/gu, '_');
    const headers: Record<string, string> = {
      'x-filename': fallback,
      'Content-Type': 'application/octet-stream',
    };
    if (sourceClassification) headers['x-evidence-source-classification'] = sourceClassification;
    if (fallback !== filename) {
      const encoded = encodeURIComponent(filename).replace(/['()*]/g, (character) =>
        '%' + character.charCodeAt(0).toString(16).toUpperCase()
      );
      headers['x-filename-utf8'] = `UTF-8''${encoded}`;
    }
    return request<ParsedDocumentResult>('/api/v1/profile/parse-document', {
      method: 'POST',
      headers,
      body: fileBytes as unknown as BodyInit,
    });
  },

  async mapFact(data: {
    document_version_id: string;
    section_heading: string | null;
    section_text: string;
    excerpt: string;
    fact_type: string;
    byte_start: number;
    byte_end: number;
  }): Promise<{ fact_id: string; verification_state: string }> {
    return request<{ fact_id: string; verification_state: string }>('/api/v1/profile/map-fact', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async getEvidenceDocuments(): Promise<EvidenceDocument[]> {
    return request<EvidenceDocument[]>('/api/v1/documents');
  },

  async getEvidenceDocumentVersions(documentId: string): Promise<EvidenceDocumentVersion[]> {
    return request<EvidenceDocumentVersion[]>(`/api/v1/documents/${encodeURIComponent(documentId)}/versions`);
  },

  async getEvidenceDocumentPreview(documentId: string, versionId: string): Promise<ParsedDocumentResult> {
    return request<ParsedDocumentResult>(
      `/api/v1/profile/documents/${encodeURIComponent(documentId)}/versions/${encodeURIComponent(versionId)}/preview`,
    );
  },

  async getGitHubEvidenceRepositories(): Promise<{ repositories: string[]; files?: Record<string, string[]> }> {
    return request('/api/v1/profile/evidence/github/repositories');
  },

  async previewGitHubEvidence(repository: string, path?: string): Promise<ParsedDocumentResult> {
    return request('/api/v1/profile/evidence/github/preview', { method: 'POST', body: JSON.stringify({ repository, path }) });
  },

  async importGitHubEvidence(repository: string, commitSha: string, originalSha256: string, path?: string): Promise<ParsedDocumentResult> {
    return request('/api/v1/profile/evidence/github/import', {
      method: 'POST', body: JSON.stringify({ repository, path, commit_sha: commitSha, original_sha256: originalSha256, approved: true }),
    });
  },

  async saveEvidenceSuggestions(selections: EvidenceSuggestionSelection[]): Promise<{ facts: CandidateFact[] }> {
    return request('/api/v1/profile/evidence/review', { method: 'POST', body: JSON.stringify({ selections }) });
  },

  async getFacts(): Promise<CandidateFact[]> {
    return request<CandidateFact[]>('/api/v1/facts');
  },

  async getFactProvenance(id: string): Promise<FactProvenance[]> {
    return request<FactProvenance[]>(`/api/v1/facts/${encodeURIComponent(id)}/provenance?include_source=true`);
  },

  async createFact(data: { fact_type: string; value: Record<string, unknown> }): Promise<CandidateFact> {
    return request<CandidateFact>('/api/v1/facts', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async attachProvenance(factId: string, data: {
    document_version_id: string;
    byte_start: number;
    byte_end: number;
    excerpt: string;
  }): Promise<{ provenance_id: string }> {
    return request<{ provenance_id: string }>(`/api/v1/facts/${encodeURIComponent(factId)}/provenance`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async verifyFact(factId: string): Promise<{ fact_id: string; verification_state: string }> {
    return request<{ fact_id: string; verification_state: string }>(`/api/v1/facts/${encodeURIComponent(factId)}/verify`, {
      method: 'POST',
    });
  },

  async rejectFact(factId: string): Promise<{ fact_id: string; verification_state: string }> {
    return request<{ fact_id: string; verification_state: string }>(`/api/v1/facts/${encodeURIComponent(factId)}/reject`, {
      method: 'POST',
    });
  },

  // Preparation & Tailoring
  async approveHostedDraft(jobPostingId: string, consentVersion: string, provider?: HostedRankingProvider): Promise<AiSpendApprovalResponse> {
    return request('/api/v1/ai/approve-hosted-draft', {
      method: 'POST',
      body: JSON.stringify({ job_posting_id: jobPostingId, consent_version: consentVersion, provider }),
    });
  },

  async generateTailoredDraft(jobPostingId: string, hostedApprovalToken?: string, hostedProvider?: HostedRankingProvider): Promise<{
    tailored_resume: string;
    tailored_cover_letter: string;
    draft_evidence_token?: string;
    grounded_claims: Array<{ claim: string; fact_id?: string; source_excerpt?: string }>;
    generation_mode?: 'OLLAMA' | 'OLLAMA_NATIVE_TOOLS' | 'DETERMINISTIC' | 'GROQ_PUBLIC_RANKING'
      | 'HOSTED_PUBLIC_RANKING' | 'HOSTED_NATIVE_PUBLIC_RANKING';
    cost_usd?: number;
    has_sufficient_evidence?: boolean;
    unreviewed_claims?: unknown[];
  }> {
    return request('/api/v1/preparation/tailor', {
      method: 'POST',
      body: JSON.stringify({ job_posting_id: jobPostingId, hosted_approval_token: hostedApprovalToken, hosted_provider: hostedProvider }),
    });
  },

  async getReviewedMaterial(planId: string, kind: 'resume' | 'cover_letter', format: 'docx' | 'pdf' | 'tex'): Promise<Blob> {
    const response = await requestResponse(`/api/v1/preparation/plan/${encodeURIComponent(planId)}/export.${format}?kind=${kind}`, {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
    const expectedType = {
      pdf: 'application/pdf',
      docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      tex: 'text/x-tex',
    }[format];
    if (response.headers.get('Content-Type')?.split(';')[0] !== expectedType) {
      throw new ApiError(502, 'The server returned an unexpected download format.');
    }
    return response.blob();
  },

  async getSavedPacket(postingId: string): Promise<{
    plan_id: string;
    plan_hash: string;
    resume_markdown: string;
    cover_letter_markdown: string;
    answers: Array<{ question: string; answer: string; category: string }>;
    reviewed: boolean;
  }> {
    return request(`/api/v1/preparation/plan/current/${encodeURIComponent(postingId)}`, {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
  },

  async createSubmissionPlan(data: {
    job_posting_id: string;
    resume_text: string;
    cover_letter_text: string;
    draft_evidence_token?: string;
    campaign_candidate_id?: string;
  }): Promise<{
    plan_id: string;
    plan_hash: string;
    message: string;
    is_compensation_eligible: boolean;
    is_cooldown_clear: boolean;
    resume_markdown: string;
    cover_letter_markdown: string;
    answers: Array<{ question: string; answer: string; category: string }>;
  }> {
    return request('/api/v1/preparation/plan', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async reviewSubmissionPlan(planId: string, packetHash: string): Promise<{
    review_state: string; approval_state: string; packet_hash: string;
  }> {
    return request(`/api/v1/preparation/plan/${encodeURIComponent(planId)}/review`, {
      method: 'POST',
      body: JSON.stringify({ packet_sha256: packetHash }),
    });
  },

  async approveSubmissionPlan(planId: string): Promise<{
    plan_id: string;
    application_id?: string;
    review_state: string;
    approval_state: string;
    packet_hash: string;
    reviewed_at: string;
    message: string;
  }> {
    return request(`/api/v1/preparation/plan/${encodeURIComponent(planId)}/approve`, {
      method: 'POST',
    });
  },

  async simulateSubmission(data: {
    job_posting_id: string;
    plan_id?: string;
  }): Promise<{ simulation_id: string; receipt: string; dry_run: boolean; status: string }> {
    return request('/api/v1/preparation/simulate', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async generateRecruiterMessage(jobPostingId: string, tone?: string): Promise<{
    id: string;
    subject: string;
    body: string;
    word_count: number;
    tone: string;
    cited_facts: Array<{ claim_id: string; statement: string }>;
  }> {
    return request('/api/v1/preparation/recruiter-message', {
      method: 'POST',
      body: JSON.stringify({ job_posting_id: jobPostingId, tone: tone || 'Professional & Direct' }),
    });
  },

  async getReadiness(jobPostingId: string): Promise<{
    id: string;
    ready_for_submission: boolean;
    blocking_issues: string[];
    warnings: string[];
    checks: Array<{ name: string; passed: boolean; severity: string; details: string }>;
  }> {
    return request(`/api/v1/preparation/readiness/${encodeURIComponent(jobPostingId)}`);
  },

  // Answer Bank
  async getAnswers(): Promise<AnswerBankItem[]> {
    return request<AnswerBankItem[]>('/api/v1/answers');
  },

  async createAnswer(data: {
    category: string;
    question: string;
    answer: string;
    reuse_consent?: boolean;
  }): Promise<AnswerBankItem> {
    return request<AnswerBankItem>('/api/v1/answers', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async updateAnswer(id: string, data: { reuse_consent?: boolean; answer?: string }): Promise<AnswerBankItem> {
    return request<AnswerBankItem>(`/api/v1/answers/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  async revokeAnswer(id: string): Promise<AnswerBankItem> {
    return request<AnswerBankItem>(`/api/v1/answers/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },

  // Sources
  async getSources(): Promise<SourceConnectorConfig[]> {
    return request('/api/v1/sources');
  },

  async getGmailDraftConnection(): Promise<{ enabled: boolean; state: string; error: string | null; mailbox: string | null }> {
    return request('/api/v1/integrations/gmail/drafts/status');
  },

  async getStandingLever(): Promise<StandingLeverStatus> {
    return request('/api/v1/integrations/lever/standing');
  },

  async getGreenhouseQuestionReview(postingId: string): Promise<EmployerApplicationQuestions> {
    return request(`/api/v1/sources/greenhouse/postings/${encodeURIComponent(postingId)}/question-review`);
  },

  async saveGreenhouseQuestion(postingId: string, data: {
    form_sha256: string; revision: number; index: number; answer: string;
  }): Promise<EmployerApplicationQuestions> {
    return request(`/api/v1/sources/greenhouse/postings/${encodeURIComponent(postingId)}/question-review`, {
      method: 'PUT', body: JSON.stringify(data),
    });
  },

  async configureStandingLever(input: {
    site: string; expected_revision: number; daily_cap: number; minimum_fit: number; days: number;
  }): Promise<StandingLeverAuthority> {
    return request('/api/v1/integrations/lever/standing', {
      method: 'PUT', body: JSON.stringify({ ...input, confirm_disclosures: true }),
    });
  },

  async changeStandingLever(row: StandingLeverAuthority, state: StandingLeverAuthority['state']): Promise<StandingLeverAuthority> {
    return request(`/api/v1/integrations/lever/standing/${encodeURIComponent(row.id)}/state`, {
      method: 'POST', body: JSON.stringify({ expected_revision: row.revision, state }),
    });
  },

  async connectGmailDrafts(): Promise<{ authorization_url: string }> {
    return request('/api/v1/integrations/gmail/drafts/connect', { method: 'POST' });
  },

  async revokeGmailDrafts(): Promise<void> {
    await request('/api/v1/integrations/gmail/drafts/revoke', { method: 'POST' });
  },

  async getGmailDraft(planId: string): Promise<{ draft: GmailDraftRecord | null }> {
    return request(`/api/v1/integrations/gmail/drafts/plans/${encodeURIComponent(planId)}`);
  },

  async checkGmailDraft(planId: string): Promise<{ status: GmailDraftCheck }> {
    return request(`/api/v1/integrations/gmail/drafts/plans/${encodeURIComponent(planId)}/check`, { method: 'POST' });
  },

  async reviewGmailDraft(planId: string, recipient: string): Promise<GmailDraftReview> {
    return request(`/api/v1/integrations/gmail/drafts/plans/${encodeURIComponent(planId)}/review`,
      { method: 'POST', body: JSON.stringify({ recipient }) });
  },

  async createGmailDraft(planId: string, recipient: string, digest: string): Promise<GmailDraftRecord> {
    return request(`/api/v1/integrations/gmail/drafts/plans/${encodeURIComponent(planId)}/create`,
      { method: 'POST', body: JSON.stringify({ recipient, message_sha256: digest, confirm_create: true }) });
  },

  // AI & Headroom
  async getProviderVault(): Promise<{ available: boolean }> {
    return request('/api/v1/ai/providers/vault');
  },

  async saveProviderVault(data: { provider: CheckableAiProvider; api_key?: string; remove_key?: boolean; base_url?: string; model?: string }): Promise<{ saved: boolean }> {
    return request('/api/v1/ai/providers/vault', { method: 'PUT', body: JSON.stringify(data) });
  },

  async checkOllamaInference(): Promise<{ status: 'VERIFIED'; model: string }> {
    return request('/api/v1/ai/providers/ollama/inference-check', { method: 'POST', body: JSON.stringify({ confirm: true }) });
  },

  async getAiStatus(): Promise<AiStatus> {
    return request<AiStatus>('/api/v1/ai/status');
  },

  async getSearchIndexStatus(): Promise<{ vector_count: number; job_vector_count: number }> {
    return request('/api/v1/ai/vector/status');
  },

  async rebuildSearchIndex(): Promise<{ status: 'REBUILT'; indexed_facts: number; indexed_jobs: number }> {
    return request('/api/v1/ai/vector/rebuild', { method: 'POST' });
  },

  async askAi(question: string): Promise<AiAnswer> {
    return request('/api/v1/ai/answer-question', {
      method: 'POST',
      body: JSON.stringify({ question }),
    });
  },

  // Settings
  async getSettings(): Promise<UserSettings> {
    return request<UserSettings>('/api/v1/settings');
  },

  async updateSettings(settings: Partial<UserSettings>): Promise<UserSettings> {
    return request<UserSettings>('/api/v1/settings', {
      method: 'PUT',
      body: JSON.stringify(settings),
    });
  },

  // Portability
  async exportData(): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>('/api/v1/data/export', {
      method: 'POST',
    });
  },

  async previewImport(bundle: Record<string, unknown>): Promise<ImportPreviewResponse> {
    return request<ImportPreviewResponse>('/api/v1/data/import/preview', {
      method: 'POST',
      body: JSON.stringify(bundle),
    });
  },

  async commitImport(data: {
    bundle: Record<string, unknown>;
    preview_token: string;
    overwrite_existing?: boolean;
  }): Promise<{ status: string; restored_counts?: Record<string, number> }> {
    return request('/api/v1/data/import/commit', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  // System Diagnostics & Background Tasks
  async getActivity(limit = 20): Promise<ActivityEvent[]> {
    return request<ActivityEvent[]>(`/api/v1/system/activity?limit=${limit}`);
  },

  async getSystemStatus(): Promise<SystemStatus> {
    return request<SystemStatus>('/api/v1/system/status');
  },

  async getCampaign(validateCandidateId?: string): Promise<CampaignStatus> {
    const params = new URLSearchParams({ limit: '100' });
    if (validateCandidateId) params.set('validate_candidate_id', validateCandidateId);
    return request(`/api/v1/campaign?${params}`, { cache: 'no-store', referrerPolicy: 'same-origin' });
  },

  async updateCampaign(revision: number, settings: Partial<Pick<CampaignSettings, 'enabled' | 'scheduled' | 'candidate_limit' | 'paused' | 'schedule_hour'>>): Promise<CampaignSettings> {
    return request('/api/v1/campaign', {
      method: 'PATCH', body: JSON.stringify({ expected_revision: revision, ...settings }),
    });
  },

  async startCampaign(): Promise<{ task_id: string; created: boolean }> {
    return request('/api/v1/campaign/runs', { method: 'POST' });
  },

  async getCampaignDraft(candidateId: string): Promise<CampaignDraft> {
    return request(`/api/v1/campaign/candidates/${encodeURIComponent(candidateId)}/draft`, { referrerPolicy: 'same-origin' });
  },

  async getDeliveryConnections(): Promise<DeliveryConnection[]> {
    const result = await request<{ items: DeliveryConnection[] }>('/api/v1/integrations/connections', {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
    return result.items;
  },

  async updateDeliveryConnection(connection: DeliveryConnection, enabled: boolean): Promise<DeliveryConnection> {
    return request(`/api/v1/integrations/connections/${encodeURIComponent(connection.provider)}`, {
      method: 'PUT', cache: 'no-store',
      body: JSON.stringify({ enabled, confirm: true, expected_revision: connection.revision }),
    });
  },

  async getGmailConnection(): Promise<GmailConnectionStatus> {
    return request('/api/v1/integrations/gmail/status', { cache: 'no-store', referrerPolicy: 'same-origin' });
  },

  async beginGmailConnection(): Promise<{ authorization_url: string }> {
    return request('/api/v1/integrations/gmail/connect', { method: 'POST', cache: 'no-store' });
  },

  async revokeGmailConnection(): Promise<GmailConnectionStatus> {
    return request('/api/v1/integrations/gmail/revoke', { method: 'POST', cache: 'no-store' });
  },

  async reviewGmailApplication(planId: string, recipient: string): Promise<GmailReview> {
    return request(`/api/v1/integrations/gmail/plans/${encodeURIComponent(planId)}/review`, {
      method: 'POST', body: JSON.stringify({ recipient }),
    });
  },

  async sendGmailApplication(planId: string, preview: GmailReview): Promise<GmailDelivery> {
    return request(`/api/v1/integrations/gmail/plans/${encodeURIComponent(planId)}/send`, {
      method: 'POST',
      body: JSON.stringify({ recipient: preview.recipient, message_sha256: preview.message_sha256, confirm_send: true }),
    });
  },

  async getGmailDelivery(planId: string): Promise<{ delivery: GmailDelivery | null }> {
    return request(`/api/v1/integrations/gmail/plans/${encodeURIComponent(planId)}/delivery`, {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
  },

  async getLeverDelivery(planId: string): Promise<LeverDeliveryView> {
    return request(`/api/v1/integrations/lever/plans/${encodeURIComponent(planId)}/delivery`, {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
  },

  async reviewLeverApplication(planId: string): Promise<LeverReview> {
    return request(`/api/v1/integrations/lever/plans/${encodeURIComponent(planId)}/review`, {
      method: 'POST', cache: 'no-store',
    });
  },

  async getBrowserDelivery(planId: string): Promise<{
    configured: boolean; delivery: BrowserDelivery | null; question_reviews?: import('../types').BrowserQuestionReview[];
  }> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/delivery`, {
      cache: 'no-store', referrerPolicy: 'same-origin',
    });
  },

  async reviewBrowserApplication(planId: string): Promise<BrowserReview> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/review`, { method: 'POST', cache: 'no-store' });
  },

  async reviewChromeAssistance(planId: string, includeApprovedAnswers = false): Promise<import('../types').ChromeFormPreview> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/review?mode=chrome`, {
      method: 'POST', cache: 'no-store', body: JSON.stringify({
        confirm_disclosure: true, include_approved_answers: includeApprovedAnswers,
      }),
    });
  },

  async saveChromeFormProgress(planId: string, fingerprint: string, action: import('../types').ChromeFormAction,
    checkpoint?: { question: string; form_sha256: string }): Promise<void> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/chrome-progress`, {
      method: 'POST', cache: 'no-store', body: JSON.stringify({ packet_fingerprint: fingerprint, action, ...checkpoint }),
    });
  },

  async saveBrowserQuestion(planId: string, data: Pick<import('../types').BrowserQuestionReview, 'channel' | 'form_sha256' | 'revision'> &
    { answer: string }): Promise<import('../types').BrowserQuestionReview> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/question-review`, {
      method: 'PUT', cache: 'no-store', body: JSON.stringify(data),
    });
  },

  async sendBrowserApplication(planId: string, token: string): Promise<BrowserDelivery> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/send`, {
      method: 'POST', cache: 'no-store', body: JSON.stringify({ confirm_send: true, review_token: token, background: true }),
    });
  },

  async getBrowserSitePermission(planId: string): Promise<import('../types').BrowserSitePermission> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/site-permission`, { cache: 'no-store' });
  },

  async updateBrowserSitePermission(
    planId: string, action: 'INSPECT' | 'SUBMIT' | 'REVOKE', minutes: number,
  ): Promise<import('../types').BrowserSitePermission> {
    return request(`/api/v1/integrations/browser/plans/${encodeURIComponent(planId)}/site-permission`, {
      method: 'PUT', cache: 'no-store', body: JSON.stringify({ action, minutes, confirm: true }),
    });
  },

  async sendLeverApplication(planId: string, submissionSha256: string): Promise<LeverDelivery> {
    return request(`/api/v1/integrations/lever/plans/${encodeURIComponent(planId)}/send`, {
      method: 'POST', cache: 'no-store',
      body: JSON.stringify({ submission_sha256: submissionSha256, confirm_send: true }),
    });
  },

  async pauseWorker(): Promise<{ status: string }> {
    return request<{ status: string }>('/api/v1/system/worker/pause', {
      method: 'POST',
    });
  },

  async resumeWorker(): Promise<{ status: string }> {
    return request<{ status: string }>('/api/v1/system/worker/resume', {
      method: 'POST',
    });
  },

  async getTasks(params?: { status?: string; limit?: number }): Promise<BackgroundTask[]> {
    const q = new URLSearchParams();
    if (params?.status) q.append('status', params.status);
    if (params?.limit) q.append('limit', String(params.limit));
    const qs = q.toString();
    const { tasks } = await request<{ tasks: BackgroundTask[] }>(`/api/v1/system/tasks${qs ? `?${qs}` : ''}`);
    if (!Array.isArray(tasks)) throw new Error('Invalid background task response.');
    return tasks;
  },

  async retryTask(taskId: string): Promise<{ status: string }> {
    return request<{ status: string }>(`/api/v1/system/tasks/${encodeURIComponent(taskId)}/retry`, {
      method: 'POST',
    });
  },

  async cancelTask(taskId: string): Promise<{ status: string }> {
    return request<{ status: string }>(`/api/v1/system/tasks/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST',
    });
  },

  // AI Multi-Provider & Spend Approval
  async getAiProviders(): Promise<AiProviderInfo[]> {
    return request<AiProviderInfo[]>('/api/v1/ai/providers');
  },

  async checkAiProvider(provider: CheckableAiProvider): Promise<{ provider: CheckableAiProvider; connection_status: AiConnectionStatus }> {
    return request('/api/v1/ai/providers/check', {
      method: 'POST',
      body: JSON.stringify({ provider, confirm_connection_check: true }),
    });
  },

  async approveAiSpend(data: {
    task: string;
    provider: string;
    estimated_cost_usd: number;
  }): Promise<AiSpendApprovalResponse> {
    return request<AiSpendApprovalResponse>('/api/v1/ai/approve-spend', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  // Interview Simulator (FR-43)
  async getInterviewQuestions(params?: {
    role?: string;
    job_id?: string;
    category?: 'technical' | 'behavioral' | 'situational';
    count?: number;
  }): Promise<{ questions: InterviewQuestion[]; role: string; category?: string; job_id?: string; job_title?: string }> {
    return request('/api/v1/interview/questions', {
      method: 'POST',
      body: JSON.stringify(params || {}),
    });
  },

  async evaluateInterviewAnswer(data: {
    question_id: string;
    question_text: string;
    category: string;
    candidate_answer: string;
    role?: string;
    job_id?: string;
    duration_seconds?: number;
  }): Promise<InterviewEvaluationResult> {
    return request<InterviewEvaluationResult>('/api/v1/interview/evaluate', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  async getInterviewAttempts(): Promise<PracticeSessionRecord[]> {
    return request('/api/v1/interview/attempts', { cache: 'no-store' });
  },

  // Manual Application Handoff (FR-40 / FR-41)
  async getApplicationHandoff(applicationId: string): Promise<ManualHandoffPacket> {
    return request<ManualHandoffPacket>(`/api/v1/applications/${encodeURIComponent(applicationId)}/handoff`);
  },

  async confirmSubmission(
    applicationId: string,
    data?: {
      resume_markdown?: string;
      cover_letter_markdown?: string;
      applied_at?: string;
      notes?: string;
      expected_version?: number;
      handoff_plan_id?: string;
      record_without_materials?: boolean;
    }
  ): Promise<TrackedApplication> {
    return request<TrackedApplication>(`/api/v1/applications/${encodeURIComponent(applicationId)}/confirm-submission`, {
      method: 'POST',
      body: JSON.stringify(data || {}),
    });
  },

  async reconcileDelivery(applicationId: string, data: {
    attempt_id: string;
    expected_version: number;
    applied_at: string;
    notes?: string;
  }): Promise<TrackedApplicationDetail> {
    return request(`/api/v1/applications/${encodeURIComponent(applicationId)}/delivery/reconcile`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  // Sources Discovery & Sync
  async syncSource(sourceName: string, subscriptionId: string): Promise<SourceSyncResult> {
    return request(`/api/v1/sources/${encodeURIComponent(sourceName)}/sync`, {
      method: 'POST',
      body: JSON.stringify({ subscription_id: subscriptionId }),
    });
  },

  async updateSource(
    sourceName: string,
    data: {
      is_enabled?: boolean;
      capability_status?: string;
      rate_limit_requests_per_minute?: number;
      terms_reviewed_at?: string;
      terms_review_reference?: string;
    }
  ): Promise<SourceConnectorConfig> {
    return request(`/api/v1/sources/${encodeURIComponent(sourceName)}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  async getPublicBoardCatalogue(): Promise<PublicBoard[]> {
    return request('/api/v1/sources/board-catalog');
  },

  async importPublicPosting(url: string): Promise<JobPosting> {
    const result = await request<{
      posting: JobListItem;
      snapshot: Pick<JobListItem, 'title' | 'location' | 'workplace_type' | 'canonical_url'> & { description_plain: string | null };
      assessment: NonNullable<JobListItem['assessment']>;
    }>('/api/v1/sources/posting-link', { method: 'POST', body: JSON.stringify({ url }) });
    const { title, location, workplace_type, canonical_url, description_plain } = result.snapshot;
    return normalizePosting({
      ...result.posting, title, location, workplace_type, canonical_url,
      description_text: description_plain ?? '', assessment: result.assessment,
    });
  },

  async getSourceSubscriptions(sourceName: string): Promise<SourceSubscription[]> {
    return request(`/api/v1/sources/${encodeURIComponent(sourceName)}/subscriptions`);
  },

  async createSourceSubscription(sourceName: string, employerHandle: string, displayName?: string): Promise<SourceSubscription> {
    return request(`/api/v1/sources/${encodeURIComponent(sourceName)}/subscriptions`, {
      method: 'POST',
      body: JSON.stringify({ employer_handle: employerHandle, display_name: displayName }),
    });
  },

  async updateSourceSubscription(sourceName: string, id: string, isEnabled: boolean): Promise<SourceSubscription> {
    return request(`/api/v1/sources/${encodeURIComponent(sourceName)}/subscriptions/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ is_enabled: isEnabled }),
    });
  },
};
