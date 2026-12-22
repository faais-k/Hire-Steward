"""Wire models for discovered and manually entered job postings."""

from typing import Any, Literal

from pydantic import BaseModel

from backend.app.domain.job_matching import MatchScoreBreakdown
from backend.app.domain.provider_capabilities import CapabilityView, JobIdentityView


class JobMatchSummary(BaseModel):
    fit_tier: str
    overall_score: float | None
    confidence_level: str
    required_coverage: float | None
    preferred_coverage: float | None
    gaps_count: int
    uncertainties_count: int


class PostingIdentity(BaseModel):
    id: str
    posting_id: str
    employer_handle: str
    source_name: str
    source_type: str
    source_verification_status: str
    lifecycle_status: str
    is_synthetic_fixture: bool
    is_user_entered: bool


class JobIntakeResponse(PostingIdentity):
    status: str
    title: str
    location: str | None
    workplace_type: str | None
    canonical_url: str | None
    created_at: str
    assessment: JobMatchSummary


class ObservedPosting(PostingIdentity):
    employer_name: str | None = None
    first_observed_at: str
    last_observed_at: str
    targeting_status: str | None = None
    targeting_reason: str | None = None


class SearchScores(BaseModel):
    rrf_score: float
    bm25_score: float
    dense_score: float | None
    skill_overlap_ratio: float | None


class Opportunity(ObservedPosting):
    title: str
    location: str | None
    workplace_type: str | None
    career_stage: Literal["early", "experienced", "unspecified"] = "unspecified"
    published_at: str | None
    publication_date_status: str
    is_reference_url_only: bool
    assessment: JobMatchSummary
    search_scores: SearchScores | None = None


class OpportunityList(BaseModel):
    items: list[Opportunity]
    total: int
    limit: int
    offset: int
    candidate_evidence_count: int
    is_synthetic_fixture: bool
    demo_fixtures_available: bool


class PostingDetail(ObservedPosting):
    version: int


class SnapshotDetail(BaseModel):
    id: str
    title: str
    location: str | None
    commitment: str | None
    team: str | None
    department: str | None
    level: str | None
    workplace_type: str | None
    published_at: str | None
    publication_date_status: str
    canonical_url: str | None
    apply_url: str | None
    is_reference_url_only: bool
    description_plain: str
    lists_json: list[dict[str, Any]]
    additional_plain: str | None
    lever_submission_fingerprint: str | None = None
    captured_at: str


class MatchDetail(BaseModel):
    id: str
    scoring_version: str
    fit_tier: str
    overall_score: float | None
    scores: MatchScoreBreakdown
    confidence_level: str
    confidence_reasons: list[str]
    required_evaluations: list[dict[str, Any]]
    preferred_evaluations: list[dict[str, Any]]
    structural_evaluations: list[dict[str, Any]]
    qualification_gaps: list[str]
    uncertainties: list[str]
    overall_explanation: str
    heuristic_notice: str
    assessed_at: str


class PublishedApplicationContact(BaseModel):
    address: str
    source_url: str
    observed_at: str


class PossibleRepost(BaseModel):
    posting_id: str
    source_name: str
    description_similarity: float


class OpportunityDetail(BaseModel):
    posting: PostingDetail
    snapshot: SnapshotDetail
    assessment: MatchDetail
    application_contact: PublishedApplicationContact | None = None
    candidate_application_url: str | None = None
    job_identity: JobIdentityView | None
    possible_reposts: list[PossibleRepost]
    capabilities: list[CapabilityView]


class FixtureSeedResult(BaseModel):
    status: str
    postings_seeded: int
    source: str
    message: str
