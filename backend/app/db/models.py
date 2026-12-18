from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import (
    text,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base


class CompensationPreference(Base):
    __tablename__ = "compensation_preferences"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_compensation_preferences_singleton"),
        CheckConstraint("amount >= 0", name="ck_compensation_preferences_amount_nonnegative"),
        CheckConstraint("currency = 'INR'", name="ck_compensation_preferences_currency_inr"),
        CheckConstraint("period = 'YEAR'", name="ck_compensation_preferences_period_year"),
        CheckConstraint("version >= 1", name="ck_compensation_preferences_version_positive"),
        CheckConstraint(
            "(remote_compensation_floor_inr_monthly IS NULL AND onsite_hybrid_compensation_floor_inr_monthly IS NULL) "
            "OR (remote_compensation_floor_inr_monthly IS NOT NULL AND onsite_hybrid_compensation_floor_inr_monthly IS NOT NULL "
            "AND remote_compensation_floor_inr_monthly BETWEEN 0 AND 833333333333333.33 "
            "AND onsite_hybrid_compensation_floor_inr_monthly BETWEEN 0 AND 833333333333333.33)",
            name="ck_comp_preferences_workplace_floors",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    period: Mapped[str] = mapped_column(String(8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    remote_compensation_floor_inr_monthly: Mapped[Decimal | None] = mapped_column(Numeric(17, 2))
    onsite_hybrid_compensation_floor_inr_monthly: Mapped[Decimal | None] = mapped_column(Numeric(17, 2))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CompensationPreferenceAudit(Base):
    __tablename__ = "compensation_preference_audits"
    __table_args__ = (
        CheckConstraint("previous_amount >= 0", name="ck_comp_pref_audit_previous_nonnegative"),
        CheckConstraint("new_amount >= 0", name="ck_comp_pref_audit_new_nonnegative"),
        CheckConstraint("currency = 'INR'", name="ck_comp_pref_audit_currency_inr"),
        CheckConstraint("period = 'YEAR'", name="ck_comp_pref_audit_period_year"),
        CheckConstraint("settings_version >= 2", name="ck_comp_pref_audit_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preference_id: Mapped[int] = mapped_column(
        ForeignKey("compensation_preferences.id", ondelete="RESTRICT"), nullable=False
    )
    previous_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    new_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    period: Mapped[str] = mapped_column(String(8), nullable=False)
    settings_version: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CompensationAssessment(Base):
    __tablename__ = "compensation_assessments"
    __table_args__ = (
        CheckConstraint("threshold_amount >= 0", name="ck_comp_assess_threshold_nonnegative"),
        CheckConstraint("source_amount IS NULL OR source_amount >= 0", name="ck_comp_assess_source_amount_nonnegative"),
        CheckConstraint("source_minimum IS NULL OR source_minimum >= 0", name="ck_comp_assess_source_min_nonnegative"),
        CheckConstraint("source_maximum IS NULL OR source_maximum >= 0", name="ck_comp_assess_source_max_nonnegative"),
        CheckConstraint("normalized_minimum_annual IS NULL OR normalized_minimum_annual >= 0", name="ck_comp_assess_normal_min_nonnegative"),
        CheckConstraint("normalized_maximum_annual IS NULL OR normalized_maximum_annual >= 0", name="ck_comp_assess_normal_max_nonnegative"),
        CheckConstraint(
            "(source_minimum IS NULL AND source_maximum IS NULL) OR "
            "(source_minimum IS NOT NULL AND source_maximum IS NOT NULL AND source_minimum <= source_maximum)",
            name="ck_comp_assess_source_range_ordered",
        ),
        CheckConstraint(
            "source_amount IS NULL OR (source_minimum IS NULL AND source_maximum IS NULL)",
            name="ck_comp_assess_single_amount_or_range",
        ),
        CheckConstraint("threshold_currency = 'INR'", name="ck_comp_assess_threshold_currency_inr"),
        CheckConstraint("threshold_period = 'YEAR'", name="ck_comp_assess_threshold_period_year"),
        CheckConstraint("threshold_version >= 1", name="ck_comp_assess_threshold_version"),
        CheckConstraint("source_status IN ('PAID', 'UNPAID', 'UNKNOWN')", name="ck_comp_assess_source_status"),
        CheckConstraint(
            "evidence_verification_state IN ('UNVERIFIED', 'VERIFIED')",
            name="ck_comp_assess_evidence_verification_state",
        ),
        CheckConstraint("source_period IN ('YEAR', 'MONTH', 'HOUR', 'DAY', 'CONTRACT', 'UNKNOWN')", name="ck_comp_assess_source_period"),
        CheckConstraint("outcome IN ('BLOCKED', 'MEETS_THRESHOLD', 'REVIEW_REQUIRED')", name="ck_comp_assess_outcome"),
        Index("ix_compensation_assessments_job_created", "job_reference", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_reference: Mapped[str] = mapped_column(String(160), nullable=False)
    reported_status: Mapped[str] = mapped_column(
        "source_status", String(8), nullable=False
    )
    evidence_verification_state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="UNVERIFIED"
    )
    source_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    source_minimum: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    source_maximum: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    source_currency: Mapped[str | None] = mapped_column(String(3))
    source_period: Mapped[str] = mapped_column(String(8), nullable=False)
    source_recurring: Mapped[bool | None] = mapped_column(nullable=True)
    evidence_reference: Mapped[str | None] = mapped_column(String(256))
    threshold_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    threshold_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    threshold_period: Mapped[str] = mapped_column(String(8), nullable=False)
    threshold_version: Mapped[int] = mapped_column(Integer, nullable=False)
    normalized_minimum_annual: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    normalized_maximum_annual: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    conversion_basis: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    explanation: Mapped[Text] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CandidateDocumentBlob(Base):
    __tablename__ = "candidate_document_blobs"
    __table_args__ = (
        PrimaryKeyConstraint("content_hash", name="pk_candidate_document_blobs"),
        UniqueConstraint("storage_key", name="uq_candidate_document_blobs_storage_key"),
        CheckConstraint("length(content_hash) = 64", name="ck_candidate_blob_hash_length"),
        CheckConstraint("byte_size > 0", name="ck_candidate_blob_size_positive"),
        CheckConstraint("length(media_type) > 0", name="ck_candidate_blob_media_type"),
    )

    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    storage_key: Mapped[str] = mapped_column(String(96), nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CandidateEvidenceStorageUsage(Base):
    __tablename__ = "candidate_evidence_storage_usage"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_evidence_storage_usage"),
        CheckConstraint("id = 1", name="ck_candidate_usage_singleton"),
        CheckConstraint("committed_bytes >= 0", name="ck_candidate_usage_committed_nonnegative"),
        CheckConstraint("reserved_bytes >= 0", name="ck_candidate_usage_reserved_nonnegative"),
        CheckConstraint("version >= 1", name="ck_candidate_usage_version_positive"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    committed_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CandidateEvidenceStorageReservation(Base):
    __tablename__ = "candidate_evidence_storage_reservations"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_evidence_storage_reservations"),
        UniqueConstraint("temp_key", name="uq_candidate_evidence_storage_reservations_temp_key"),
        CheckConstraint("reserved_bytes > 0", name="ck_candidate_reservation_size_positive"),
        CheckConstraint(
            "state IN ('STAGING', 'READY_TO_PLACE', 'PLACED')",
            name="ck_candidate_reservation_state",
        ),
        CheckConstraint(
            "actual_size IS NULL OR actual_size > 0",
            name="ck_candidate_reservation_actual_size_positive",
        ),
        CheckConstraint(
            "(state = 'STAGING' AND content_hash IS NULL AND final_key IS NULL AND actual_size IS NULL) OR "
            "(state IN ('READY_TO_PLACE', 'PLACED') AND content_hash IS NOT NULL "
            "AND final_key IS NOT NULL AND actual_size IS NOT NULL)",
            name="ck_candidate_reservation_state_fields",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    temp_key: Mapped[str] = mapped_column(String(96), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    final_key: Mapped[str | None] = mapped_column(String(96))
    actual_size: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CandidateDocument(Base):
    __tablename__ = "candidate_documents"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_documents"),
        CheckConstraint("state IN ('ACTIVE', 'RETIRED')", name="ck_candidate_document_state"),
        Index("ix_candidate_documents_state_created", "state", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CandidateDocumentVersion(Base):
    __tablename__ = "candidate_document_versions"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_document_versions"),
        CheckConstraint("version_number > 0", name="ck_candidate_document_version_positive"),
        CheckConstraint(
            "extraction_status IN ('NOT_REQUESTED', 'EXTRACTED', 'FAILED', 'OCR_REQUIRED', 'ENCRYPTED')",
            name="ck_candidate_document_version_extraction_status",
        ),
        ForeignKeyConstraint(
            ["document_id"], ["candidate_documents.id"],
            ondelete="RESTRICT", name="fk_candidate_version_document",
        ),
        ForeignKeyConstraint(
            ["blob_hash"], ["candidate_document_blobs.content_hash"],
            ondelete="RESTRICT", name="fk_candidate_version_blob",
        ),
        ForeignKeyConstraint(
            ["text_artifact_hash"], ["candidate_document_blobs.content_hash"],
            ondelete="RESTRICT", name="fk_candidate_version_text_artifact",
        ),
        UniqueConstraint("document_id", "version_number", name="uq_candidate_document_version_number"),
        UniqueConstraint("document_id", "blob_hash", name="uq_candidate_document_version_blob"),
        Index("ix_candidate_document_versions_document_ingested", "document_id", "ingested_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(String(36), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    blob_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    text_artifact_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(128), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    extraction_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="NOT_REQUESTED")
    extraction_error_code: Mapped[str | None] = mapped_column(String(64))
    extractor_version: Mapped[str | None] = mapped_column(String(64))


class CandidateFact(Base):
    __tablename__ = "candidate_facts"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_facts"),
        CheckConstraint(
            "fact_type IN ('SKILL', 'EDUCATION', 'EMPLOYMENT', 'PROJECT', 'CERTIFICATION')",
            name="ck_candidate_fact_type",
        ),
        CheckConstraint(
            "verification_state IN ('UNREVIEWED', 'DOCUMENT_SUPPORTED', 'USER_VERIFIED', "
            "'CONFLICTED', 'REJECTED', 'SUPERSEDED')",
            name="ck_candidate_fact_verification_state",
        ),
        ForeignKeyConstraint(
            ["supersedes_fact_id"], ["candidate_facts.id"],
            ondelete="RESTRICT", name="fk_candidate_fact_supersedes",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fact_type: Mapped[str] = mapped_column(String(24), nullable=False)
    value_json: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    value_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_state: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="UNREVIEWED"
    )
    supersedes_fact_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CandidateFactEvidence(Base):
    __tablename__ = "candidate_fact_evidence"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_fact_evidence"),
        CheckConstraint("byte_start >= 0", name="ck_candidate_fact_evidence_start_nonnegative"),
        CheckConstraint("byte_end > byte_start", name="ck_candidate_fact_evidence_range"),
        ForeignKeyConstraint(
            ["fact_id"], ["candidate_facts.id"],
            ondelete="RESTRICT", name="fk_candidate_fact_evidence_fact",
        ),
        ForeignKeyConstraint(
            ["document_version_id"], ["candidate_document_versions.id"],
            ondelete="RESTRICT",
            name="fk_candidate_fact_evidence_document_version",
        ),
        UniqueConstraint(
            "fact_id",
            "document_version_id",
            "byte_start",
            "byte_end",
            name="uq_candidate_fact_evidence_span",
        ),
        Index("ix_candidate_fact_evidence_fact", "fact_id"),
        Index("ix_candidate_fact_evidence_version", "document_version_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fact_id: Mapped[str] = mapped_column(String(36), nullable=False)
    document_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    byte_start: Mapped[int] = mapped_column(BigInteger, nullable=False)
    byte_end: Mapped[int] = mapped_column(BigInteger, nullable=False)
    evidence_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    method: Mapped[str] = mapped_column(String(32), nullable=False, server_default="LOCAL_API_REPORTED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        PrimaryKeyConstraint("source_name", name="pk_job_sources"),
        CheckConstraint(
            "capability_status IN ('NEEDS_REVIEW', 'VERIFIED_READ_ONLY', 'MANUAL_ONLY', 'BLOCKED', 'DISABLED_BY_USER')",
            name="ck_job_sources_status",
        ),
        CheckConstraint(
            "(is_enabled = TRUE AND capability_status = 'VERIFIED_READ_ONLY') OR (is_enabled = FALSE)",
            name="ck_job_sources_active_gate",
        ),
        CheckConstraint(
            "rate_limit_requests_per_minute > 0 AND min_poll_interval_seconds >= 60",
            name="ck_job_sources_rate_positive",
        ),
    )

    source_name: Mapped[str] = mapped_column(String(32), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    capability_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="NEEDS_REVIEW"
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=func.false()
    )
    terms_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_review_reference: Mapped[str | None] = mapped_column(String(256))
    rate_limit_requests_per_minute: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="10"
    )
    min_poll_interval_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="43200"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class JobSourceRequestState(Base):
    __tablename__ = "job_source_request_state"
    __table_args__ = (
        CheckConstraint("blocked_until >= 0", name="ck_job_source_request_state_blocked"),
    )

    source_name: Mapped[str] = mapped_column(
        ForeignKey("job_sources.source_name", ondelete="RESTRICT"), primary_key=True,
    )
    request_times: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    blocked_until: Mapped[float] = mapped_column(Float, nullable=False)


class EmployerSubscription(Base):
    __tablename__ = "employer_subscriptions"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_employer_subscriptions"),
        ForeignKeyConstraint(
            ["source_name"], ["job_sources.source_name"],
            ondelete="RESTRICT", name="fk_subscriptions_source",
        ),
        UniqueConstraint("source_name", "employer_handle", name="uq_employer_subscriptions_identity"),
        CheckConstraint(
            "employer_handle ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$' "
            "AND (source_name = 'ashby' OR employer_handle = lower(employer_handle))",
            name="ck_subscriptions_handle_format",
        ),
        CheckConstraint(
            "(lease_token IS NULL AND lease_expires_at IS NULL) OR "
            "(lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)",
            name="ck_subscriptions_lease_pair",
        ),
        Index("ix_subscriptions_pollable", "is_enabled", "source_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_name: Mapped[str] = mapped_column(String(32), nullable=False)
    employer_handle: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(128))
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=func.true()
    )
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiscoveryCheckpoint(Base):
    __tablename__ = "discovery_checkpoints"
    __table_args__ = (
        PrimaryKeyConstraint("subscription_id", name="pk_discovery_checkpoints"),
        ForeignKeyConstraint(
            ["subscription_id"], ["employer_subscriptions.id"],
            ondelete="CASCADE", name="fk_checkpoints_subscription",
        ),
        CheckConstraint("consecutive_failure_count >= 0", name="ck_checkpoints_failures_nonneg"),
        CheckConstraint(
            "(circuit_breaker_tripped = FALSE AND circuit_breaker_reason IS NULL AND circuit_breaker_tripped_at IS NULL) OR "
            "(circuit_breaker_tripped = TRUE AND circuit_breaker_reason IS NOT NULL AND circuit_breaker_tripped_at IS NOT NULL)",
            name="ck_checkpoints_cb_consistency",
        ),
    )

    subscription_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    last_successful_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failure_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    circuit_breaker_tripped: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=func.false()
    )
    circuit_breaker_reason: Mapped[str | None] = mapped_column(String(64))
    circuit_breaker_tripped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_discovery_runs"),
        ForeignKeyConstraint(
            ["subscription_id"], ["employer_subscriptions.id"],
            ondelete="RESTRICT", name="fk_discovery_runs_subscription",
        ),
        UniqueConstraint("id", "subscription_id", name="uq_discovery_runs_id_subscription"),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'SUCCEEDED', 'FAILED', 'INTERRUPTED', 'SKIPPED_CONCURRENT_LEASE')",
            name="ck_discovery_runs_status",
        ),
        CheckConstraint("page_limit >= 1 AND page_limit <= 100", name="ck_discovery_runs_page_limit"),
        CheckConstraint(
            "current_skip >= 0 AND current_page_index >= 0",
            name="ck_discovery_runs_skip_nonneg",
        ),
        CheckConstraint(
            "items_seen_count >= 0 AND items_new_count >= 0 AND items_updated_count >= 0 AND items_duplicate_count >= 0",
            name="ck_discovery_runs_counts_nonneg",
        ),
        CheckConstraint(
            "(status IN ('SUCCEEDED', 'FAILED', 'INTERRUPTED', 'SKIPPED_CONCURRENT_LEASE') AND finished_at IS NOT NULL) OR "
            "(status IN ('PENDING', 'RUNNING') AND finished_at IS NULL)",
            name="ck_discovery_runs_termination",
        ),
        Index("ix_discovery_runs_sub_started", "subscription_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    subscription_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(
        String(28), nullable=False, server_default="PENDING"
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_skip: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    current_page_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    page_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    items_seen_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_new_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_updated_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message_redacted: Mapped[str | None] = mapped_column(Text)


class JobPosting(Base):
    __tablename__ = "job_postings"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_job_postings"),
        ForeignKeyConstraint(
            ["subscription_id"], ["employer_subscriptions.id"],
            ondelete="RESTRICT", name="fk_job_postings_subscription",
        ),
        UniqueConstraint("subscription_id", "posting_id", name="uq_job_postings_identity"),
        UniqueConstraint("id", "subscription_id", name="uq_job_postings_id_subscription"),
        ForeignKeyConstraint(
            ["last_seen_run_id", "subscription_id"],
            ["discovery_runs.id", "discovery_runs.subscription_id"],
            ondelete="RESTRICT",
            name="fk_job_postings_run_composite",
        ),
        CheckConstraint("posting_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$'", name="ck_job_postings_posting_id"),
        CheckConstraint("current_raw_hash ~ '^[0-9a-f]{64}$'", name="ck_job_postings_hash_format"),
        CheckConstraint(
            "lifecycle_status IN ('ACTIVE', 'REMOVED', 'STALE', 'UNKNOWN', 'CLOSED_CONFIRMED')",
            name="ck_job_postings_lifecycle",
        ),
        CheckConstraint("consecutive_misses_count >= 0", name="ck_job_postings_misses_nonneg"),
        CheckConstraint("version >= 1", name="ck_job_postings_version_positive"),
        Index("ix_job_postings_sub_status", "subscription_id", "lifecycle_status"),
        Index("ix_job_postings_last_observed", "last_observed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    subscription_id: Mapped[str] = mapped_column(String(36), nullable=False)
    posting_id: Mapped[str] = mapped_column(String(128), nullable=False)
    current_raw_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="ACTIVE"
    )
    consecutive_misses_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    first_observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    compensation_provenance: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    public_snapshot_observation: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)


class WorkspaceIdentity(Base):
    __tablename__ = "workspace_identity"
    __table_args__ = (CheckConstraint("singleton = 1", name="ck_workspace_identity_singleton"),)

    singleton: Mapped[int] = mapped_column(Integer, primary_key=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)


class CanonicalJob(Base):
    __tablename__ = "canonical_jobs"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_canonical_job_workspace"),
        UniqueConstraint("workspace_id", "provider", "region", "tenant_key", "native_posting_id", name="uq_canonical_job_native"),
        UniqueConstraint("workspace_id", "identity_key", name="uq_canonical_job_key"),
        CheckConstraint(
            "(provider IS NULL AND region IS NULL AND tenant_key IS NULL AND native_posting_id IS NULL "
            "AND identity_key IS NULL AND provenance_hash IS NULL) OR "
            "(provider IS NOT NULL AND region IS NOT NULL AND tenant_key IS NOT NULL AND native_posting_id IS NOT NULL "
            "AND identity_key IS NOT NULL AND provenance_hash IS NOT NULL)", name="ck_canonical_job_identity",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspace_identity.id", ondelete="RESTRICT"))
    provider: Mapped[str | None] = mapped_column(String(32))
    region: Mapped[str | None] = mapped_column(String(16))
    tenant_key: Mapped[str | None] = mapped_column(String(128))
    native_posting_id: Mapped[str | None] = mapped_column(String(128))
    identity_key: Mapped[str | None] = mapped_column(String(64))
    provenance_hash: Mapped[str | None] = mapped_column(String(64))


class JobIdentityAlias(Base):
    __tablename__ = "job_identity_aliases"
    __table_args__ = (
        ForeignKeyConstraint(["canonical_job_id", "workspace_id"], ["canonical_jobs.id", "canonical_jobs.workspace_id"],
                             name="fk_job_alias_workspace", ondelete="RESTRICT"),
        CheckConstraint("state IN ('UNRESOLVED', 'POSSIBLE', 'VERIFIED', 'REJECTED')", name="ck_job_alias_state"),
        CheckConstraint("version >= 1", name="ck_job_alias_version"),
        Index("ix_job_alias_canonical", "workspace_id", "canonical_job_id"),
    )

    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False)
    canonical_job_id: Mapped[str] = mapped_column(String(36), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    possible_key: Mapped[str | None] = mapped_column(String(64))
    witness_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class CapabilityPermission(Base):
    __tablename__ = "capability_permissions"
    __table_args__ = (
        CheckConstraint("operation IN ('DISCOVER_LIST', 'READ_QUESTIONS')", name="ck_capability_read_only"),
        CheckConstraint("channel = 'PUBLIC_API' AND principal = 'LOCAL_OPERATOR' AND method = 'GET'",
                        name="ck_capability_read_authority"),
        CheckConstraint("expires_at >= approved_at AND revision >= 1", name="ck_capability_window"),
        Index("ix_capability_provider", "provider"),
    )

    subscription_id: Mapped[str] = mapped_column(ForeignKey("employer_subscriptions.id", ondelete="CASCADE"), primary_key=True)
    operation: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspace_identity.id", ondelete="RESTRICT"))
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    region: Mapped[str] = mapped_column(String(16), nullable=False)
    tenant_key: Mapped[str] = mapped_column(String(128), nullable=False)
    channel: Mapped[str] = mapped_column(String(24), nullable=False)
    contract_version: Mapped[str] = mapped_column(String(24), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(512), nullable=False)
    method: Mapped[str] = mapped_column(String(8), nullable=False)
    principal: Mapped[str] = mapped_column(String(24), nullable=False)
    review_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")


class InterviewAttempt(Base):
    __tablename__ = "interview_attempts"
    __table_args__ = (
        CheckConstraint("duration_seconds BETWEEN 0 AND 86400", name="ck_interview_duration"),
        Index("ix_interview_attempts_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    question_id: Mapped[str] = mapped_column(String(128), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    role: Mapped[str] = mapped_column(String(128), nullable=False)
    job_posting_id: Mapped[str | None] = mapped_column(
        ForeignKey("job_postings.id", ondelete="SET NULL")
    )
    candidate_answer: Mapped[str] = mapped_column(Text, nullable=False)
    evaluation: Mapped[dict] = mapped_column(JSON, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class JobPostingSnapshot(Base):
    __tablename__ = "job_posting_snapshots"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_job_posting_snapshots"),
        ForeignKeyConstraint(
            ["posting_id", "subscription_id"],
            ["job_postings.id", "job_postings.subscription_id"],
            ondelete="RESTRICT",
            name="fk_snapshots_posting_composite",
        ),
        ForeignKeyConstraint(
            ["run_id", "subscription_id"],
            ["discovery_runs.id", "discovery_runs.subscription_id"],
            ondelete="RESTRICT",
            name="fk_snapshots_run_composite",
        ),
        UniqueConstraint("posting_id", "source_raw_hash", name="uq_snapshots_posting_hash"),
        CheckConstraint("length(trim(title)) > 0", name="ck_snapshots_title_nonempty"),
        CheckConstraint("source_raw_hash ~ '^[0-9a-f]{64}$'", name="ck_snapshots_hash_format"),
        CheckConstraint(
            "publication_date_status IN ('EXACT', 'UNKNOWN', 'INVALID')",
            name="ck_snapshots_pub_status",
        ),
        CheckConstraint(
            "(publication_date_status = 'EXACT' AND published_at IS NOT NULL) OR "
            "(publication_date_status IN ('UNKNOWN', 'INVALID') AND published_at IS NULL)",
            name="ck_snapshots_pub_exact",
        ),
        Index("ix_snapshots_posting_captured", "posting_id", "captured_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    subscription_id: Mapped[str] = mapped_column(String(36), nullable=False)
    posting_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_raw_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    location: Mapped[str | None] = mapped_column(String(256))
    commitment: Mapped[str | None] = mapped_column(String(64))
    team: Mapped[str | None] = mapped_column(String(128))
    department: Mapped[str | None] = mapped_column(String(128))
    level: Mapped[str | None] = mapped_column(String(64))
    workplace_type: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    publication_date_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="UNKNOWN"
    )
    raw_created_at_ms: Mapped[int | None] = mapped_column(BigInteger)
    canonical_url: Mapped[str | None] = mapped_column(String(2048))
    apply_url: Mapped[str | None] = mapped_column(String(2048))
    description_plain: Mapped[str] = mapped_column(Text, nullable=False)
    description_html: Mapped[str | None] = mapped_column(Text)
    lists_json: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, server_default="[]")
    additional_plain: Mapped[str | None] = mapped_column(Text)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TrackedApplication(Base):
    __tablename__ = "tracked_applications"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_tracked_applications"),
        UniqueConstraint("job_posting_id", name="uq_tracked_applications_posting"),
        ForeignKeyConstraint(
            ["job_posting_id"],
            ["job_postings.id"],
            ondelete="RESTRICT",
            name="fk_tracked_applications_posting",
        ),
        CheckConstraint(
            "status IN ('SAVED', 'PREPARING', 'READY_FOR_REVIEW', 'APPLIED', 'INTERVIEWING', 'OFFER_RECEIVED', 'REJECTED', 'WITHDRAWN', 'ARCHIVED')",
            name="ck_tracked_applications_status",
        ),
        CheckConstraint("version >= 1", name="ck_tracked_applications_version_positive"),
        Index("ix_tracked_applications_status", "status"),
        Index("ix_tracked_applications_updated_at", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_posting_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="SAVED")
    notes: Mapped[str | None] = mapped_column(Text)
    follow_up_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_interview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status_change_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    submitted_resume_snapshot: Mapped[str | None] = mapped_column(Text)
    submitted_cover_letter_snapshot: Mapped[str | None] = mapped_column(Text)
    submitted_resume_sha256: Mapped[str | None] = mapped_column(String(64))
    submitted_cover_letter_sha256: Mapped[str | None] = mapped_column(String(64))
    reviewed_resume_markdown: Mapped[str | None] = mapped_column(Text)
    reviewed_cover_letter_markdown: Mapped[str | None] = mapped_column(Text)
    reviewed_resume_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_cover_letter_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_approval_state: Mapped[str] = mapped_column(String(32), nullable=False, default="UNREVIEWED", server_default="UNREVIEWED")
    approved_submission_plan_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ApplicationStatusHistory(Base):
    __tablename__ = "application_status_history"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_application_status_history"),
        ForeignKeyConstraint(
            ["application_id"],
            ["tracked_applications.id"],
            ondelete="CASCADE",
            name="fk_app_status_history_application",
        ),
        CheckConstraint(
            "to_status IN ('SAVED', 'PREPARING', 'READY_FOR_REVIEW', 'APPLIED', 'INTERVIEWING', 'OFFER_RECEIVED', 'REJECTED', 'WITHDRAWN', 'ARCHIVED')",
            name="ck_app_status_history_to_status",
        ),
        CheckConstraint(
            "from_status IS NULL OR from_status IN ('SAVED', 'PREPARING', 'READY_FOR_REVIEW', 'APPLIED', 'INTERVIEWING', 'OFFER_RECEIVED', 'REJECTED', 'WITHDRAWN', 'ARCHIVED')",
            name="ck_app_status_history_from_status",
        ),
        Index("ix_app_status_history_app_id", "application_id"),
        Index("ix_app_status_history_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    application_id: Mapped[str] = mapped_column(String(36), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    transition_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_candidate_profiles"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    headline: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    contact_info: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    education: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    employment: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    projects: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    skills: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    certifications: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    completeness_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class CandidateProfileRevision(Base):
    __tablename__ = "candidate_profile_revisions"

    profile_id: Mapped[str] = mapped_column(
        ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AnswerBankItem(Base):
    __tablename__ = "answer_bank_items"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_answer_bank_items"),
        Index("ix_answer_bank_items_category", "category"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    fact_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reuse_consent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa.text("false"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class UserSettingsModel(Base):
    __tablename__ = "user_settings"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_user_settings"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    target_roles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    target_locations: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    workplace_arrangements: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    sponsorship_requirement: Mapped[str] = mapped_column(String(32), nullable=False, default="not_required")
    same_company_cooldown_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14, server_default="14")
    daily_application_cap: Mapped[int | None] = mapped_column(Integer)
    auto_tailor_resume: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    dry_run_simulation_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ai_provider_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="OFFLINE_MOCK")
    ai_budget_limit_usd: Mapped[float] = mapped_column(Float, nullable=False, default=5.0)
    allow_broadened_roles: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa.text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class AiSpendApproval(Base):
    __tablename__ = "ai_spend_approvals"
    __table_args__ = (
        CheckConstraint("approved_micros >= 0", name="ck_ai_spend_approved_amount"),
        CheckConstraint(
            "reserved_micros IS NULL OR (reserved_micros >= 0 AND reserved_micros <= approved_micros)",
            name="ck_ai_spend_reserved_amount",
        ),
        CheckConstraint(
            "settled_micros IS NULL OR (reserved_micros IS NOT NULL AND settled_micros >= 0)",
            name="ck_ai_spend_settled_amount",
        ),
    )

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    task: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reserved_micros: Mapped[int | None] = mapped_column(BigInteger)
    settled_micros: Mapped[int | None] = mapped_column(BigInteger)


class SubmissionPlanModel(Base):
    __tablename__ = "submission_plans"
    review_evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_submission_plans"),
        ForeignKeyConstraint(
            ["application_id"],
            ["tracked_applications.id"],
            name="fk_submission_plans_application_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["job_posting_id"],
            ["job_postings.id"],
            name="fk_submission_plans_job_posting_id",
            ondelete="RESTRICT",
        ),
        Index("ix_submission_plans_application_created", "application_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), nullable=False)
    job_posting_id: Mapped[str] = mapped_column(String(36), nullable=False)
    employer_handle: Mapped[str] = mapped_column(String(160), nullable=False)
    target_role: Mapped[str] = mapped_column(String(255), nullable=False)
    resume_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    cover_letter_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    packet_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    answers_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    is_compensation_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa.text("false"))
    is_cooldown_clear: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa.text("false"))
    compensation_threshold_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PREPARED")
    resume_markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_letter_markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_state: Mapped[str] = mapped_column(String(32), nullable=False, default="UNREVIEWED", server_default="UNREVIEWED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ApplicationAttempt(Base):
    __tablename__ = "application_attempts"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_application_attempts"),
        ForeignKeyConstraint(
            ["application_id"],
            ["tracked_applications.id"],
            name="fk_application_attempts_application_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["submission_plan_id"],
            ["submission_plans.id"],
            name="fk_application_attempts_submission_plan_id",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("application_id", "idempotency_key", name="uq_application_attempts_idempotency"),
        Index("ix_application_attempts_app_started", "application_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    application_id: Mapped[str] = mapped_column(String(36), nullable=False)
    submission_plan_id: Mapped[str] = mapped_column(String(36), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    simulation_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="SUCCESS", server_default="SUCCESS")
    plan_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="NOT_DISPATCHED", server_default="NOT_DISPATCHED")
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING", server_default="PENDING")
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    simulated_receipt: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GmailDispatch(Base):
    __tablename__ = "gmail_dispatches"
    __table_args__ = (
        UniqueConstraint("posting_id", name="uq_gmail_dispatch_posting"),
        CheckConstraint("status IN ('CLAIMED', 'ACCEPTED', 'REJECTED', 'CONFIRMATION_UNKNOWN')", name="ck_gmail_dispatch_status"),
        Index("ix_gmail_dispatches_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False)
    recipient: Mapped[str] = mapped_column(String(254), nullable=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    message_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    attachment_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(256))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LeverDispatch(Base):
    __tablename__ = "lever_dispatches"
    __table_args__ = (
        UniqueConstraint("posting_id", name="uq_lever_dispatch_posting"),
        CheckConstraint(
            "status IN ('CLAIMED', 'CONFIRMED', 'REJECTED', 'CONFIRMATION_UNKNOWN')",
            name="ck_lever_dispatch_status",
        ),
        Index("ix_lever_dispatches_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False)
    submission_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    resume_pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_application_id: Mapped[str | None] = mapped_column(String(128))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BrowserDispatch(Base):
    __tablename__ = "browser_dispatches"
    __table_args__ = (
        UniqueConstraint("posting_id", name="uq_browser_dispatch_posting"),
        UniqueConstraint("destination", "provider_application_id", name="uq_browser_dispatch_receipt"),
        CheckConstraint(
            "status IN ('QUEUED', 'CLAIMED', 'CONFIRMED', 'REJECTED', 'CONFIRMATION_UNKNOWN')",
            name="ck_browser_dispatch_status",
        ),
        Index("ix_browser_dispatches_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False)
    plan_id: Mapped[str] = mapped_column(ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False)
    destination: Mapped[str] = mapped_column(String(256), nullable=False)
    approval_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    packet_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("background_tasks.id", ondelete="SET NULL"), unique=True)
    form_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_application_id: Mapped[str | None] = mapped_column(String(128))
    receipt_sha256: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SubmissionIntent(Base):
    __tablename__ = "submission_intents"
    __table_args__ = (
        ForeignKeyConstraint(["canonical_job_id", "workspace_id"], ["canonical_jobs.id", "canonical_jobs.workspace_id"],
                             name="fk_submission_intent_workspace", ondelete="RESTRICT"),
        UniqueConstraint("workspace_id", "canonical_job_id", name="uq_submission_intent_canonical"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False)
    canonical_job_id: Mapped[str] = mapped_column(String(36), nullable=False)


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    __table_args__ = (
        CheckConstraint("channel IN ('LEVER', 'GMAIL', 'BROWSER', 'MANUAL', 'SIMULATION', 'GMAIL_DRAFT')", name="ck_delivery_channel"),
        CheckConstraint("state IN ('RESERVED', 'WRITE_INTENT', 'CONFIRMATION_UNKNOWN', 'TRANSPORT_ACCEPTED', "
                        "'CONFIRMED', 'ATTESTED', 'PROVEN_NOT_SENT', 'SIMULATED', 'DRAFT_READY', 'DRAFT_OUTCOME_UNKNOWN')", name="ck_delivery_state"),
        Index("ix_delivery_intent", "intent_id"),
        Index("ix_delivery_application", "application_id"),
        Index("ix_delivery_posting", "posting_id"),
        Index("uq_delivery_active_intent", "intent_id", unique=True,
              postgresql_where=sa.text("state IN ('RESERVED', 'WRITE_INTENT') AND revisioned"),
              sqlite_where=sa.text("state IN ('RESERVED', 'WRITE_INTENT') AND revisioned")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    intent_id: Mapped[str] = mapped_column(ForeignKey("submission_intents.id", ondelete="RESTRICT"))
    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="RESTRICT"))
    application_id: Mapped[str] = mapped_column(ForeignKey("tracked_applications.id", ondelete="RESTRICT"))
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("submission_plans.id", ondelete="RESTRICT"))
    source_ref: Mapped[str] = mapped_column(String(120), unique=True)
    channel: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(24))
    revisioned: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    permit_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GmailDraft(Base):
    __tablename__ = "gmail_drafts"

    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="RESTRICT"), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("submission_plans.id", ondelete="RESTRICT"))
    attempt_id: Mapped[str] = mapped_column(ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), unique=True)
    recipient: Mapped[str] = mapped_column(String(254))
    message_sha256: Mapped[str] = mapped_column(String(64))
    resume_sha256: Mapped[str] = mapped_column(String(64))
    cover_letter_sha256: Mapped[str] = mapped_column(String(64))
    connection_sha256: Mapped[str] = mapped_column(String(64))
    provider_draft_id: Mapped[str | None] = mapped_column(String(256))
    error_code: Mapped[str | None] = mapped_column(String(100))


class IntegrationConnection(Base):
    __tablename__ = "integration_connections"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider", name="uq_connection_workspace_provider"),
        CheckConstraint("provider IN ('GMAIL', 'LEVER') AND epoch > 0", name="ck_integration_connection"),
        CheckConstraint("revoked OR scope_sha256 IS NOT NULL", name="ck_integration_connection_scope"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspace_identity.id", ondelete="RESTRICT"))
    provider: Mapped[str] = mapped_column(String(12))
    scope_sha256: Mapped[str | None] = mapped_column(String(64))
    epoch: Mapped[int] = mapped_column(Integer)
    revoked: Mapped[bool] = mapped_column(Boolean)


class GreenhouseQuestionReview(Base):
    __tablename__ = "greenhouse_question_reviews"

    posting_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("job_posting_snapshots.id", ondelete="CASCADE"))
    form_sha256: Mapped[str] = mapped_column(String(64))
    form: Mapped[dict[str, object]] = mapped_column(JSON)
    answers: Mapped[dict[str, str]] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BrowserQuestionReview(Base):
    __tablename__ = "browser_question_reviews"

    plan_id: Mapped[str] = mapped_column(ForeignKey("submission_plans.id", ondelete="CASCADE"), primary_key=True)
    channel: Mapped[str] = mapped_column(String(24), primary_key=True)
    packet_fingerprint: Mapped[str] = mapped_column(String(64))
    form_sha256: Mapped[str] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(String(250))
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer)


class StandingLeverAuthority(Base):
    __tablename__ = "standing_lever_authorities"
    __table_args__ = (
        UniqueConstraint("workspace_id", "subscription_id", name="uq_standing_lever_subscription"),
        CheckConstraint("state IN ('ACTIVE', 'PAUSED', 'REVOKED') AND revision > 0", name="ck_standing_lever_state"),
        CheckConstraint("daily_cap BETWEEN 1 AND 25 AND minimum_fit BETWEEN 0 AND 1", name="ck_standing_lever_limits"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspace_identity.id", ondelete="RESTRICT"))
    subscription_id: Mapped[str] = mapped_column(ForeignKey("employer_subscriptions.id", ondelete="RESTRICT"))
    connection_id: Mapped[str] = mapped_column(ForeignKey("integration_connections.id", ondelete="RESTRICT"))
    connection_epoch: Mapped[int] = mapped_column(Integer)
    site: Mapped[str] = mapped_column(String(128))
    profile_revision: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(12))
    revision: Mapped[int] = mapped_column(Integer)
    daily_cap: Mapped[int] = mapped_column(Integer)
    minimum_fit: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StandingLeverUse(Base):
    __tablename__ = "standing_lever_uses"
    __table_args__ = (Index("ix_standing_lever_use_day", "authority_id", "day"),)

    attempt_id: Mapped[str] = mapped_column(ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True)
    authority_id: Mapped[str] = mapped_column(ForeignKey("standing_lever_authorities.id", ondelete="RESTRICT"))
    revision: Mapped[int] = mapped_column(Integer)
    day: Mapped[str] = mapped_column(String(10))


class DeliveryActionGrant(Base):
    __tablename__ = "delivery_action_grants"
    __table_args__ = (
        CheckConstraint("expires_at >= issued_at", name="ck_delivery_grant_window"),
        CheckConstraint(
            "(connection_id IS NULL AND connection_epoch IS NULL) OR "
            "(connection_id IS NOT NULL AND connection_epoch IS NOT NULL AND connection_epoch > 0)",
            name="ck_delivery_grant_connection",
        ),
    )

    connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("integration_connections.id", name="fk_delivery_grant_connection", ondelete="RESTRICT"),
    )
    connection_epoch: Mapped[int | None] = mapped_column(Integer)

    attempt_id: Mapped[str] = mapped_column(ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True)
    packet_sha256: Mapped[str] = mapped_column(String(64))
    reviewed_sha256: Mapped[str] = mapped_column(String(64))
    destination_sha256: Mapped[str] = mapped_column(String(64))
    attachment_sha256: Mapped[str] = mapped_column(String(64))
    tracker_version: Mapped[int] = mapped_column(Integer)
    contract: Mapped[str] = mapped_column(String(32))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeliveryReceipt(Base):
    __tablename__ = "delivery_receipts"
    __table_args__ = (
        UniqueConstraint("proof_kind", "scope_sha256", "external_id_sha256", name="uq_delivery_receipt_scope"),
        CheckConstraint("proof_kind IN ('PROVIDER_CONFIRMED', 'TRANSPORT_ACCEPTED', 'CANDIDATE_ATTESTED', "
                        "'SIMULATION')", name="ck_delivery_receipt_kind"),
    )

    attempt_id: Mapped[str] = mapped_column(ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True)
    proof_kind: Mapped[str] = mapped_column(String(24))
    scope_sha256: Mapped[str] = mapped_column(String(64))
    external_id_sha256: Mapped[str | None] = mapped_column(String(64))
    proof_sha256: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_audit_events"),
        Index("ix_audit_events_type_created", "event_type", "created_at"),
        Index("ix_audit_events_entity", "entity_type", "entity_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False, default="USER", server_default="USER")
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default", server_default="default")
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LocalCampaign(Base):
    __tablename__ = "local_campaign"
    __table_args__ = (
        CheckConstraint("id = 'default'", name="ck_local_campaign_singleton"),
        CheckConstraint("revision >= 1", name="ck_local_campaign_revision"),
        CheckConstraint("candidate_limit BETWEEN 1 AND 100", name="ck_local_campaign_limit"),
        CheckConstraint("NOT scheduled OR enabled", name="ck_local_campaign_schedule_permission"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa.false())
    scheduled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa.false())
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=sa.false())
    schedule_hour: Mapped[int] = mapped_column(Integer, CheckConstraint("schedule_hour BETWEEN 0 AND 23", name="ck_local_campaign_hour"),
                                              nullable=False, server_default="23")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    candidate_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="25")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
    )


class CampaignCandidate(Base):
    __tablename__ = "campaign_candidates"
    __table_args__ = (
        UniqueConstraint("campaign_revision", "posting_id", "snapshot_id", name="uq_campaign_candidate_snapshot"),
        CheckConstraint(
            "stage IN ('DISCOVERED', 'MATCHED', 'POLICY_CHECKED', 'READY_FOR_REVIEW', "
            "'REVIEW_REQUIRED', 'BLOCKED', 'STALE', 'STOPPED')",
            name="ck_campaign_candidate_stage",
        ),
        Index("ix_campaign_candidates_updated", "updated_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    campaign_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    posting_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False,
    )
    snapshot_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("job_posting_snapshots.id", ondelete="CASCADE"), nullable=False,
    )
    stage: Mapped[str] = mapped_column(String(24), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(80))
    fit_tier: Mapped[str | None] = mapped_column(String(40))
    fit_score: Mapped[float | None] = mapped_column(Float)
    resume_markdown: Mapped[str | None] = mapped_column(Text)
    cover_letter_markdown: Mapped[str | None] = mapped_column(Text)
    fact_hashes: Mapped[dict[str, str] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now(),
    )


class BackgroundTask(Base):
    __tablename__ = "background_tasks"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_background_tasks"),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED', 'CANCELLED', 'PAUSED')",
            name="ck_background_tasks_status",
        ),
        CheckConstraint("attempts_count >= 0", name="ck_background_tasks_attempts_count"),
        CheckConstraint("max_attempts >= 1", name="ck_background_tasks_max_attempts"),
        CheckConstraint(
            "backoff_base_seconds >= 1", name="ck_background_tasks_backoff_base_seconds"
        ),
        Index("ix_background_tasks_task_type", "task_type"),
        Index("ix_background_tasks_priority", "priority"),
        Index("ix_background_tasks_status", "status"),
        Index("ix_background_tasks_scheduled_at", "scheduled_at"),
        Index("ix_background_tasks_lease_expires_at", "lease_expires_at"),
        Index("ix_background_tasks_idempotency_key", "idempotency_key", unique=True),
        Index("ix_background_tasks_status_sched_prio", "status", "scheduled_at", "priority"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default="100")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING", server_default="PENDING")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3")
    backoff_base_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BackgroundWorker(Base):
    __tablename__ = "background_workers"
    __table_args__ = (
        PrimaryKeyConstraint("worker_id", name="pk_background_workers"),
        CheckConstraint(
            "status IN ('ACTIVE', 'PAUSED', 'STOPPED', 'DRAINING')",
            name="ck_background_workers_status",
        ),
        Index("ix_background_workers_last_heartbeat_at", "last_heartbeat_at"),
    )

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(128), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ACTIVE", server_default="ACTIVE")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    current_task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class BackgroundTaskRun(Base):
    __tablename__ = "background_task_runs"
    __table_args__ = (
        PrimaryKeyConstraint("id", name="pk_background_task_runs"),
        ForeignKeyConstraint(
            ["task_id"],
            ["background_tasks.id"],
            name="fk_background_task_runs_task_id",
            ondelete="CASCADE",
        ),
        CheckConstraint("attempt_number >= 1", name="ck_background_task_runs_attempt_number"),
        CheckConstraint("duration_ms >= 0", name="ck_background_task_runs_duration_ms"),
        Index("ix_background_task_runs_task_id", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(36), nullable=False)
    worker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)



class RegisteredEvidenceSource(Base):
    __tablename__ = "registered_evidence_sources"
    __table_args__ = (
        CheckConstraint("kind IN ('FOLDER', 'LOCAL_GIT', 'GITHUB_PUBLIC', 'GITHUB_PRIVATE')", name="ck_evidence_source_kind"),
        Index("ix_evidence_source_due", "active", "next_sync_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    path_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    extensions: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    selected_paths: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default=sa.text("'[]'"))
    last_revision: Mapped[str | None] = mapped_column(String(64))
    next_sync_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_full_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    task_id: Mapped[str | None] = mapped_column(String(36))


class RegisteredEvidenceFile(Base):
    __tablename__ = "registered_evidence_files"

    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), primary_key=True,
    )
    relative_path: Mapped[str] = mapped_column(String(700), primary_key=True)
    signature: Mapped[str] = mapped_column(String(200), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    document_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("candidate_documents.id", ondelete="RESTRICT"))
    error_code: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class RegisteredEvidenceRun(Base):
    __tablename__ = "registered_evidence_runs"
    __table_args__ = (Index("ix_evidence_source_run_finished", "source_id", "finished_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(36), ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), nullable=False)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    revision: Mapped[str | None] = mapped_column(String(64))
    imported: Mapped[int] = mapped_column(Integer, nullable=False)
    removed: Mapped[int] = mapped_column(Integer, nullable=False)
    unchanged: Mapped[int] = mapped_column(Integer, nullable=False)
    errors: Mapped[int] = mapped_column(Integer, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))


class RegisteredEvidenceObservation(Base):
    __tablename__ = "registered_evidence_observations"

    version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("candidate_document_versions.id", ondelete="RESTRICT"), primary_key=True,
    )
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), nullable=False,
    )
    relative_path: Mapped[str] = mapped_column(String(700), nullable=False)
    provider_revision: Mapped[str | None] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
