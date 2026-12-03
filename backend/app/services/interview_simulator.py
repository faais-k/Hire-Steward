"""Interview Preparation & Interactive Simulator Service (Milestone 5 / FR-43).

Provides:
1. Curated and job-grounded interview question generation across canonical target roles
   ('AI Engineer', 'AI Developer', 'AI/backend', 'Forward Deployed Engineer')
   and categories ('technical', 'behavioral', 'situational').
2. Objective 4-criteria rubric evaluation:
   - Technical Depth (0–25)
   - Clarity & Structure (0–25)
   - Relevance to Role (0–25)
   - Evidence Grounding & Fact Alignment (0–25)
   Total score = 0 to 100.
3. Candidate fact evidence alignment and provenance matching.
4. Deterministic OFFLINE_MOCK evaluation incurring exactly $0.00 spend and 0 network calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact, EmployerSubscription, JobPosting, JobPostingSnapshot
from backend.app.domain.candidate_evidence import FactVerificationState


CANONICAL_INTERVIEW_ROLES = (
    "AI Engineer",
    "AI Developer",
    "AI/backend",
    "Forward Deployed Engineer",
)

RUBRIC_CRITERIA_NAMES = [
    "Technical Depth",
    "Clarity & Structure",
    "Relevance to Role",
    "Evidence Grounding",
]


class InterviewQuestion(BaseModel):
    id: str
    text: str
    category: str
    role: str
    tips: list[str] = Field(default_factory=list)
    rubric_criteria: list[str] = Field(default_factory=lambda: list(RUBRIC_CRITERIA_NAMES))


class InterviewEvaluation(BaseModel):
    question_id: str
    score: int = Field(..., ge=0, le=100)
    category_scores: dict[str, int]
    strengths: list[str]
    gaps: list[str]
    suggestions: list[str]
    evidence_alignment: dict[str, Any]
    evaluation_mode: str = "OFFLINE_MOCK"
    cost_usd: float = 0.0


# Comprehensive curated question bank for the 4 canonical roles
CURATED_ROLE_QUESTIONS: dict[str, list[dict[str, Any]]] = {
    "AI Engineer": [
        {
            "id": "q_aie_tech_01",
            "category": "technical",
            "text": "How do you design a high-throughput RAG retrieval pipeline that balances semantic vector search (cosine similarity) with exact BM25 keyword matching, and how do you handle reciprocal rank fusion (RRF)?",
            "tips": [
                "Describe embedding dimension, chunk size tradeoffs, and index rebuild strategies.",
                "Explain the RRF formula score = sum(1 / (k + rank)) and why k=60 is commonly used.",
                "Highlight latency implications and caching layers for top-k queries.",
            ],
        },
        {
            "id": "q_aie_tech_02",
            "category": "technical",
            "text": "Explain your approach to evaluating LLM application quality in production. How do you detect and quantify hallucinations without manual human labeling for every query?",
            "tips": [
                "Discuss LLM-as-a-judge rubrics, reference-based vs reference-free evaluations.",
                "Detail metrics like groundedness, answer relevance, and faithfulness.",
                "Mention cost/latency budgets and offline regression evaluation harnesses.",
            ],
        },
        {
            "id": "q_aie_behav_01",
            "category": "behavioral",
            "text": "Describe a scenario where a generative AI model in your system produced plausible but factually incorrect outputs in production. How did you diagnose, communicate, and remediate the issue?",
            "tips": [
                "Use the STAR format: Situation, Task, Action, Result.",
                "Emphasize deterministic verification guards over prompt tuning alone.",
                "Quantify the reduction in error rate after remediation.",
            ],
        },
        {
            "id": "q_aie_sit_01",
            "category": "situational",
            "text": "Your team needs to choose between fine-tuning an open-weight 8B model or employing few-shot in-context learning with a hosted frontier API for a document extraction task with a strict $0.002 per document budget. How do you evaluate and decide?",
            "tips": [
                "Break down inference costs, GPU hosting costs, and maintenance overhead.",
                "Discuss structured JSON output reliability and schema compliance.",
                "Propose a benchmark-driven proof of concept on real candidate data.",
            ],
        },
    ],
    "AI Developer": [
        {
            "id": "q_aid_tech_01",
            "category": "technical",
            "text": "How do you implement reliable tool-use / function calling in an autonomous AI agent? How do you ensure the agent handles schema validation failures, tool timeouts, and loop termination?",
            "tips": [
                "Discuss Pydantic schema validation for function parameters.",
                "Explain finite state machine bounds: maximum tool calls and retry budgets.",
                "Cover error feedback injected back into the LLM context for self-correction.",
            ],
        },
        {
            "id": "q_aid_tech_02",
            "category": "technical",
            "text": "What safeguards do you implement to prevent sensitive secrets, API keys, or candidate PII from leaking into LLM prompts or external third-party model provider logs?",
            "tips": [
                "Describe regex/NER pre-dispatch pattern redaction and sanitization.",
                "Mention zero-retention flags (e.g. store=false, X-No-Store).",
                "Explain local private loopback inference alternatives for sensitive data.",
            ],
        },
        {
            "id": "q_aid_behav_01",
            "category": "behavioral",
            "text": "Tell me about a time when an agentic workflow exceeded its execution token budget or entered an infinite tool-calling loop. How did you identify the root cause and harden the system?",
            "tips": [
                "Structure with STAR methodology.",
                "Highlight pre-socket budget reservations and circuit breaker implementation.",
                "Share lessons on telemetry, correlation IDs, and bounded recursion.",
            ],
        },
        {
            "id": "q_aid_sit_01",
            "category": "situational",
            "text": "A product manager requests that the application auto-submit job applications without user review whenever the fit score exceeds 90%. How do you respond and architect the safety boundary?",
            "tips": [
                "Reiterate the Human-in-the-Loop invariant: decoupling reviewed plans from approval.",
                "Explain risks of unverified hallucinated claims on behalf of the user.",
                "Propose high-confidence draft staging with one-click user sign-off instead.",
            ],
        },
    ],
    "AI/backend": [
        {
            "id": "q_aib_tech_01",
            "category": "technical",
            "text": "How do you architect a durable background worker queue in PostgreSQL that guarantees atomic task claiming, lease fencing, and zombie worker recovery without external message brokers?",
            "tips": [
                "Explain SELECT ... FOR UPDATE SKIP LOCKED and row-level lease timestamps.",
                "Detail heartbeat intervals and reaper logic for expired leases (>60s).",
                "Cover idempotency keys and retry backoff strategies.",
            ],
        },
        {
            "id": "q_aib_tech_02",
            "category": "technical",
            "text": "How do you protect a local-first FastAPI service against CSRF attacks, origin spoofing, and unauthorized cross-origin requests when running on loopback (127.0.0.1)?",
            "tips": [
                "Explain matching Host, Origin, and Referer headers against trusted loopback ports.",
                "Discuss Sec-Fetch-Site and Sec-Fetch-Mode headers.",
                "Contrast loopback client authorization from multi-user session tokens.",
            ],
        },
        {
            "id": "q_aib_behav_01",
            "category": "behavioral",
            "text": "Describe a difficult database migration or schema refactoring you performed in production with zero downtime and zero data loss. What rollback precautions did you take?",
            "tips": [
                "Use STAR framework.",
                "Detail Alembic versioning, backward-compatible column additions, and data backfills.",
                "Explain pre-flight verification checks and transaction isolation.",
            ],
        },
        {
            "id": "q_aib_sit_01",
            "category": "situational",
            "text": "The application's AI gateway experiences intermittent 429 rate limits and 503 outages from a primary LLM provider during peak matching runs. How do you design resilience to maintain system availability?",
            "tips": [
                "Describe circuit breaker states (CLOSED, OPEN, HALF_OPEN) and cooldown timers.",
                "Explain ordered fallback chains to alternate providers (e.g. Groq -> Ollama -> Mock).",
                "Discuss queue backpressure and graceful degradation.",
            ],
        },
    ],
    "Forward Deployed Engineer": [
        {
            "id": "q_fde_tech_01",
            "category": "technical",
            "text": "When deploying an AI solution into an enterprise customer's private on-premise infrastructure with strict air-gapped network policies, how do you manage model weights, dependencies, and vector store persistence?",
            "tips": [
                "Discuss containerized deployments (Docker), local SQLite/PostgreSQL, and local Ollama/vLLM.",
                "Explain offline dependency vendoring (uv/wheels) and air-gapped asset bundle imports.",
                "Detail encryption-at-rest and local backup architectures.",
            ],
        },
        {
            "id": "q_fde_tech_02",
            "category": "technical",
            "text": "How do you design custom data connectors for unstructured enterprise documents (PDF, DOCX, CSV, XLSX) that preserve byte-level and cell-coordinate provenance for audit compliance?",
            "tips": [
                "Explain content-addressed storage (SHA-256) of raw binaries vs extracted text.",
                "Detail cell-level coordinates (sheet, row, col) for spreadsheets.",
                "Emphasize unverified vs verified evidence state transitions.",
            ],
        },
        {
            "id": "q_fde_behav_01",
            "category": "behavioral",
            "text": "Describe an engagement where a client stakeholder had unrealistic expectations regarding AI accuracy (e.g. demanding 100% precision on edge cases). How did you manage scope and build trust?",
            "tips": [
                "Apply the STAR structure.",
                "Discuss establishing baseline metrics, error analysis, and human-in-the-loop workflows.",
                "Focus on customer empathy, transparent telemetry, and incremental delivery.",
            ],
        },
        {
            "id": "q_fde_sit_01",
            "category": "situational",
            "text": "During an on-site customer pilot, the client's security auditor discovers that compensation numbers and personal candidate details might be stored unencrypted in application logs. How do you handle the immediate triage and resolution?",
            "tips": [
                "Immediate containment: review logging pipelines and disable verbose logging.",
                "Implement structured logging with correlation IDs and automatic regex secret scrubbing.",
                "Provide an authenticated Encrypt-then-MAC backup and data wipe demonstration.",
            ],
        },
    ],
}


def _normalize_role(role: str) -> str:
    """Normalize input role to one of the canonical 4 target roles."""
    clean = role.strip().lower()
    for canonical in CANONICAL_INTERVIEW_ROLES:
        if canonical.lower() == clean:
            return canonical
        if "backend" in clean and "backend" in canonical.lower():
            return "AI/backend"
        if "forward" in clean or "fde" in clean:
            return "Forward Deployed Engineer"
        if "developer" in clean:
            return "AI Developer"
        if "engineer" in clean:
            return "AI Engineer"
    return "AI Engineer"


def generate_interview_questions(
    session: Session | None,
    role: str = "AI Engineer",
    job_id: str | None = None,
    category: str | None = None,
    count: int = 3,
) -> tuple[list[InterviewQuestion], str | None]:
    """Generate tailored rehearsal questions grounded in role, category, and optional job posting."""
    target_role = _normalize_role(role)
    questions_pool = list(CURATED_ROLE_QUESTIONS.get(target_role, CURATED_ROLE_QUESTIONS["AI Engineer"]))

    job_title: str | None = None
    job_grounded_questions: list[dict[str, Any]] = []

    if session is not None and job_id:
        # Load job posting and snapshot if available
        posting = session.get(JobPosting, job_id)
        if posting is None:
            posting = session.scalar(select(JobPosting).where(JobPosting.posting_id == job_id))

        if posting is not None:
            snapshot = session.scalar(
                select(JobPostingSnapshot)
                .where(JobPostingSnapshot.posting_id == posting.id)
                .order_by(JobPostingSnapshot.captured_at.desc())
                .limit(1)
            )
            if snapshot is not None:
                job_title = snapshot.title
                subscription = session.get(EmployerSubscription, posting.subscription_id)
                company = (subscription.display_name if subscription else None) or "the hiring company"

                # Create job-grounded questions specific to this opportunity
                job_grounded_questions.append({
                    "id": f"q_job_{posting.id[:8]}_tech",
                    "category": "technical",
                    "text": f"For the role of '{snapshot.title}' at {company}, how would your technical background and skills in {target_role} directly address the core requirements outlined in this vacancy?",
                    "tips": [
                        f"Directly address requirements mentioned in the job description for {snapshot.title}.",
                        "Reference concrete systems, tools, and architectures you have built.",
                        "Structure your technical answer highlighting measurable business outcomes.",
                    ],
                })
                job_grounded_questions.append({
                    "id": f"q_job_{posting.id[:8]}_sit",
                    "category": "situational",
                    "text": f"Imagine you are in your first 30 days as {snapshot.title} at {company}. What technical audit or proof-of-concept would you prioritize to deliver immediate value?",
                    "tips": [
                        "Outline a 30-day assessment strategy: codebase architecture, latency metrics, and test coverage.",
                        "Demonstrate collaborative communication with product and engineering leads.",
                        "Propose low-risk, high-impact improvements.",
                    ],
                })

    # Combine questions: prioritize job-grounded questions first if present
    all_candidates = job_grounded_questions + questions_pool

    # Filter by category if requested
    if category and category.lower() in {"technical", "behavioral", "situational"}:
        filtered = [q for q in all_candidates if q["category"] == category.lower()]
        if not filtered:
            filtered = all_candidates
    else:
        filtered = all_candidates

    # Select bounded count
    effective_count = max(1, min(count, 10))
    selected = filtered[:effective_count]

    result_questions = [
        InterviewQuestion(
            id=item["id"],
            text=item["text"],
            category=item["category"],
            role=target_role,
            tips=item.get("tips", []),
            rubric_criteria=list(RUBRIC_CRITERIA_NAMES),
        )
        for item in selected
    ]

    return result_questions, job_title


def _load_candidate_facts_summary(session: Session | None) -> list[dict[str, Any]]:
    """Load supported candidate facts for evidence alignment."""
    if session is None:
        return []
    try:
        facts = list(
            session.scalars(
                select(CandidateFact)
                .where(
                    CandidateFact.verification_state.in_([
                        FactVerificationState.USER_VERIFIED.value,
                        FactVerificationState.DOCUMENT_SUPPORTED.value,
                    ])
                )
                .order_by(CandidateFact.created_at.asc())
            )
        )
        summary: list[dict[str, Any]] = []
        for f in facts:
            val = f.value_json
            text_repr = ""
            if isinstance(val, dict):
                text_repr = " ".join(str(v) for v in val.values())
            elif isinstance(val, str):
                text_repr = val
            summary.append({
                "fact_id": f.id,
                "fact_type": f.fact_type,
                "text": text_repr.lower(),
                "state": f.verification_state,
            })
        return summary
    except Exception:
        return []


def evaluate_interview_answer(
    session: Session | None,
    question_id: str,
    question_text: str,
    category: str,
    candidate_answer: str,
    role: str = "AI Engineer",
    job_id: str | None = None,
    preferred_provider: str | None = None,
    reservation_token: str | None = None,
) -> InterviewEvaluation:
    """Evaluate candidate rehearsal answer against the 4-dimension objective rubric.

    In offline / deterministic mode (default), calculates score based on:
    1. Technical Depth (0–25): domain keyword density, architectural specifics, trade-off analysis.
    2. Clarity & Structure (0–25): formatting, STAR progression, word count appropriateness.
    3. Relevance to Role (0–25): alignment with question prompt and target role responsibilities.
    4. Evidence Grounding (0–25): verified candidate facts alignment and concrete claims.
    """
    clean_answer = candidate_answer.strip()
    target_role = _normalize_role(role)

    # Empty answer handling
    if not clean_answer:
        return InterviewEvaluation(
            question_id=question_id,
            score=0,
            category_scores={
                "technical_depth": 0,
                "clarity_structure": 0,
                "relevance": 0,
                "evidence_grounding": 0,
            },
            strengths=[],
            gaps=["No response was provided. A complete answer is required for evaluation."],
            suggestions=[
                "Draft a structured response following the STAR framework (Situation, Task, Action, Result) for behavioral questions or architectural trade-offs for technical questions."
            ],
            evidence_alignment={"matched_facts": [], "citations_count": 0, "alignment_score": 0},
            evaluation_mode="OFFLINE_MOCK",
            cost_usd=0.0,
        )

    words = re.findall(r"\b\w+\b", clean_answer.lower())
    word_count = len(words)
    answer_text_lower = clean_answer.lower()

    # Load candidate facts to check genuine evidence alignment
    facts_summary = _load_candidate_facts_summary(session)
    matched_facts: list[str] = []
    for f in facts_summary:
        fact_tokens = [t for t in re.findall(r"\b\w+\b", f["text"]) if len(t) > 3]
        if fact_tokens and any(t in answer_text_lower for t in fact_tokens[:5]):
            matched_facts.append(f["fact_id"])

    # 1. Technical Depth Scoring (0–25)
    tech_keywords = [
        "architecture", "latency", "throughput", "vector", "embedding", "rag", "bm25",
        "rrf", "fine-tuning", "prompt", "circuit breaker", "cache", "redis", "postgres",
        "database", "lease", "worker", "queue", "pipeline", "schema", "pydantic", "eval",
        "hallucination", "precision", "recall", "benchmark", "air-gap", "tradeoff", "trade-off",
        "scale", "failover", "idempotency", "token", "budget", "docker", "api", "fastapi"
    ]
    tech_matches = sum(1 for kw in tech_keywords if kw in answer_text_lower)
    # Scaled from 10 to 25 based on technical richness
    tech_depth = min(25, max(8, 10 + tech_matches * 2))

    # 2. Clarity & Structure Scoring (0–25)
    sentence_count = len([s for s in clean_answer.split('.') if s.strip()])
    star_keywords = [
        "situation", "task", "action", "result", "led to", "achieved", "impact",
        "measure", "challenge", "specifically", "first", "second", "finally",
        "when", "to optimize", "we balanced", "our approach", "in our"
    ]
    star_matches = sum(1 for kw in star_keywords if kw in answer_text_lower)
    has_paragraphs = "\n" in clean_answer
    length_score = 15 if word_count >= 60 else (12 if word_count >= 35 else 6)
    structure_bonus = (3 if has_paragraphs else 0) + (3 if sentence_count >= 2 else 0)
    clarity_structure = min(25, max(8, length_score + structure_bonus + min(7, star_matches * 2)))

    # 3. Relevance to Role Scoring (0–25)
    role_tokens = [t.lower() for t in re.findall(r"\b\w+\b", target_role)]
    role_matches = sum(1 for t in role_tokens if t in answer_text_lower)
    question_tokens = [t for t in re.findall(r"\b\w+\b", question_text.lower()) if len(t) > 4]
    q_matches = sum(1 for t in question_tokens if t in answer_text_lower)
    relevance = min(25, max(10, 12 + role_matches * 2 + min(10, q_matches * 2)))

    # 4. Evidence Grounding & Fact Alignment (0–25)
    has_quant = bool(re.search(r"\b\d+([.,]\d+)?(%|ms|s|x|k|usd|inr|users|qps|rpm)?\b", answer_text_lower))
    fact_score = min(10, len(matched_facts) * 3)
    evidence_grounding = min(25, max(8, 10 + (5 if has_quant else 0) + fact_score))

    # Total score (0–100)
    total_score = min(100, max(0, tech_depth + clarity_structure + relevance + evidence_grounding))

    # Synthesize genuine strengths
    strengths: list[str] = []
    if tech_matches >= 3:
        strengths.append(f"Demonstrated technical depth with concrete system concepts ({', '.join([k for k in tech_keywords if k in answer_text_lower][:3])}).")
    else:
        strengths.append("Provided a relevant baseline explanation addressing the prompt.")

    if star_matches >= 2 or has_paragraphs:
        strengths.append("Maintained clear structural organization and logical flow.")
    if has_quant:
        strengths.append("Incorporated quantitative metrics or measurable parameters to ground assertions.")
    if matched_facts:
        strengths.append(f"Aligned with {len(matched_facts)} verified or document-supported candidate facts.")

    if not strengths:
        strengths.append("Directly engaged with the interview prompt in a professional tone.")

    # Synthesize actionable gaps
    gaps: list[str] = []
    if word_count < 60:
        gaps.append(f"Response is relatively concise ({word_count} words); expand on operational trade-offs and decision rationale.")
    if not has_quant:
        gaps.append("Lacks specific quantitative metrics (e.g. latency in ms, throughput, error rate percentages, cost savings).")
    if tech_matches < 2 and category.lower() == "technical":
        gaps.append("Could incorporate deeper architectural specifics (e.g. storage layers, failure handling, caching).")
    if not matched_facts and facts_summary:
        gaps.append("Does not cite specific verified achievements or projects from your candidate profile.")

    if not gaps:
        gaps.append("Minor polish: consider discussing post-deployment observability and automated rollback strategies.")

    # Synthesize concrete suggestions
    suggestions: list[str] = []
    if category.lower() == "behavioral":
        suggestions.append("Apply the STAR method explicitly: clearly separate the Situation/Task from your personal Action and the final quantifiable Result.")
    else:
        suggestions.append("Highlight design trade-offs: explain why alternative architectural patterns were rejected in favor of your chosen approach.")

    if not has_quant:
        suggestions.append("Add 1–2 quantifiable impact points (e.g., 'reduced median latency from 450ms to 85ms while staying under budget').")

    return InterviewEvaluation(
        question_id=question_id,
        score=total_score,
        category_scores={
            "technical_depth": tech_depth,
            "clarity_structure": clarity_structure,
            "relevance": relevance,
            "evidence_grounding": evidence_grounding,
        },
        strengths=strengths[:4],
        gaps=gaps[:3],
        suggestions=suggestions[:3],
        evidence_alignment={
            "matched_facts": matched_facts,
            "citations_count": len(matched_facts),
            "alignment_score": min(100, len(matched_facts) * 25 + (30 if has_quant else 0)),
        },
        evaluation_mode="OFFLINE_MOCK",
        cost_usd=0.0,
    )
