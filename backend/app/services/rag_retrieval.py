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

from collections import Counter
import logging
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact, CandidateFactEvidence
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.domain.hybrid_search import BM25Ranker
from backend.app.domain.job_matching import STOPWORDS, is_skill_negated_in_text
from backend.app.evaluation.pii_mapper import PIICoordinateMapper
from backend.app.services.candidate_evidence import facts_with_active_sources, list_active_fact_sources
from backend.app.services.vector_store import (
    PersistentVectorStore,
    VERIFIED_FACT_STATES,
    VectorIndexUnavailable,
    VectorSyncService,
    vector_store,
)


logger = logging.getLogger(__name__)

_QUESTION_FRAMING = STOPWORDS | set(
    "about can could describe did do done explain framework frameworks example examples me "
    "my please tell us use used using what which work would project projects programming "
    "involved how skill know".split()
)
_TECHNOLOGY_CATEGORY = re.compile(r"\b(?:front|back)[ -]?end frameworks?\b", re.IGNORECASE)
_TOKEN_PATTERN = re.compile(r"[^\W_][\w+#.]*")

# Only wording equivalents. An alias must not imply experience, an action, or a
# different technology. Normalize the corpus and query the same way.
_GROUNDING_ALIASES = (
    (re.compile(r"\bpostgres\b", re.I), "postgresql"),
    (re.compile(r"\bk8s\b", re.I), "kubernetes"),
    (re.compile(r"\binfrastructure[- ]as[- ]code\b", re.I), "iac"),
    (re.compile(r"\bcontinuous integration\b", re.I), "ci"),
    (re.compile(r"\bsingle[- ]sign[- ]on\b", re.I), "sso"),
    (re.compile(r"\b(?:automated tests|test automation)\b", re.I), "automatedtesting"),
    (re.compile(r"\b(?:fault tolerance|fault[- ]tolerant)\b", re.I), "faulttolerance"),
    (re.compile(r"\b(?:load balancing|load balanc(?:e|er|ers))\b", re.I), "loadbalancing"),
)
_QUERY_FRAMING = re.compile(
    r"\b(?:are you familiar with|can you speak to|what experience do you have with|"
    r"which of your projects involved|could you give an overview of|in your past work)\b", re.I
)


def _canonical_wording(text: str) -> str:
    for pattern, equivalent in _GROUNDING_ALIASES:
        text = pattern.sub(equivalent, text)
    return text



def _terms(text: str) -> set[str]:
    text = _TECHNOLOGY_CATEGORY.sub(" ", text)
    terms = set()
    for token in _TOKEN_PATTERN.findall(text):
        token = token.strip(".")
        word = token.casefold()
        if not word or word in _QUESTION_FRAMING:
            continue
        acronym_plural = token.endswith("s") and token[:-1].isupper()
        if acronym_plural or (len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is"))):
            word = word[:-1]
        terms.add(word)
    return terms


def _values_as_text(value: Any) -> str:
    if isinstance(value, dict):
        return " ".join(_values_as_text(item) for item in value.values())
    if isinstance(value, list):
        return " ".join(_values_as_text(item) for item in value)
    return str(value) if type(value) in (str, int, float) else ""


def _grounded_texts(
    question: str, corpus: dict[str, str], minimum_coverage: float,
) -> tuple[list[tuple[str, float]], set[str]]:
    """Require distinctive query terms to be backed by the same fact.

    Corpus frequencies reduce the influence of generic terms. A word missing
    from the entire permitted corpus has the greatest information weight.
    """
    question = _canonical_wording(_QUERY_FRAMING.sub(" ", question))
    corpus = {key: _canonical_wording(text) for key, text in corpus.items()}
    terms = _terms(question)
    if not terms or not corpus:
        return [], terms
    fact_terms = {key: _terms(text) for key, text in corpus.items()}
    frequencies = Counter(term for values in fact_terms.values() for term in values)
    weights = {term: math.log1p(len(corpus) / (1 + frequencies[term])) for term in terms}
    min_frequency = min(frequencies[term] for term in terms)
    anchors = {term for term in terms if frequencies[term] == min_frequency}
    total_weight = sum(weights.values())
    supported = []
    for key, score in BM25Ranker(corpus).rank(question):
        matched = terms & fact_terms[key]
        if score <= 0 or len(matched) < min(2, len(terms)) or not anchors <= matched:
            continue
        if any(is_skill_negated_in_text(term, corpus[key]) for term in anchors):
            continue
        coverage = sum(weights[term] for term in matched) / total_weight
        if coverage >= minimum_coverage:
            supported.append((key, score))
    return supported, {term for term in terms if frequencies[term] == 0}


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
    records = list_active_fact_sources(session, fact_ids)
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

    def __init__(self, store: PersistentVectorStore | None = None, *, minimum_coverage: float = 0.75) -> None:
        if not 0 < minimum_coverage <= 1:
            raise ValueError("Grounding coverage must be between zero and one")
        self.vector_store = store or vector_store
        self.vector_sync = VectorSyncService(self.vector_store)
        self.minimum_coverage = minimum_coverage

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

        scoped_facts: dict[str, CandidateFact] = {}
        for fact in all_facts:
            if permitted_fact_ids is not None and fact.id not in permitted_fact_ids:
                continue
            if fact.id in linked_ids and fact.id not in active_ids:
                continue
            if fact.verification_state in VERIFIED_FACT_STATES or fact.verification_state == FactVerificationState.UNREVIEWED:
                scoped_facts[fact.id] = fact

        # Similarity can rank retrieval results, but never establish support by itself.
        ranked, missing_terms = _grounded_texts(
            norm_q,
            {key: _values_as_text(scoped_facts[key].value_json) for key in sorted(scoped_facts)},
            self.minimum_coverage,
        )
        for key, _ in sorted(ranked, key=lambda hit: (
            -hit[1],
            min(matched_distances.get(hit[0], 1.0), min_relevance_distance),
            hit[0],
        )):
            fact = scoped_facts[key]
            if fact.verification_state in VERIFIED_FACT_STATES:
                relevant_verified_facts.append(fact)
            else:
                relevant_unreviewed_facts.append(fact)
        relevant_verified_facts = relevant_verified_facts[:top_k]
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
                evidence_gaps=[f"No verified candidate evidence found supporting: '{norm_q}'."]
                + ([f"Missing evidence for {', '.join(sorted(missing_terms))}."] if missing_terms else []),
                verification_warning="No grounded evidence available to synthesize an answer.",
                masked_entities=[],
            )


# Global singleton instance
rag_service = CandidateTruthRAG()
