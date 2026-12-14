import React, { useState, useEffect, useRef } from 'react';
import { api, ApiError, type JobDetail } from '../api/client';
import type { AiSpendApprovalResponse, CampaignDraft, HostedRankingProvider, JobPosting, TrackedApplication } from '../types';
import { ManualHandoffModal } from '../components/ManualHandoffModal';
import { PostingChannelDetails } from '../components/PostingChannelDetails';
import { EmployerQuestionsPanel } from '../components/EmployerQuestionsPanel';

const hostedProviders = {
  groq: { name: 'Groq', policy: 'https://console.groq.com/docs/your-data' },
  gemini: { name: 'Gemini', policy: 'https://ai.google.dev/gemini-api/terms' },
  openai: { name: 'OpenAI', policy: 'https://platform.openai.com/docs/guides/your-data' },
  anthropic: { name: 'Anthropic', policy: 'https://platform.claude.com/docs/en/build-with-claude/zero-data-retention' },
};

interface PreparationViewProps {
  jobs: JobPosting[];
  selectedJobId: string | null;
  onSelectJob: (jobId: string) => void;
  applications?: TrackedApplication[];
  campaignDraft?: CampaignDraft;
  onCampaignDraftHandled?: () => void;
  candidateMode?: boolean;
  onPlanSaved?: () => void;
}

interface ReadinessReport {
  id: string;
  ready_for_submission: boolean;
  blocking_issues: string[];
  warnings: string[];
  checks: Array<{ name: string; passed: boolean; severity: string; details: string }>;
}

export interface ActionError {
  action: 'tailor' | 'plan' | 'review' | 'approve' | 'simulate' | 'recruiter' | 'readiness' | 'export';
  category: 'API_UNAVAILABLE' | 'VALIDATION_FAILURE' | 'INSUFFICIENT_EVIDENCE' | 'POLICY_BLOCKED' | 'SERVER_ERROR';
  title: string;
  message: string;
  retryFn: (() => void) | null;
}

export type WorkflowStage =
  | 'DRAFT'
  | 'PLAN_CREATED'
  | 'REVIEWED'
  | 'REVIEW_REQUIRED'
  | 'APPROVED'
  | 'SIMULATION_SUCCESS'
  | 'SIMULATION_FAILED';

export function parseActionError(
  err: unknown,
  action: ActionError['action'],
  retryFn: (() => void) | null
): ActionError {
  let status = 0;
  let detail = '';

  if (err instanceof ApiError) {
    status = err.status;
    detail = err.message || '';
  } else if (err && typeof err === 'object') {
    if ('status' in err) {
      status = Number((err as { status: unknown }).status) || 0;
    }
    if ('message' in err) {
      detail = String((err as { message: unknown }).message || '');
    }
  } else if (err instanceof Error) {
    detail = err.message;
  } else {
    detail = String(err);
  }

  let category: ActionError['category'] = 'SERVER_ERROR';
  let title = 'Request Failed';

  const lower = detail.toLowerCase();
  if (detail.startsWith('COMPENSATION_PROVENANCE') || detail === 'COMPENSATION_EVIDENCE_AMBIGUOUS') {
    category = 'POLICY_BLOCKED';
    title = 'Verified compensation required';
    detail = 'Approval requires a current, unambiguous salary range from a permitted source.';
  } else if (detail === 'PLAN_CHANGED' || detail === 'JOB_POSTING_CONTENT_DRIFT') {
    title = 'Frozen packet changed';
    detail = 'Create a new packet from the current posting and review it again.';
  } else if (detail === 'USER_REVIEW_REQUIRED' || detail === 'FACT_VERIFICATION_INVALID') {
    category = 'INSUFFICIENT_EVIDENCE';
    title = 'Current review required';
    detail = 'Check the cited facts in Evidence Library and review the frozen packet again.';
  } else if (detail === 'AI_LOCAL_PROVIDER_UNAVAILABLE') {
    title = 'Ollama is unavailable';
    detail = 'Start the configured local Ollama model or choose deterministic drafting in Settings.';
  } else if (detail === 'AI_INVALID_EVIDENCE_SELECTION') {
    title = 'Ollama could not select evidence';
    detail = 'Retry generation or choose deterministic drafting in Settings.';
  } else if (detail === 'AI_EVIDENCE_CHANGED' || detail === 'DRAFT_EVIDENCE_INVALID') {
    title = 'Evidence changed';
    detail = 'Save a copy of any edits, then generate the draft again using current evidence.';
  } else if (detail === 'CAMPAIGN_DRAFT_STALE') {
    title = 'Autopilot draft needs a fresh review';
    detail = 'The posting or supporting evidence changed. Save any edits and generate a new draft.';
  } else if (detail === 'PDF_MATERIAL_UNSUPPORTED_GLYPH') {
    title = 'PDF font cannot render the reviewed text';
    detail = 'Choose Word to preserve the original characters in this material.';
  } else if (detail === 'AI_VERIFIED_EVIDENCE_REQUIRED') {
    category = 'INSUFFICIENT_EVIDENCE';
    title = 'Insufficient Candidate Evidence';
    detail = 'Verify relevant facts linked to active documents in Evidence, then generate the draft again.';
  } else if (status === 0 || lower.includes('failed to fetch') || lower.includes('networkerror') || lower.includes('connection refused')) {
    category = 'API_UNAVAILABLE';
    title = 'Backend Service Unavailable';
    detail = 'Unable to reach the local Hire-Steward backend at http://127.0.0.1:8000/. Verify the server process is active.';
  } else if (status === 422 || status === 400) {
    if (
      detail.includes('POLICY_BLOCKED') ||
      detail.includes('SIMULATION_DISABLED') ||
      detail.includes('COOLDOWN') ||
      detail.includes('COMPENSATION') ||
      detail.includes('hard floor') ||
      detail.includes('unpaid')
    ) {
      category = 'POLICY_BLOCKED';
      title = 'Submission Policy Gate Blocked';
    } else if (
      lower.includes('evidence') ||
      lower.includes('insufficient') ||
      detail.includes('SNAPSHOT_NOT_FOUND') ||
      detail.includes('UNVERIFIED')
    ) {
      category = 'INSUFFICIENT_EVIDENCE';
      title = 'Insufficient Candidate Evidence';
    } else {
      category = 'VALIDATION_FAILURE';
      title = 'Validation Failure';
    }
  } else if (status === 404) {
    category = 'VALIDATION_FAILURE';
    title = 'Target Resource Not Found';
    detail = detail || 'The selected job posting or submission plan was not found in the workspace database.';
  } else if (status >= 500) {
    category = 'SERVER_ERROR';
    title = `Server Error (HTTP ${status})`;
  }

  return {
    action,
    category,
    title,
    message: detail,
    retryFn,
  };
}

