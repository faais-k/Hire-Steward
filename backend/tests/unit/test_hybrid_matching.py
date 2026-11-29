"""Unit tests for Hybrid Lexical & Semantic Matching and 7-Category 100-Point Rubric (FR-30, FR-31)."""

from __future__ import annotations

import math
import pytest

from backend.app.domain.candidate_evidence import FactType, FactVerificationState
from backend.app.domain.hybrid_search import (
    BM25Ranker,
    HybridSearchEngine,
    SkillOverlapRanker,
    reciprocal_rank_fusion,
)
from backend.app.domain.job_matching import (
    CandidateEvidenceItem,
    FitTier,
    JobRequirement,
    RequirementCategory,
    assess_job_match,
)
from backend.app.services.vector_store import generate_deterministic_embedding


def test_reciprocal_rank_fusion_mathematics() -> None:
    """Verify RRF formula: sum_c ( w_c / (60 + rank_c(d)) )."""
    list1 = ["doc_A", "doc_B", "doc_C"]
    list2 = ["doc_B", "doc_A", "doc_D"]

    # In list1: doc_A is rank 1 -> 1/(60+1) = 1/61 ~= 0.01639344
    # In list2: doc_A is rank 2 -> 1/(60+2) = 1/62 ~= 0.01612903
    # Expected doc_A RRF = 1/61 + 1/62 ~= 0.03252247

    # In list1: doc_B is rank 2 -> 1/62
    # In list2: doc_B is rank 1 -> 1/61
    # Expected doc_B RRF = 1/62 + 1/61 ~= 0.03252247 (equal to doc_A)

    # In list1: doc_C is rank 3 -> 1/63 ~= 0.01587302
    # In list2: doc_D is rank 3 -> 1/63 ~= 0.01587302

    fused = reciprocal_rank_fusion([list1, list2], k=60)
    scores = dict(fused)

    assert math.isclose(scores["doc_A"], (1 / 61) + (1 / 62), rel_tol=1e-5)
    assert math.isclose(scores["doc_B"], (1 / 62) + (1 / 61), rel_tol=1e-5)
    assert math.isclose(scores["doc_C"], 1 / 63, rel_tol=1e-5)
    assert math.isclose(scores["doc_D"], 1 / 63, rel_tol=1e-5)

    # Top docs are doc_A and doc_B
    assert {fused[0][0], fused[1][0]} == {"doc_A", "doc_B"}


def test_bm25_lexical_ranker() -> None:
    """Verify BM25 Okapi ranker prioritizes terms and handles document length normalization."""
    corpus = {
        "job_1": "Senior Python Backend Engineer building distributed data pipelines with Kafka and PostgreSQL.",
        "job_2": "Frontend React Engineer building user interfaces with TypeScript and Tailwind CSS.",
        "job_3": "Full Stack Engineer using Python for REST APIs and React for UI dashboards.",
    }
    ranker = BM25Ranker(corpus)

    # Query for Python Kafka -> job_1 must rank first
    results_py = ranker.rank("Python Kafka pipelines")
    assert results_py[0][0] == "job_1"
    assert results_py[0][1] > results_py[1][1]

    # Query for React TypeScript -> job_2 must rank first
    results_react = ranker.rank("React TypeScript components")
    assert results_react[0][0] == "job_2"


def test_skill_overlap_ranker_with_synonyms() -> None:
    """Verify skill overlap ranker scores postings by candidate skill coverage."""
    corpus = {
        "job_1": "We require Python, PostgreSQL, and Docker containerization.",
        "job_2": "We require Golang, Kubernetes, and AWS cloud.",
        "job_3": "We require Python and Go.",
    }
    ranker = SkillOverlapRanker(corpus)

    # Candidate has Python and Postgres
    candidate_skills = ["Python", "Postgres"]
    results = ranker.rank(candidate_skills)

    # job_1 has both Python and Postgres (via synonym postgresql)
    assert results[0][0] == "job_1"
    assert results[0][1] == 1.0  # 2 of 2 matched


def test_hybrid_search_engine_fusion_and_fallback() -> None:
    """Verify HybridSearchEngine combines lexical, dense, and skill channels with graceful dense fallback."""
    corpus = {
        "job_ai": "Senior AI Engineer developing LLM evaluation pipelines with PyTorch and Python.",
        "job_dev": "Full Stack Web Developer building SaaS with Next.js and Node.js.",
    }
    engine = HybridSearchEngine(k_rrf=60)

    # 1. With dense embeddings
    q_emb = generate_deterministic_embedding("AI LLM Engineer")
    corpus_embs = {
        pid: generate_deterministic_embedding(text)
        for pid, text in corpus.items()
    }

    results_dense = engine.search(
        query="AI Engineer LLM",
        corpus=corpus,
        candidate_skills=["Python", "PyTorch"],
        query_embedding=q_emb,
        corpus_embeddings=corpus_embs,
    )
    assert len(results_dense) == 2
    assert results_dense[0]["doc_id"] == "job_ai"
    assert results_dense[0]["dense_score"] is not None

    # 2. Without dense embeddings -> graceful fallback to BM25 + skill overlap
    results_fallback = engine.search(
        query="AI Engineer LLM",
        corpus=corpus,
        candidate_skills=["Python", "PyTorch"],
        query_embedding=None,
        corpus_embeddings=None,
    )
    assert len(results_fallback) == 2
    assert results_fallback[0]["doc_id"] == "job_ai"
    assert results_fallback[0]["dense_score"] is None


