"""PostgreSQL lexical candidates and Chroma ranking for canonical job snapshots."""

from itertools import batched
import logging
import re

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql import CompoundSelect

from backend.app.db.models import EmployerSubscription, JobPosting, JobPostingSnapshot
from backend.app.domain.job_matching import extract_requirements_from_snapshot
from backend.app.services.vector_store import (
    FactRecord, PersistentVectorStore, VectorIndexDamaged, VectorIndexUnavailable, get_default_vector_store_dir,
)


logger = logging.getLogger(__name__)
job_vector_store = PersistentVectorStore(get_default_vector_store_dir() / "job-search", collection_name="jobs")


def job_search_document(snapshot: JobPostingSnapshot, employer: str) -> str:
    required, preferred, _, _ = extract_requirements_from_snapshot(
        snapshot.lists_json, snapshot.description_plain, snapshot.workplace_type, snapshot.location,
    )
    return "\n".join(filter(None, (
        snapshot.title, employer, snapshot.location, snapshot.team, snapshot.department, snapshot.description_plain,
        *(requirement.text for requirement in required),
        *(requirement.text for requirement in preferred),
    )))


def job_vector_scores(query: str, corpus: dict[str, str], snapshot_ids: dict[str, str]) -> dict[str, float]:
    if not query or not corpus:
        return {}
    records = {
        key: (document[:16_000], {"posting_id": key, "snapshot_id": snapshot_ids[key]})
        for key, document in corpus.items()
    }
    try:
        with job_vector_store._lock:
            try:
                job_vector_store.reconcile(records, prune=False)
            except VectorIndexDamaged:
                job_vector_store.quarantine()
                job_vector_store.reconcile(records, prune=False)
            scores = {}
            for group in batched(records, 256):
                result = job_vector_store.query(query_texts=[query], ids=list(group), n_results=len(group))
                for key, document, meta, distance in zip(
                    result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0],
                ):
                    if (
                        key in records and document == records[key][0] and isinstance(meta, dict)
                        and meta.get("snapshot_id") == snapshot_ids[key]
                    ):
                        scores[key] = max(-1.0, min(1.0, 1.0 - distance))
            return scores
    except VectorIndexUnavailable:
        logger.warning("Local job vectors unavailable. Using lexical and skill ranking")
        return {}


def rebuild_job_vectors(session: Session) -> int:
    newest = aliased(JobPostingSnapshot)
    latest = (
        select(newest.id)
        .where(newest.posting_id == JobPosting.id)
        .order_by(newest.captured_at.desc(), newest.id)
        .limit(1)
        .correlate(JobPosting)
        .scalar_subquery()
    )
    query = (
        select(JobPostingSnapshot, EmployerSubscription.employer_handle)
        .select_from(JobPosting)
        .join(EmployerSubscription, EmployerSubscription.id == JobPosting.subscription_id)
        .join(JobPostingSnapshot, JobPostingSnapshot.id == latest)
    )
    with job_vector_store._lock:
        records: dict[str, FactRecord] = {
            snapshot.posting_id: (
                job_search_document(snapshot, employer)[:16_000],
                {"posting_id": snapshot.posting_id, "snapshot_id": snapshot.id},
            )
            for snapshot, employer in session.execute(query)
        }
        try:
            job_vector_store.reconcile(records)
        except VectorIndexDamaged:
            job_vector_store.quarantine()
            job_vector_store.reconcile(records)
        return len(records)


def indexed_job_ids(query: str) -> CompoundSelect[tuple[str]] | None:
    """Return the PostgreSQL candidate query, or use exact text matching for punctuation alone."""
    words = dict.fromkeys(re.findall(r"[^\W_]+", query.lower()))
    if not words:
        return None

    # Only alphanumeric terms enter the tsquery grammar. The resulting value is bound by SQLAlchemy.
    terms = " | ".join(f"'{word}':*" for word in words)
    tsquery = func.to_tsquery(literal_column("'pg_catalog.simple'::pg_catalog.regconfig"), terms)

    snapshot = JobPostingSnapshot
    newer = aliased(snapshot)
    latest_id = (
        select(newer.id)
        .where(newer.posting_id == snapshot.posting_id)
        .order_by(newer.captured_at.desc(), newer.id)
        .limit(1)
        .correlate(snapshot)
        .scalar_subquery()
    )
    snapshot_lexemes = func.hire_steward_snapshot_lexemes(
        snapshot.title, snapshot.location, snapshot.team, snapshot.department,
        snapshot.lists_json, snapshot.description_plain,
    )
    snapshot_matches = select(snapshot.posting_id).where(
        snapshot_lexemes.bool_op("@@")(tsquery),
        snapshot.id == latest_id,
    )

    employers = EmployerSubscription
    employer_lexemes = func.hire_steward_job_lexemes(employers.employer_handle)
    employer_matches = (
        select(JobPosting.id)
        .join(employers, JobPosting.subscription_id == employers.id)
        .where(employer_lexemes.bool_op("@@")(tsquery))
    )
    return snapshot_matches.union(employer_matches)
