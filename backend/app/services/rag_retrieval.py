"""Candidate Truth RAG Retrieval Service (FR-32).

Enforces:
1. Strict evidence grounding: all claims cite active verified CandidateFact records.
2. Verification gating: only facts in DOCUMENT_SUPPORTED or USER_VERIFIED states are cited as verified truth.
3. Zero hallucination: if no relevant verified facts exist for query, returns INSUFFICIENT_DATA with explicit evidence_gaps.
4. Confidentiality protection: replaces confidential project names ([CONFIDENTIAL_PROJECT_X]) and employer names ([REDACTED_EMPLOYER]).
5. Coordinate provenance: preserves byte_start, byte_end, document_version_id, and evidence_hash.
6. PII redaction: sanitizes candidate contact details (phone, email, URLs) from generated outputs.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact, CandidateFactEvidence
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.domain.hybrid_search import BM25Ranker
from backend.app.evaluation.pii_mapper import PIICoordinateMapper
from backend.app.services.candidate_evidence import facts_with_active_sources
from backend.app.services.vector_store import (
    PersistentVectorStore,
    VERIFIED_FACT_STATES,
    VectorIndexUnavailable,
    VectorSyncService,
    vector_store,
)


logger = logging.getLogger(__name__)


class RAGProvenanceItem(BaseModel):
    """Document byte-span citation backing a candidate truth claim."""

    model_config = ConfigDict(frozen=True)

    fact_id: str
    document_version_id: str
    byte_start: int
    byte_end: int
    evidence_hash: str
    method: str = "LOCAL_API_REPORTED"


class RAGResponse(BaseModel):
    """Normalized response from Candidate Truth RAG pipeline."""

    model_config = ConfigDict(frozen=True)

    status: Literal["GROUNDED", "INSUFFICIENT_DATA", "NEEDS_USER_VERIFICATION"]
    source: str  # "ANSWER_BANK", "VERIFIED_EVIDENCE", "UNREVIEWED_EVIDENCE", "USER_ENTERED_PROFILE", "NONE"
    answer: str
    confidence: float
    fact_ids: list[str] = Field(default_factory=list)
    provenance: list[dict[str, Any]] = Field(default_factory=list)
    evidence_gaps: list[str] = Field(default_factory=list)
    verification_warning: str | None = None
    masked_entities: list[str] = Field(default_factory=list)


def format_fact_claim(fact: CandidateFact) -> str:
    """Format CandidateFact value into a declarative statement."""
    val = fact.value_json or {}
    ft = fact.fact_type

    if isinstance(val, dict):
        if ft == "SKILL":
            name = val.get("name") or val.get("skill") or val.get("text") or ""
            years = f" ({val.get('years')} years)" if val.get("years") else ""
            return f"Proficient in {name}{years}."
        if ft == "EMPLOYMENT":
            title = val.get("title") or val.get("role") or "Software Engineer"
            org = val.get("employer") or val.get("organization") or val.get("company")
            org_str = f" at {org}" if org else ""
            summary = val.get("summary") or val.get("description")
            sum_str = f": {summary}" if summary else ""
            return f"Experience as {title}{org_str}{sum_str}."
        if ft == "PROJECT":
            name = val.get("name") or val.get("title") or "Engineering Project"
            desc = val.get("description") or val.get("summary") or ""
            raw_techs = val.get("technologies") or val.get("skills") or []
            techs = ", ".join(map(str, raw_techs)) if isinstance(raw_techs, list) else str(raw_techs)
            tech_str = f" using {techs}" if techs else ""
            return f"Built {name}{tech_str}. {desc}".strip()
        if ft == "EDUCATION":
            cred = val.get("credential") or val.get("degree") or "Degree"
            inst = val.get("institution") or val.get("school")
            inst_str = f" from {inst}" if inst else ""
            field_s = f" in {val.get('field_of_study')}" if val.get('field_of_study') else ""
            return f"Earned {cred}{field_s}{inst_str}."
        if ft == "CERTIFICATION":
            name = val.get("name") or "Certification"
            issuer = f" by {val.get('issuer')}" if val.get("issuer") else ""
            return f"Holds {name}{issuer}."

        parts = [f"{k}: {v}" for k, v in val.items() if isinstance(v, (str, int, float))]
        return ". ".join(parts) + "."
    return str(val)


def mask_confidential_and_pii(
    text: str,
    candidate_name: str | None = None,
    confidential_project_names: list[str] | None = None,
    confidential_employers: list[str] | None = None,
) -> tuple[str, list[str]]:
    """Sanitize confidential project names, employers, and candidate PII."""
    masked_entities: list[str] = []
    sanitized = text

    # 1. Mask confidential projects
    if confidential_project_names:
        for idx, p_name in enumerate(confidential_project_names, start=1):
            if p_name and p_name.strip():
                pattern = re.compile(re.escape(p_name.strip()), re.IGNORECASE)
                if pattern.search(sanitized):
                    marker = f"[CONFIDENTIAL_PROJECT_{idx}]"
                    sanitized = pattern.sub(marker, sanitized)
                    masked_entities.append(f"PROJECT:{marker}")

    # 2. Mask confidential employers
    if confidential_employers:
        for emp in confidential_employers:
            if emp and emp.strip():
                pattern = re.compile(re.escape(emp.strip()), re.IGNORECASE)
                if pattern.search(sanitized):
                    marker = "[REDACTED_EMPLOYER]"
                    sanitized = pattern.sub(marker, sanitized)
                    masked_entities.append(f"EMPLOYER:{marker}")

    # 3. Mask PII (email, phone, URLs, candidate name)
    mapper = PIICoordinateMapper()
    res = mapper.mask_text(sanitized, candidate_name=candidate_name)
    if res.segments:
        for seg in res.segments:
            masked_entities.append(f"{seg.entity_type}:{seg.replacement}")
    sanitized = res.sanitized_text

    return sanitized, masked_entities


def _load_provenance(session: Session, fact_ids: list[str]) -> list[dict[str, Any]]:
    records = session.scalars(
        select(CandidateFactEvidence).where(CandidateFactEvidence.fact_id.in_(fact_ids))
    )
    return [
        {
            "fact_id": record.fact_id,
            "document_version_id": record.document_version_id,
            "byte_start": record.byte_start,
            "byte_end": record.byte_end,
            "evidence_hash": record.evidence_hash,
        }
        for record in records
    ]


class CandidateTruthRAG:
    """RAG retriever and claim synthesizer grounded strictly in verified candidate facts."""

    def __init__(self, store: PersistentVectorStore | None = None) -> None:
        self.vector_store = store or vector_store
        self.vector_sync = VectorSyncService(self.vector_store)

    def query_and_synthesize(
        self,
        session: Session,
        question: str,
        category: str | None = None,
        candidate_name: str | None = None,
        min_relevance_distance: float = 0.85,  # Cosine distance cutoff (similarity >= 0.15)
        top_k: int = 5,
        permitted_fact_ids: set[str] | None = None,
    ) -> RAGResponse:
        """Answer question strictly using verified CandidateFact evidence.

        1. Vector search over candidate facts.
        2. Filter only facts in DOCUMENT_SUPPORTED or USER_VERIFIED states.
        3. If no relevant facts match, returns INSUFFICIENT_DATA (Zero Hallucination).
        4. Mask confidential project/employer names and candidate PII.
        5. Attach document coordinate-level provenance.
        """
        norm_q = question.strip()
        if not norm_q:
            return RAGResponse(
                status="INSUFFICIENT_DATA",
                source="NONE",
                answer="",
                confidence=0.0,
                evidence_gaps=["Empty question provided."],
                verification_warning="No question provided to evaluate.",
            )

        with self.vector_store._lock:
            all_facts = list(session.scalars(select(CandidateFact).execution_options(populate_existing=True)))
            try:
                matched_distances = self.vector_sync.query_verified_facts(
                    all_facts, norm_q, limit=top_k * 2, permitted_ids=permitted_fact_ids,
                )
            except (VectorIndexUnavailable, TypeError, ValueError):
                logger.warning("Local vector search unavailable. Using canonical keyword matching")
                matched_distances = {}

        # Track confidential names
        confidential_projects: list[str] = []
        confidential_employers: list[str] = []
        for f in all_facts:
            val = f.value_json or {}
            if isinstance(val, dict):
                project = val.get("name") or val.get("title")
                employer = val.get("employer") or val.get("organization") or val.get("company")
                if f.fact_type == "PROJECT" and project and (
                    val.get("is_confidential") or "confidential" in str(project).casefold()
                ):
                    confidential_projects.append(str(project))
                if f.fact_type == "EMPLOYMENT" and employer and val.get("is_confidential"):
                    confidential_employers.append(str(employer))

        # Filter relevant facts
        relevant_verified_facts: list[CandidateFact] = []
        relevant_unreviewed_facts: list[CandidateFact] = []
        linked_ids = set(session.scalars(select(CandidateFactEvidence.fact_id).where(
            CandidateFactEvidence.fact_id.in_([fact.id for fact in all_facts])
        )))
        active_ids = facts_with_active_sources(session, list(linked_ids)) if linked_ids else set()

        # Keywords in question for lexical checking
        stop_words = {"in", "a", "an", "the", "to", "for", "with", "and", "or", "is", "of", "what", "how", "tell", "me", "about", "your", "my", "do", "you", "have", "experience", "any"}
        q_words = set(re.findall(r"\w+", norm_q.lower())) - stop_words

        # Check all facts in DB for relevance
        for fact in all_facts:
            if permitted_fact_ids is not None and fact.id not in permitted_fact_ids:
                continue
            if fact.id in linked_ids and fact.id not in active_ids:
                continue
            val_str = str(fact.value_json).lower()
            val_words = set(re.findall(r"\w+", val_str))
            common = q_words.intersection(val_words)

            dist = matched_distances.get(fact.id, 1.0)

            # Relevant if keyword overlap exists OR strong vector similarity (distance < 0.45)
            is_relevant = bool(common) or (dist < 0.45)

            if is_relevant:
                if fact.verification_state in VERIFIED_FACT_STATES:
                    if fact not in relevant_verified_facts:
                        relevant_verified_facts.append(fact)
                elif fact.verification_state == FactVerificationState.UNREVIEWED.value:
                    if fact not in relevant_unreviewed_facts:
                        relevant_unreviewed_facts.append(fact)

        relevant = {fact.id: fact for fact in sorted(relevant_verified_facts, key=lambda fact: fact.id)}
        lexical = [fact_id for fact_id, score in BM25Ranker({
            key: str(fact.value_json) for key, fact in relevant.items()
        }).rank(norm_q) if score > 0]
        semantic = sorted(
            (key for key in relevant if key in matched_distances),
            key=lambda key: (matched_distances[key], key),
        )
        # Feature-hashed vectors can collide on unrelated technical terms. Preserve
        # positive lexical matches and use the vector results to fill remaining slots.
        ranked = list(dict.fromkeys([*lexical, *semantic, *relevant]))
        relevant_verified_facts = [relevant[key] for key in ranked[:top_k]]
        if relevant_verified_facts:
            current_versions = dict(session.execute(
                select(CandidateFact.id, CandidateFact.value_hash).where(
                    CandidateFact.id.in_([fact.id for fact in relevant_verified_facts]),
                    CandidateFact.verification_state.in_(VERIFIED_FACT_STATES),
                )
            ).all())
            relevant_verified_facts = [
                fact for fact in relevant_verified_facts if current_versions.get(fact.id) == fact.value_hash
            ]

        # Step 2: Handle cases
        if relevant_verified_facts:
            # Synthesize answer from verified facts
            claims = [format_fact_claim(f) for f in relevant_verified_facts]
            raw_answer = " ".join(claims)

            # Mask confidential project/employer names and candidate PII
            sanitized_answer, masked_entities = mask_confidential_and_pii(
                raw_answer,
                candidate_name=candidate_name,
                confidential_project_names=confidential_projects,
                confidential_employers=confidential_employers,
            )

            cited_fact_ids = [f.id for f in relevant_verified_facts]

            return RAGResponse(
                status="GROUNDED",
                source="VERIFIED_EVIDENCE",
                answer=sanitized_answer,
                confidence=1.0,
                fact_ids=cited_fact_ids,
                provenance=_load_provenance(session, cited_fact_ids),
                evidence_gaps=[],
                verification_warning="Synthesized from verified candidate evidence. Review required before submission.",
                masked_entities=masked_entities,
            )

        elif relevant_unreviewed_facts:
            # Matches exist but are unreviewed
            claims = [format_fact_claim(f) for f in relevant_unreviewed_facts[:top_k]]
            raw_answer = " ".join(claims)
            sanitized_answer, masked_entities = mask_confidential_and_pii(
                raw_answer,
                candidate_name=candidate_name,
                confidential_project_names=confidential_projects,
                confidential_employers=confidential_employers,
            )
            cited_fact_ids = [f.id for f in relevant_unreviewed_facts[:top_k]]

            return RAGResponse(
                status="NEEDS_USER_VERIFICATION",
                source="UNREVIEWED_EVIDENCE",
                answer=sanitized_answer,
                confidence=0.5,
                fact_ids=cited_fact_ids,
                provenance=_load_provenance(session, cited_fact_ids),
                evidence_gaps=[f"Candidate facts found but they remain unreviewed. Verification required before submission."],
                verification_warning="Generated from unreviewed candidate facts. Candidate review and verification required.",
                masked_entities=masked_entities,
            )

        else:
            # ZERO HALLUCINATION: No verified facts match the query
            return RAGResponse(
                status="INSUFFICIENT_DATA",
                source="NONE",
                answer="",
                confidence=0.0,
                fact_ids=[],
                provenance=[],
                evidence_gaps=[f"No verified candidate evidence found supporting: '{norm_q}'."],
                verification_warning="No grounded evidence available to synthesize an answer.",
                masked_entities=[],
            )


# Global singleton instance
rag_service = CandidateTruthRAG()
