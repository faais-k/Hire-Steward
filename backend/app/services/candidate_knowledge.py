"""Build a private, reproducible view over the current candidate records."""

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from backend.app.db.models import (
    CandidateDocument, CandidateDocumentVersion, CandidateFact, CandidateProfile, UserSettingsModel,
)
from backend.app.domain.candidate_evidence import DocumentState, FactVerificationState
from backend.app.services.answer_bank import list_answer_items
from backend.app.services.candidate_evidence import list_active_fact_sources
from backend.app.services.preferences import get_minimum_compensation


class KnowledgeSource(BaseModel):
    document_id: str
    version_id: str
    version_number: int
    original_sha256: str
    passage_sha256: str
    byte_start: int
    byte_end: int


class KnowledgeFact(BaseModel):
    fact_id: str
    kind: str
    value: dict[str, object]
    sha256: str
    sources: list[KnowledgeSource]


class KnowledgeReview(BaseModel):
    fact_id: str
    kind: str
    reason: str


class KnowledgeAnswer(BaseModel):
    id: str
    version: int
    category: str
    question: str
    answer: str
    fact_ids: list[str]


class KnowledgePreferences(BaseModel):
    target_roles: list[str]
    target_locations: list[str]
    workplace_arrangements: list[str]
    sponsorship_requirement: str | None
    minimum_compensation_inr_yearly: str
    remote_floor_inr_monthly: str | None
    onsite_hybrid_floor_inr_monthly: str | None


class _KnowledgeContent(BaseModel):
    schema_version: Literal[1] = 1
    cloud_processing: Literal["DENIED"] = "DENIED"
    profile_revision: int | None
    user_declared_headline: str
    user_declared_summary: str
    preferences: KnowledgePreferences
    verified_facts: list[KnowledgeFact]
    facts_to_review: list[KnowledgeReview]
    consented_answers: list[KnowledgeAnswer]
    last_evidence_import: datetime | None


class CandidateKnowledge(_KnowledgeContent):
    version_sha256: str


def build_candidate_knowledge(session: Session) -> CandidateKnowledge:
    profile = session.get(CandidateProfile, "default")
    settings = session.get(UserSettingsModel, "default")
    facts = list(session.scalars(select(CandidateFact).where(CandidateFact.verification_state.not_in((
        FactVerificationState.REJECTED, FactVerificationState.SUPERSEDED,
    ))).order_by(CandidateFact.fact_type, CandidateFact.id)))
    verified_ids = [fact.id for fact in facts if fact.verification_state == FactVerificationState.USER_VERIFIED]
    sources = list_active_fact_sources(session, verified_ids)
    versions = {
        version.id: version for version in session.scalars(select(CandidateDocumentVersion).where(
            CandidateDocumentVersion.id.in_({source.document_version_id for source in sources}),
        ))
    }
    sources_by_fact: dict[str, list[KnowledgeSource]] = defaultdict(list)
    for source in sorted(sources, key=lambda item: (item.document_version_id, item.byte_start, item.id)):
        version = versions[source.document_version_id]
        sources_by_fact[source.fact_id].append(KnowledgeSource(
            document_id=version.document_id, version_id=version.id, version_number=version.version_number,
            original_sha256=version.blob_hash, passage_sha256=source.evidence_hash,
            byte_start=source.byte_start, byte_end=source.byte_end,
        ))

    verified = []
    review = []
    for fact in facts:
        if sources_by_fact.get(fact.id) and isinstance(fact.value_json, dict):
            verified.append(KnowledgeFact(
                fact_id=fact.id, kind=fact.fact_type, value=fact.value_json, sha256=fact.value_hash,
                sources=sources_by_fact[fact.id],
            ))
        else:
            reason = "SOURCE_REVIEW_REQUIRED" if fact.id in verified_ids else fact.verification_state
            review.append(KnowledgeReview(fact_id=fact.id, kind=fact.fact_type, reason=reason))

    verified_set = {fact.fact_id for fact in verified}
    answers = [
        KnowledgeAnswer(
            id=item.id, version=item.version, category=item.category,
            question=item.question, answer=item.answer, fact_ids=item.fact_ids,
        )
        for item in sorted(list_answer_items(session, consent_only=True), key=lambda item: item.id)
        if all(isinstance(fact_id, str) and fact_id in verified_set for fact_id in item.fact_ids)
    ]
    last_import = session.scalar(
        select(func.max(CandidateDocumentVersion.ingested_at))
        .join(CandidateDocument, CandidateDocumentVersion.document_id == CandidateDocument.id)
        .where(CandidateDocument.state == DocumentState.ACTIVE, CandidateDocumentVersion.extraction_status == "EXTRACTED")
    )
    if last_import is not None:
        last_import = (last_import if last_import.tzinfo else last_import.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    preferences = get_minimum_compensation(session)
    contents = _KnowledgeContent(
        profile_revision=profile.revision if profile else None,
        user_declared_headline=profile.headline if profile else "",
        user_declared_summary=profile.summary if profile else "",
        preferences=KnowledgePreferences(
            target_roles=settings.target_roles if settings else [],
            target_locations=settings.target_locations if settings else [],
            workplace_arrangements=settings.workplace_arrangements if settings else [],
            sponsorship_requirement=settings.sponsorship_requirement if settings else None,
            minimum_compensation_inr_yearly=str(preferences.amount),
            remote_floor_inr_monthly=None if preferences.remote_compensation_floor_inr_monthly is None
            else str(preferences.remote_compensation_floor_inr_monthly),
            onsite_hybrid_floor_inr_monthly=None if preferences.onsite_hybrid_compensation_floor_inr_monthly is None
            else str(preferences.onsite_hybrid_compensation_floor_inr_monthly),
        ),
        verified_facts=verified, facts_to_review=review, consented_answers=answers, last_evidence_import=last_import,
    )
    payload = contents.model_dump(mode="json")
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return CandidateKnowledge(**payload, version_sha256=sha256(canonical).hexdigest())