export const PreparationView: React.FC<PreparationViewProps> = ({
  jobs,
  selectedJobId,
  onSelectJob,
  applications,
  campaignDraft,
  onCampaignDraftHandled,
  candidateMode = false,
  onPlanSaved,
}) => {
  const [currentJobId, setCurrentJobId] = useState<string>(selectedJobId || (jobs[0]?.id || ''));
  const [resumeText, setResumeText] = useState<string>('');
  const [coverText, setCoverText] = useState<string>('');
  const [draftEvidenceToken, setDraftEvidenceToken] = useState<string>();
  const [campaignCandidateId, setCampaignCandidateId] = useState<string>();
  const [claims, setClaims] = useState<Array<{ claim: string; fact_id?: string; source_excerpt?: string }>>([]);
  const [simulationReceipt, setSimulationReceipt] = useState<string>('');
  const [createdPlanId, setCreatedPlanId] = useState<string>('');
  const [planHash, setPlanHash] = useState<string>('');
  const [workflowStage, setWorkflowStage] = useState<WorkflowStage>('DRAFT');
  const [isGenerating, setIsGenerating] = useState(false);
  const [hostedConsents, setHostedConsents] = useState<Partial<Record<HostedRankingProvider, string>>>({});
  const [hostedProvider, setHostedProvider] = useState<HostedRankingProvider>('groq');
  const hostedConsentVersion = hostedConsents[hostedProvider];
  const hostedName = hostedProviders[hostedProvider].name;
  const [hostedQuote, setHostedQuote] = useState<AiSpendApprovalResponse>();
  const [isReviewingHostedQuote, setIsReviewingHostedQuote] = useState(false);
  const [isPlanning, setIsPlanning] = useState(false);
  const [reopenedPacket, setReopenedPacket] = useState(false);
  const [isApproving, setIsApproving] = useState(false);
  const [isReviewing, setIsReviewing] = useState(false);
  const [isExportingMaterial, setIsExportingMaterial] = useState(false);
  const [materialFormat, setMaterialFormat] = useState<'docx' | 'pdf' | 'tex'>('docx');
  const [frozenAnswers, setFrozenAnswers] = useState<Array<{ question: string; answer: string; category: string }>>([]);
  const jobRevision = useRef(0);
  const packetBusy = isPlanning || isReviewing || isApproving;
  const [isSimulating, setIsSimulating] = useState(false);

  // Manual Handoff State
  const [isHandoffModalOpen, setIsHandoffModalOpen] = useState(false);
  const [targetHandoffAppId, setTargetHandoffAppId] = useState<string | null>(null);
  const [isOpeningHandoff, setIsOpeningHandoff] = useState(false);
  const handoffOpenerRef = useRef<HTMLButtonElement>(null);

  // Recruiter Outreach State
  const [recruiterSubject, setRecruiterSubject] = useState<string>('');
  const [recruiterBody, setRecruiterBody] = useState<string>('');
  const [isGeneratingRecruiter, setIsGeneratingRecruiter] = useState(false);
  const [copiedRecruiter, setCopiedRecruiter] = useState(false);
  const [applicationContact, setApplicationContact] = useState<JobDetail['application_contact']>();
  const [contactLookupFailed, setContactLookupFailed] = useState(false);

  // Readiness State
  const [readinessReport, setReadinessReport] = useState<ReadinessReport | null>(null);
  const [isLoadingReadiness, setIsLoadingReadiness] = useState(false);

  // Fail-Closed Feedback States
  const [currentError, setCurrentError] = useState<ActionError | null>(null);
  const [successNotice, setSuccessNotice] = useState<string>('');

  const changeOpportunity = (jobId: string) => {
    if (jobId === currentJobId) return;
    jobRevision.current += 1;
    setCurrentJobId(jobId);
    setReopenedPacket(false);
    setHostedQuote(undefined);
    setDraftEvidenceToken(undefined);
    setCampaignCandidateId(undefined);
    setResumeText('');
    setCoverText('');
    setClaims([]);
    setReadinessReport(null);
    setCurrentError(null);
    setSuccessNotice('');
    setWorkflowStage('DRAFT');
    setCreatedPlanId('');
    setPlanHash('');
    setFrozenAnswers([]);
    setSimulationReceipt('');
    setRecruiterSubject('');
    setRecruiterBody('');
    setApplicationContact(undefined);
    setCopiedRecruiter(false);
    setContactLookupFailed(false);
  };

  useEffect(() => {
    if (selectedJobId) changeOpportunity(selectedJobId);
    else if (!currentJobId && jobs.length > 0) changeOpportunity(jobs[0].id);
  }, [selectedJobId, jobs]);

  useEffect(() => {
    let active = true;
    void api.getAiStatus().then(status => {
      if (active && status.hosted_drafting_available) {
        const consents = status.hosted_provider_consents ?? { groq: status.hosted_draft_consent_version };
        setHostedConsents(consents);
        const firstProvider = (Object.keys(hostedProviders) as HostedRankingProvider[]).find(provider => consents[provider]);
        if (firstProvider) setHostedProvider(firstProvider);
      }
    }).catch(() => { /* Local preparation remains available. */ });
    return () => { active = false; };
  }, []);

  const handleMaterialChange = (type: 'resume' | 'cover', value: string) => {
    if (type === 'resume') {
      setResumeText(value);
    } else {
      setCoverText(value);
    }
    if (workflowStage !== 'DRAFT' || createdPlanId) {
      setWorkflowStage('DRAFT');
      setCreatedPlanId('');
      setPlanHash('');
      setFrozenAnswers([]);
      setSimulationReceipt('');
      setCurrentError(null);
      setSuccessNotice('Materials modified: previous plan and approval invalidated. Create a new plan to review and approve.');
    }
  };

  const loadCampaignDraft = () => {
    if (!campaignDraft || isGenerating || packetBusy) return;
    changeOpportunity(campaignDraft.posting_id);
    setReopenedPacket(false);
    onSelectJob(campaignDraft.posting_id);
    setResumeText(campaignDraft.resume_markdown);
    setCoverText(campaignDraft.cover_letter_markdown);
    setCampaignCandidateId(campaignDraft.candidate_id);
    setDraftEvidenceToken(undefined);
    setClaims([]);
    const frozen = campaignDraft.frozen_packet;
    setCreatedPlanId(frozen?.plan_id ?? '');
    setPlanHash(frozen?.packet_hash ?? '');
    setWorkflowStage(frozen?.review_state === 'USER_REVIEWED' ? 'REVIEWED' : frozen ? 'PLAN_CREATED' : 'DRAFT');
    setFrozenAnswers([]);
    setSimulationReceipt('');
    setCurrentError(null);
    setSuccessNotice(frozen?.review_state === 'USER_REVIEWED'
      ? 'The packet review was recorded. Authorize the reviewed packet separately to proceed.'
      : frozen ? 'Autopilot froze these materials. Review the exact packet before recording review.'
      : 'Autopilot materials loaded. Review both documents before creating a plan.');
    onCampaignDraftHandled?.();
  };

  const reviewHostedRequest = async () => {
    if (!currentJobId || !hostedConsentVersion) return;
    const revision = jobRevision.current;
    setIsReviewingHostedQuote(true);
    setCurrentError(null);
    try {
      const quote = hostedProvider === 'groq' ? await api.approveHostedDraft(currentJobId, hostedConsentVersion)
        : await api.approveHostedDraft(currentJobId, hostedConsentVersion, hostedProvider);
      if (revision !== jobRevision.current) return;
      if (!quote.approved || !quote.reservation_token || typeof quote.estimated_cost_usd !== 'number') {
        throw new ApiError(409, 'Spend approval could not be reserved. Check AI & Usage.');
      }
      setHostedQuote(quote);
    } catch (err) {
      if (revision === jobRevision.current) setCurrentError(parseActionError(err, 'tailor', null));
    } finally {
      setIsReviewingHostedQuote(false);
    }
  };

  const handleGenerate = async (hostedToken?: string) => {
    if (!currentJobId) return;
    const revision = jobRevision.current;
    const retryLocalDraft = hostedToken ? null : () => { void handleGenerate(); };
    setHostedQuote(undefined);
    setIsGenerating(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = hostedToken
        ? await (hostedProvider === 'groq' ? api.generateTailoredDraft(currentJobId, hostedToken)
          : api.generateTailoredDraft(currentJobId, hostedToken, hostedProvider))
        : await api.generateTailoredDraft(currentJobId);
      if (revision !== jobRevision.current) return;
      if (res.has_sufficient_evidence === false) {
        setCurrentError(parseActionError(
          new ApiError(422, 'Insufficient evidence for this draft. Add or verify relevant candidate facts.'),
          'tailor',
          retryLocalDraft,
        ));
        return;
      }
      setReopenedPacket(false);
      setResumeText(res.tailored_resume || '');
      setCoverText(res.tailored_cover_letter || '');
      setDraftEvidenceToken(res.draft_evidence_token);
      setCampaignCandidateId(undefined);
      setClaims(res.grounded_claims || []);
      setWorkflowStage('DRAFT');
      setCreatedPlanId('');
      setPlanHash('');
      setSimulationReceipt('');
      if (res.generation_mode === 'HOSTED_NATIVE_PUBLIC_RANKING') {
        setSuccessNotice(`${hostedName} used native tools to rank public job requirements. Hire-Steward generated both drafts locally from verified evidence.`);
      } else if (res.generation_mode === 'GROQ_PUBLIC_RANKING' || res.generation_mode === 'HOSTED_PUBLIC_RANKING') {
        setSuccessNotice(`${hostedName} ranked public job requirements. Hire-Steward generated the draft locally from verified evidence. Review both documents before approval.`);
      } else if (res.generation_mode === 'OLLAMA_NATIVE_TOOLS') {
        setSuccessNotice('Ollama searched verified evidence and ranked the requirements for this draft. Review both documents before approval.');
      } else if (res.generation_mode === 'OLLAMA') {
        setSuccessNotice('Ollama selected verified evidence for this draft. Review both documents before approval.');
      } else if (res.unreviewed_claims?.length) {
        setSuccessNotice('Draft prepared. Review the unverified claims before approval.');
      } else {
        setSuccessNotice('Draft prepared from candidate evidence. Review both documents before approval.');
      }
    } catch (err) {
      if (revision !== jobRevision.current) return;
      // Form data is preserved; error is surfaced explicitly without fabricating content
      setCurrentError(parseActionError(err, 'tailor', retryLocalDraft));
    } finally {
      setIsGenerating(false);
    }
  };

  const downloadReviewedMaterial = async (kind: 'resume' | 'cover_letter') => {
    if (!createdPlanId) return;
    const revision = jobRevision.current;
    setIsExportingMaterial(true);
    setCurrentError(null);
    try {
      const blob = await api.getReviewedMaterial(createdPlanId, kind, materialFormat);
      if (revision !== jobRevision.current) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${kind === 'resume' ? 'resume' : 'cover-letter'}.${materialFormat}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      if (revision === jobRevision.current) setCurrentError(parseActionError(err, 'export', null));
    } finally {
      setIsExportingMaterial(false);
    }
  };

  const reopenSavedPacket = async () => {
    if (!currentJobId || packetBusy) return;
    const revision = jobRevision.current;
    setIsPlanning(true);
    setCurrentError(null);
    try {
      const packet = await api.getSavedPacket(currentJobId);
      if (revision !== jobRevision.current) return;
      setReopenedPacket(true);
      setCreatedPlanId(packet.plan_id);
      setPlanHash(packet.plan_hash);
      setResumeText(packet.resume_markdown);
      setCoverText(packet.cover_letter_markdown);
      setFrozenAnswers(packet.answers);
      setClaims([]);
      setSimulationReceipt('');
      setWorkflowStage(packet.reviewed ? 'REVIEWED' : 'PLAN_CREATED');
      setSuccessNotice('Saved packet opened. Generate a new draft if you need to edit the materials.');
    } catch (err) {
      if (revision === jobRevision.current) {
        setCurrentError(err instanceof ApiError && err.status === 404
          ? { action: 'review', category: 'VALIDATION_FAILURE', title: 'No saved packet', message: 'Generate and save the application materials first.', retryFn: null }
          : parseActionError(err, 'review', reopenSavedPacket));
      }
    } finally {
      setIsPlanning(false);
    }
  };

  const handleCreatePlan = async () => {
    if (!currentJobId || reopenedPacket) return;
    const revision = jobRevision.current;
    setIsPlanning(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = await api.createSubmissionPlan({
        job_posting_id: currentJobId,
        resume_text: resumeText,
        cover_letter_text: coverText,
        ...(draftEvidenceToken ? { draft_evidence_token: draftEvidenceToken } : {}),
        ...(campaignCandidateId ? { campaign_candidate_id: campaignCandidateId } : {}),
      });
      if (revision !== jobRevision.current) return;
      setCreatedPlanId(res.plan_id);
      setPlanHash(res.plan_hash);
      setResumeText(res.resume_markdown ?? resumeText);
      setCoverText(res.cover_letter_markdown ?? coverText);
      setFrozenAnswers(res.answers ?? []);
      setWorkflowStage('PLAN_CREATED');
      setSimulationReceipt(
        `Frozen Submission Plan Created (Unapproved)\n` +
        `Plan ID: ${res.plan_id}\n` +
        `Packet SHA-256: ${res.plan_hash}\n` +
        `Compensation Gate: ${res.is_compensation_eligible ? 'ELIGIBLE' : 'INELIGIBLE'}\n` +
        `Cooldown Gate: ${res.is_cooldown_clear ? 'CLEAR' : 'BLOCKED'}\n` +
        `Approval Status: REVIEW_REQUIRED (Explicit candidate approval required before simulation)`
      );
      setSuccessNotice('Review the frozen materials and answers before requesting approval.');
      onPlanSaved?.();
    } catch (err) {
      if (revision !== jobRevision.current) return;
      // Never fabricate plan IDs or hashes on failure
      setCreatedPlanId('');
      setPlanHash('');
      setFrozenAnswers([]);
      setSimulationReceipt('');
      setWorkflowStage('DRAFT');
      setCurrentError(parseActionError(err, 'plan', handleCreatePlan));
    } finally {
      setIsPlanning(false);
    }
  };

  const handleReview = async () => {
    if (!createdPlanId || !planHash) return;
    const revision = jobRevision.current;
    setIsReviewing(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const response = await api.reviewSubmissionPlan(createdPlanId, planHash);
      if (revision !== jobRevision.current) return;
      if (response.review_state !== 'USER_REVIEWED' || response.approval_state !== 'REVIEW_REQUIRED') {
        throw new ApiError(502, 'The review response did not confirm that review was recorded.');
      }
      setPlanHash(response.packet_hash);
      setWorkflowStage('REVIEWED');
      setSuccessNotice('Review recorded. Authorize the reviewed packet separately to proceed.');
    } catch (err) {
      if (revision !== jobRevision.current) return;
      setCurrentError(parseActionError(err, 'review', handleReview));
    } finally {
      setIsReviewing(false);
    }
  };

  const handleApprove = async () => {
    if (!createdPlanId) return;
    const revision = jobRevision.current;
    setIsApproving(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = await api.approveSubmissionPlan(createdPlanId);
      if (revision !== jobRevision.current) return;
      if (res.plan_id !== createdPlanId || res.review_state !== 'USER_REVIEWED' || res.approval_state !== 'APPROVED') {
        throw new ApiError(502, 'The approval response did not authorize this packet.');
      }
      setWorkflowStage('APPROVED');
      setSimulationReceipt(
        `Plan Approved by Candidate\n` +
        `Plan ID: ${res.plan_id}\n` +
        `Review State: ${res.review_state}\n` +
        `Approval State: ${res.approval_state}\n` +
        `Packet SHA-256: ${res.packet_hash}\n` +
        `Reviewed At: ${res.reviewed_at}\n` +
        `Status: Candidate approval recorded.`
      );
      setSuccessNotice('Submission plan and frozen materials explicitly approved by candidate.');
    } catch (err) {
      if (revision !== jobRevision.current) return;
      const reviewRequired = err instanceof ApiError
        && ['USER_REVIEW_REQUIRED', 'FACT_VERIFICATION_INVALID'].includes(err.message);
      setWorkflowStage(reviewRequired ? 'PLAN_CREATED' : 'REVIEWED');
      setCurrentError(parseActionError(err, 'approve', handleApprove));
    } finally {
      setIsApproving(false);
    }
  };

  const handleSimulate = async () => {
    if (!currentJobId) return;
    if (workflowStage !== 'APPROVED') {
      setWorkflowStage('REVIEW_REQUIRED');
      setCurrentError({
        action: 'simulate',
        category: 'POLICY_BLOCKED',
        title: 'Simulation Blocked: Approval Required',
        message: 'Explicit candidate approval is required before running simulated ATS dispatch. Review and approve the frozen plan first.',
        retryFn: handleSimulate,
      });
      return;
    }
    const revision = jobRevision.current;
    setIsSimulating(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = await api.simulateSubmission({
        job_posting_id: currentJobId,
        plan_id: createdPlanId || undefined,
      });
      if (revision !== jobRevision.current) return;
      setSimulationReceipt(res.receipt);
      if (res.status === 'SIMULATED_SUCCESS' || res.status === 'COMPLETED' || res.status === 'SUCCESS') {
        setWorkflowStage('SIMULATION_SUCCESS');
        setSuccessNotice(`Dry-run simulation completed: ${res.status}`);
      } else {
        setWorkflowStage('SIMULATION_FAILED');
        setSuccessNotice(`Dry-run simulation recorded: ${res.status}`);
      }
    } catch (err) {
      if (revision !== jobRevision.current) return;
      setWorkflowStage('SIMULATION_FAILED');
      setSimulationReceipt('');
      setCurrentError(parseActionError(err, 'simulate', handleSimulate));
    } finally {
      setIsSimulating(false);
    }
  };

  const handleGenerateRecruiter = async () => {
    if (!currentJobId) return;
    const revision = jobRevision.current;
    setIsGeneratingRecruiter(true);
    setContactLookupFailed(false);
    if (candidateMode) {
      setApplicationContact(undefined);
      void api.getJob(currentJobId).then(detail => {
        if (revision === jobRevision.current) setApplicationContact(detail.application_contact ?? null);
      }).catch(() => {
        if (revision === jobRevision.current) setContactLookupFailed(true);
      });
    }
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = await api.generateRecruiterMessage(currentJobId, 'Professional & Direct');
      if (revision !== jobRevision.current) return;
      setRecruiterSubject(res.subject);
      setRecruiterBody(res.body);
      setSuccessNotice('Personalized recruiter outreach draft generated from verified candidate facts.');
    } catch (err) {
      if (revision !== jobRevision.current) return;
      // Never fabricate generic template text on failure
      setRecruiterSubject('');
      setRecruiterBody('');
      setCurrentError(parseActionError(err, 'recruiter', handleGenerateRecruiter));
    } finally {
      setIsGeneratingRecruiter(false);
    }
  };

  const handleCopyRecruiter = () => {
    const recipient = applicationContact ? `To: ${applicationContact.address}\n` : '';
    const fullText = `${recipient}Subject: ${recruiterSubject}\n\n${recruiterBody}`;
    const revision = jobRevision.current;
    void navigator.clipboard.writeText(fullText).then(() => {
      if (revision !== jobRevision.current) return;
      setCopiedRecruiter(true);
      setTimeout(() => setCopiedRecruiter(false), 2000);
    }).catch(() => {
      if (revision === jobRevision.current) setSuccessNotice('Clipboard unavailable. Select and copy the draft text manually.');
    });
  };

  const handleCheckReadiness = async () => {
    if (!currentJobId) return;
    setIsLoadingReadiness(true);
    setCurrentError(null);
    setSuccessNotice('');
    try {
      const res = await api.getReadiness(currentJobId);
      setReadinessReport(res);
      setSuccessNotice(
        res.ready_for_submission
          ? 'Readiness audit passed: All deterministic safety gates satisfied.'
          : 'Readiness audit complete: Review required before submission.'
      );
    } catch (err) {
      // Never fabricate passing readiness report on failure
      setReadinessReport(null);
      setCurrentError(parseActionError(err, 'readiness', handleCheckReadiness));
    } finally {
      setIsLoadingReadiness(false);
    }
  };

  const handleExportHandoff = async () => {
    if (!currentJobId) return;
    setIsOpeningHandoff(true);
    setCurrentError(null);
    try {
      let appId = applications?.find((a) => a.job_posting_id === currentJobId)?.id;
      if (!appId) {
        // Try to fetch applications from backend if not provided in props
        const allApps = await api.getApplications();
        appId = allApps.find((a) => a.job_posting_id === currentJobId)?.id;
      }
      if (!appId) {
        setCurrentError(parseActionError(
          new ApiError(409, 'Track this opportunity and approve its reviewed packet before opening handoff.'), 'plan',
          handleExportHandoff,
        ));
        return;
      }
      setTargetHandoffAppId(appId);
      setIsHandoffModalOpen(true);
    } catch (err) {
      setCurrentError(parseActionError(err, 'plan', handleExportHandoff));
    } finally {
      setIsOpeningHandoff(false);
    }
  };

  return (
    <main className="view-container" id="preparation-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Application Preparation &amp; Materials Tailoring</h2>
            <div className="state-desc">
              Generate evidence-grounded resume drafts, cover letters, recruiter outreach, and submission audits.
            </div>
          </div>

          <div className="prep-opportunity-picker">
            <label htmlFor="prep-job-select" style={{ fontSize: '13px', fontWeight: 600 }}>
              Opportunity:
            </label>
            <select
              id="prep-job-select"
              className="form-input"
              value={currentJobId}
              onChange={(e) => {
                changeOpportunity(e.target.value);
                onSelectJob(e.target.value);
              }}
            >
              <option value="">Select an opportunity...</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title} — {j.employer_name}
                </option>
              ))}
            </select>
          </div>
        </div>

        {currentJobId && <PostingChannelDetails key={`channels:${currentJobId}`} postingId={currentJobId} />}

        {/* Workflow Stage Bar */}
        <div
          id="prep-workflow-status"
          style={{
            marginTop: '12px',
            padding: '10px 14px',
            borderRadius: '6px',
            background: 'var(--jp-surface-2)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            fontSize: '13px',
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
            <span style={{ fontWeight: 600 }}>Workflow Stage:</span>
            <span
              id="prep-stage-badge"
              className={`badge ${
                workflowStage === 'APPROVED' || workflowStage === 'SIMULATION_SUCCESS'
                  ? 'badge-success'
                  : workflowStage === 'SIMULATION_FAILED'
                  ? 'badge-danger'
                  : workflowStage === 'REVIEW_REQUIRED'
                  ? 'badge-warning'
                  : workflowStage === 'PLAN_CREATED'
                  ? 'badge-info'
                  : 'badge-secondary'
              }`}
            >
              {workflowStage}
            </span>
            {workflowStage === 'PLAN_CREATED' && (
              <span className="badge badge-warning" id="prep-review-required-tag">REVIEW_REQUIRED</span>
            )}
            {workflowStage === 'APPROVED' && (
              <span style={{ color: 'var(--jp-text-muted)', fontSize: '12px' }}>
                (Explicit candidate approval active)
              </span>
            )}
          </div>
          {createdPlanId && (
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>
              Plan ID: <code style={{ fontSize: '11px' }}>{createdPlanId.slice(0, 8)}...</code>
              {planHash && (
                <> | Packet SHA: <code style={{ fontSize: '11px' }}>{planHash.slice(0, 10)}...</code></>
              )}
            </div>
          )}
        </div>

        {campaignDraft && <section aria-label="Autopilot draft" style={{ marginTop: '16px' }}>
          <p className="state-desc">Autopilot materials are ready to load. Loading them replaces the text in these editors.</p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
            <button type="button" className="btn-secondary" disabled={isGenerating || packetBusy} onClick={loadCampaignDraft}>
              {campaignDraft.frozen_packet ? 'Load frozen Autopilot packet' : 'Load Autopilot draft'}
            </button>
            <button type="button" className="btn-secondary" onClick={onCampaignDraftHandled}>Keep current editors</button>
          </div>
        </section>}

        {/* Action Controls */}
        <div style={{ marginTop: '16px', display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
          <button
            type="button"
            id="prep-generate-btn"
            className="btn-primary"
            onClick={() => { void handleGenerate(); }}
            disabled={!currentJobId || isGenerating || isReviewingHostedQuote || packetBusy}
          >
            {isGenerating ? 'Generating Drafts...' : '1. Generate Tailored Draft'}
          </button>

          <button
            type="button"
            id="prep-create-plan-btn"
            className="btn-secondary"
            onClick={handleCreatePlan}
            disabled={!resumeText || !coverText || isGenerating || packetBusy || reopenedPacket}
          >
            {isPlanning ? 'Saving Plan...' : '2. Save to Pipeline Plan'}
          </button>

          {candidateMode && <button type="button" className="btn-secondary"
            disabled={!currentJobId || packetBusy || isGenerating || Boolean(resumeText || coverText)}
            onClick={() => { void reopenSavedPacket(); }}>Open saved packet</button>}

          <button
            type="button"
            id="prep-review-btn"
            className="btn-secondary"
            onClick={handleReview}
            disabled={!createdPlanId || workflowStage !== 'PLAN_CREATED' || isReviewing}
          >
            {isReviewing ? 'Recording review…' : 'Record Packet Review'}
          </button>

          <button
            type="button"
            id="prep-approve-btn"
            className={`btn-secondary ${workflowStage === 'APPROVED' ? 'btn-success' : ''}`}
            onClick={handleApprove}
            disabled={!createdPlanId || workflowStage !== 'REVIEWED' || isApproving}
            title="Record packet review before authorizing"
          >
            {isApproving ? 'Approving...' : workflowStage === 'APPROVED' ? '✓ Plan Approved' : 'Approve Reviewed Packet'}
          </button>
          {candidateMode && workflowStage === 'REVIEWED' &&
            <p className="state-desc">An active standing Lever authorization can queue delivery when you approve a matching campaign packet.</p>}

          <button
            type="button"
            id="prep-simulate-btn"
            className="btn-secondary"
            onClick={handleSimulate}
            disabled={workflowStage !== 'APPROVED' || isSimulating}
            title={workflowStage !== 'APPROVED' ? 'Simulation disabled: Candidate must explicitly approve frozen plan first' : 'Run safe loopback dry-run'}
          >
            {isSimulating ? 'Simulating...' : '4. Simulate Submission (Dry-Run)'}
          </button>

          <button
            type="button"
            id="prep-recruiter-btn"
            className="btn-secondary"
            onClick={handleGenerateRecruiter}
            disabled={!currentJobId || isGeneratingRecruiter}
          >
            {isGeneratingRecruiter ? 'Drafting...' : '5. Draft Recruiter Message'}
          </button>

          <button
            type="button"
            id="prep-readiness-btn"
            className="btn-secondary"
            onClick={handleCheckReadiness}
            disabled={!currentJobId || isLoadingReadiness}
          >
            {isLoadingReadiness ? 'Auditing...' : '6. Audit Submission Readiness'}
          </button>

          <button
            type="button"
            id="prep-export-handoff-btn"
            ref={handoffOpenerRef}
            className="btn-secondary"
            onClick={handleExportHandoff}
            disabled={!currentJobId || isOpeningHandoff}
            title="Export full manual submission kit with safety gates"
          >
            {isOpeningHandoff ? 'Opening handoff…' : 'Open manual handoff'}
          </button>
        </div>

        {createdPlanId && ['REVIEWED', 'APPROVED', 'SIMULATION_SUCCESS'].includes(workflowStage) && (
          <div style={{ marginTop: '16px', display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center' }}>
            <label htmlFor="prep-export-format">Download format</label>
            <select className="form-input" id="prep-export-format" style={{ width: 'auto' }} value={materialFormat}
              onChange={event => {
                const selected = event.target.value;
                if (selected === 'pdf' || selected === 'docx' || selected === 'tex') setMaterialFormat(selected);
              }}>
              <option value="docx">Word (.docx)</option>
              <option value="pdf">PDF (.pdf)</option>
              <option value="tex">LaTeX source (.tex)</option>
            </select>
            <button type="button" className="btn-secondary" disabled={isExportingMaterial || packetBusy}
              onClick={() => { void downloadReviewedMaterial('resume'); }}>Download reviewed resume</button>
            <button type="button" className="btn-secondary" disabled={isExportingMaterial || packetBusy}
              onClick={() => { void downloadReviewedMaterial('cover_letter'); }}>Download reviewed cover letter</button>
          </div>
        )}

        {jobs.find(job => job.id === currentJobId)?.source_name === 'greenhouse' && (
          <EmployerQuestionsPanel key={`questions:${currentJobId}`} postingId={currentJobId} />
        )}

        {hostedConsentVersion && currentJobId && (
          <section aria-labelledby="prep-hosted-heading" style={{ marginTop: '16px' }}>
            <h3 id="prep-hosted-heading">Optional {hostedName} ranking</h3>
            <label htmlFor="public-ranking-provider">Ranking provider</label>
            <select id="public-ranking-provider" className="form-input" value={hostedProvider}
              disabled={isGenerating || isReviewingHostedQuote} onChange={event => {
                setHostedProvider(event.target.value as HostedRankingProvider);
                setHostedQuote(undefined);
              }}>
              {(Object.keys(hostedProviders) as HostedRankingProvider[]).filter(provider => hostedConsents[provider]).map(provider =>
                <option value={provider} key={provider}>{hostedProviders[provider].name}</option>)}
            </select>
            <p className="state-desc">
              {hostedName} receives public role and qualification keywords, requirement categories and numbered positions.
              Your profile, evidence and drafts stay on this device. Review the{' '}
              <a href={hostedProviders[hostedProvider].policy} target="_blank" rel="noopener noreferrer">provider data policy</a>.
            </p>
            {hostedQuote ? (
              <div>
                <p role="status">Estimated cost limit ${hostedQuote.estimated_cost_usd?.toFixed(6)} USD for {hostedConsents[hostedProvider] === 'hosted-native-public-v1'
                  ? 'up to three native ranking requests.' : 'one request.'}</p>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                  <button type="button" className="btn-secondary" disabled={isGenerating || packetBusy}
                    onClick={() => { void handleGenerate(hostedQuote.reservation_token); }}>
                    {hostedConsents[hostedProvider] === 'hosted-native-public-v1' ? `Run ${hostedName} native ranking` : `Send one ${hostedName} request`}
                  </button>
                  <button type="button" className="btn-secondary" onClick={() => setHostedQuote(undefined)}>Cancel {hostedName} request</button>
                </div>
              </div>
            ) : (
              <button type="button" className="btn-secondary" disabled={isGenerating || packetBusy || isReviewingHostedQuote}
                onClick={() => { void reviewHostedRequest(); }}>
                {isReviewingHostedQuote ? 'Checking estimated cost…' : `Review ${hostedName} request`}
              </button>
            )}
          </section>
        )}

        {/* Fail-Closed Action Error Alert */}
        {currentError && (
          <div
            role="alert"
            id="prep-error-banner"
            style={{
              marginTop: '16px',
              padding: '14px',
              borderRadius: '6px',
              background: '#fef2f2',
              border: '1px solid #f87171',
              color: '#991b1b',
              fontSize: '13px',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span className={`badge ${currentError.category === 'POLICY_BLOCKED' ? 'badge-danger' : 'badge-warning'}`}>
                  {currentError.category}
                </span>
                <strong style={{ fontSize: '14px' }}>{currentError.title}</strong>
              </div>
              <div style={{ display: 'flex', gap: '8px' }}>
                {currentError.retryFn && <button
                  type="button"
                  id="prep-retry-btn"
                  className="btn-secondary"
                  onClick={currentError.retryFn}
                  style={{ fontSize: '12px', padding: '4px 10px' }}
                >
                  Retry Action
                </button>}
                <button
                  type="button"
                  id="prep-dismiss-error-btn"
                  onClick={() => setCurrentError(null)}
                  style={{
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    color: '#991b1b',
                    fontWeight: 700,
                  }}
                >
                  ✕
                </button>
              </div>
            </div>
            <div style={{ marginTop: '8px', lineHeight: 1.5 }}>
              {currentError.message}
            </div>
          </div>
        )}

        {/* Success Notice Banner */}
        {successNotice && (
          <div
            id="prep-success-banner"
            style={{
              marginTop: '16px',
              padding: '12px 14px',
              borderRadius: '6px',
              background: '#f0fdf4',
              border: '1px solid #86efac',
              color: '#166534',
              fontSize: '13px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            }}
          >
            <span>✓ {successNotice}</span>
            <button
              type="button"
              onClick={() => setSuccessNotice('')}
              style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#166534', fontWeight: 700 }}
            >
              ✕
            </button>
          </div>
        )}

        {/* Submission & Simulation Receipt */}
        {simulationReceipt && (
          <div style={{ marginTop: '16px' }}>
            <h4 style={{ fontSize: '13px', marginBottom: '4px' }}>Submission &amp; Dry-Run Receipt:</h4>
            <pre
              id="prep-simulation-receipt"
              style={{
                background: '#f8fafc',
                border: '1px solid var(--jp-border)',
                padding: '12px',
                borderRadius: '6px',
                fontSize: '12px',
                whiteSpace: 'pre-wrap',
                overflowWrap: 'anywhere',
                fontFamily: 'monospace',
              }}
            >
              {simulationReceipt}
            </pre>
          </div>
        )}
      </div>

      {/* Recruiter Outreach Card */}
      {(recruiterSubject || recruiterBody || applicationContact !== undefined || contactLookupFailed) && (
        <div className="section-card" id="prep-recruiter-card" style={{ marginTop: '20px' }}>
          <div className="section-header">
            <div>
              <h3 className="section-title">Personalized Recruiter Outreach Message</h3>
              <div className="state-desc">Evidence-grounded message for hiring team outreach.</div>
            </div>
            <button
              type="button"
              id="prep-copy-recruiter-btn"
              className="btn-secondary"
              onClick={handleCopyRecruiter}
              disabled={!recruiterSubject && !recruiterBody}
              style={{ fontSize: '12px', padding: '6px 12px' }}
            >
              {copiedRecruiter ? '✓ Copied to Clipboard' : 'Copy Message'}
            </button>
          </div>

          {candidateMode && (
            <div className="recruiting-address">
              {applicationContact ? <p>Published application address <strong>{applicationContact.address}</strong>{' '}
                <a href={applicationContact.source_url} target="_blank" rel="noopener noreferrer">View the posting</a>{' '}
                <small>Observed {new Date(applicationContact.observed_at).toLocaleDateString()}</small></p>
                : <p>{contactLookupFailed ? 'Could not verify an application contact. Try again or use the official posting.'
                  : applicationContact === null ? 'No verified application contact found. Use the official application page.'
                    : 'Checking the posting for an application address…'}</p>}
              <p className="state-desc">Review and copy this draft for personal use. This action keeps the draft in your workspace.</p>
            </div>
          )}
          <div style={{ marginTop: '12px' }}>
            <label htmlFor="prep-recruiter-subject" style={{ fontSize: '12px', fontWeight: 600, display: 'block', marginBottom: '4px' }}>
              Subject Line:
            </label>
            <input
              id="prep-recruiter-subject"
              type="text"
              className="form-input"
              value={recruiterSubject}
              onChange={(e) => setRecruiterSubject(e.target.value)}
              style={{ marginBottom: '12px' }}
            />
            <label htmlFor="prep-recruiter-body" style={{ fontSize: '12px', fontWeight: 600, display: 'block', marginBottom: '4px' }}>
              Message Body:
            </label>
            <textarea
              id="prep-recruiter-body"
              className="form-input form-textarea"
              rows={8}
              value={recruiterBody}
              onChange={(e) => setRecruiterBody(e.target.value)}
            />
          </div>
        </div>
      )}

      {/* Submission Readiness Audit Card */}
      {readinessReport && (
        <div className="section-card" id="prep-readiness-card" style={{ marginTop: '20px' }}>
          <div className="section-header">
            <div>
              <h3 className="section-title">Submission Readiness Policy Audit</h3>
              <div className="state-desc">Deterministic pre-flight verification against safety invariants.</div>
            </div>
            <span
              id="prep-readiness-badge"
              className={`badge ${readinessReport.ready_for_submission ? 'badge-success' : 'badge-warning'}`}
            >
              {readinessReport.ready_for_submission ? 'READY FOR SUBMISSION' : 'REQUIRES REVIEW'}
            </span>
          </div>

          {readinessReport.blocking_issues.length > 0 && (
            <div id="prep-blocking-issues" style={{ marginTop: '12px', padding: '10px', background: '#fef2f2', border: '1px solid #f87171', borderRadius: '6px', color: '#991b1b', fontSize: '13px' }}>
              <strong>Blocking Issues:</strong>
              <ul style={{ margin: '4px 0 0 16px', padding: 0 }}>
                {readinessReport.blocking_issues.map((b, i) => (
                  <li key={i}>{b}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="table-scroll" role="region" aria-label="Submission policy checks" tabIndex={0} style={{ marginTop: '16px' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--jp-border)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 4px' }}>Policy Check</th>
                  <th style={{ padding: '8px 4px' }}>Status</th>
                  <th style={{ padding: '8px 4px' }}>Severity</th>
                  <th style={{ padding: '8px 4px' }}>Details</th>
                </tr>
              </thead>
              <tbody>
                {readinessReport.checks.map((chk, i) => (
                  <tr key={i} style={{ borderBottom: '1px solid #f1f5f9' }}>
                    <td style={{ padding: '8px 4px', fontWeight: 500 }}>{chk.name}</td>
                    <td style={{ padding: '8px 4px' }}>
                      <span className={`badge ${chk.passed ? 'badge-success' : 'badge-danger'}`}>
                        {chk.passed ? 'PASS' : 'FAIL'}
                      </span>
                    </td>
                    <td style={{ padding: '8px 4px', color: chk.severity === 'BLOCKING' ? '#dc2626' : 'inherit' }}>
                      {chk.severity}
                    </td>
                    <td style={{ padding: '8px 4px', color: 'var(--jp-text-muted)' }}>{chk.details}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {createdPlanId && frozenAnswers.length > 0 && (
        <section className="section-card" aria-label="Frozen answers">
          <h3 className="section-title">Frozen answers</h3>
          <dl>
            {frozenAnswers.map(({ question, answer, category }) => (
              <React.Fragment key={question}>
                <dt>{question} <span className="badge badge-secondary">{category}</span></dt>
                <dd>{answer}</dd>
              </React.Fragment>
            ))}
          </dl>
        </section>
      )}

      {/* Editor Grid */}
      <div className="prep-materials-grid">
        <div className="section-card">
          <div className="section-header">
            <div>
              <h3 className="section-title">Tailored Resume Markdown</h3>
              <div className="state-desc">Reviewed application resume.</div>
            </div>
          </div>
          <textarea
            id="prep-resume-editor"
            className="form-input form-textarea"
            rows={16}
            value={resumeText}
            readOnly={packetBusy || reopenedPacket}
            onChange={(e) => handleMaterialChange('resume', e.target.value)}
            placeholder="Click '1. Generate Tailored Draft' or paste your customized resume here..."
          />
        </div>

        <div className="section-card">
          <div className="section-header">
            <div>
              <h3 className="section-title">Tailored Cover Letter Markdown</h3>
              <div className="state-desc">Evidence-aligned cover letter.</div>
            </div>
          </div>
          <textarea
            id="prep-cover-editor"
            className="form-input form-textarea"
            rows={16}
            value={coverText}
            readOnly={packetBusy || reopenedPacket}
            onChange={(e) => handleMaterialChange('cover', e.target.value)}
            placeholder="Click '1. Generate Tailored Draft' or draft your cover letter here..."
          />
        </div>
      </div>

      {/* Claims Grounding Ledger */}
      <div className="section-card" style={{ marginTop: '20px' }}>
        <div className="section-header">
          <div>
            <h3 className="section-title">Grounding Ledger &amp; Fact Verification</h3>
            <div className="state-desc">Review each claim, its verification state, and its linked source passages.</div>
          </div>
        </div>
        <div id="prep-claims-list">
          {claims.length === 0 ? (
            <div style={{ color: 'var(--jp-text-muted)', fontSize: '13px' }}>
              No claims evaluated yet. Click '1. Generate Tailored Draft' to see factual citations.
            </div>
          ) : (
            <ul style={{ paddingLeft: '20px' }}>
              {claims.map((c, i) => (
                <li key={i} style={{ marginBottom: '8px', fontSize: '13px' }}>
                  <strong>{c.claim}</strong>
                  {c.source_excerpt && (
                    <div style={{ color: 'var(--jp-text-muted)', fontSize: '12px' }}>
                      Anchor: {c.source_excerpt}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {targetHandoffAppId && (
        <ManualHandoffModal
          applicationId={targetHandoffAppId}
          isOpen={isHandoffModalOpen && Boolean(targetHandoffAppId)}
          onClose={() => setIsHandoffModalOpen(false)}
          openerRef={handoffOpenerRef}
        />
      )}
    </main>
  );
};