def test_7_category_100_point_scoring_model() -> None:
    """Verify deterministic 100-point scoring model across 7 categories."""
    candidate_evidence = [
        CandidateEvidenceItem(
            fact_id="f1",
            fact_type="SKILL",
            value={"name": "Python"},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
            provenance=[{"prov": "p1"}],
        ),
        CandidateEvidenceItem(
            fact_id="f2",
            fact_type="SKILL",
            value={"name": "PostgreSQL"},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
            provenance=[{"prov": "p2"}],
        ),
        CandidateEvidenceItem(
            fact_id="f3",
            fact_type="EMPLOYMENT",
            value={"title": "Senior AI Engineer", "employer": "Tech Corp", "start_date": "2018-01-01", "end_date": "2024-01-01"},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
            provenance=[{"prov": "p3"}],
        ),
        CandidateEvidenceItem(
            fact_id="f4",
            fact_type="PROJECT",
            value={"name": "RAG Truth Engine", "technologies": ["Python", "PostgreSQL"]},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
            provenance=[{"prov": "p4"}],
        ),
    ]

    job_lists = [
        {
            "title": "Requirements",
            "items": [
                "Proficiency in Python programming",
                "Experience with PostgreSQL databases",
                "4+ years of software engineering experience",
            ],
        },
    ]

    assessment = assess_job_match(
        posting_id="post_ai_100",
        snapshot_id="snap_ai_100",
        lists_json=job_lists,
        description_plain="Senior AI Engineer vacancy.",
        workplace_type="remote",
        location="Worldwide",
        candidate_evidence=candidate_evidence,
        title="Senior AI Engineer",
        target_roles=["AI Engineer", "Senior AI Engineer"],
    )

    scores = assessment.scores

    # 1. Backward compatibility check
    assert scores.overall_fit_score is not None
    assert 0.0 <= scores.overall_fit_score <= 1.0
    assert scores.required_coverage == 1.0
    assert assessment.fit_tier == FitTier.STRONG_MATCH

    # 2. FR-31 7-category 100-point rubric verification
    assert scores.role_score == 25.0         # Direct target role match
    assert scores.skills_score == 20.0       # 100% mandatory skills met
    assert scores.work_evidence_score == 15.0 # Backed by document provenance
    assert scores.experience_score == 15.0    # 6.0 yrs tenure >= 4.0 yrs required
    assert scores.seniority_score == 10.0     # 6.0 yrs >= 5.0 yrs Senior threshold
    assert scores.location_score == 10.0      # Remote compatible
    assert scores.compensation_score == 5.0   # Policy compliant

    assert scores.total_100_score == 100.0   # Sums to exactly 100.0 points
    assert len(scores.rubric_breakdown) == 7

    categories = [cat.category for cat in scores.rubric_breakdown]
    assert "Role Alignment" in categories
    assert "Technical Skills" in categories
    assert "Work Evidence" in categories
    assert "Experience Fit" in categories
    assert "Seniority" in categories
    assert "Location & Workplace" in categories
    assert "Compensation" in categories


def test_100_point_model_hard_gate_and_contradiction() -> None:
    """Verify contradiction zeros out 100-point total score and triggers BLOCKED_OR_CONTRADICTED."""
    candidate_evidence = [
        CandidateEvidenceItem(
            fact_id="f1",
            fact_type="SKILL",
            value={"name": "Python"},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
        ),
        CandidateEvidenceItem(
            fact_id="f_work",
            fact_type="WORKPLACE",
            value={"arrangement": "remote only"},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
            is_active=True,
            is_conflicted=False,
        ),
    ]

    job_lists = [
        {"title": "Requirements", "items": ["Python programming"]},
    ]

    # Workplace is onsite -> direct contradiction with candidate's "remote only" constraint
    assessment = assess_job_match(
        posting_id="post_onsite",
        snapshot_id="snap_onsite",
        lists_json=job_lists,
        description_plain="Strictly onsite role in Munich.",
        workplace_type="onsite",
        location="Munich, Germany",
        candidate_evidence=candidate_evidence,
        title="Python Engineer",
    )

    assert assessment.fit_tier == FitTier.BLOCKED_OR_CONTRADICTED
    assert assessment.scores.total_100_score == 0.0
    assert assessment.scores.location_score == 0.0
