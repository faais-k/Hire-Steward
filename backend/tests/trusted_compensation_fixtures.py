"""Synthetic posting provenance for approval and replay tests without a network."""

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from backend.app.db.models import EmployerSubscription, JobPosting, JobPostingSnapshot, JobSource
from backend.app.db.test_target import LOOPBACK_HOSTS, POSTGRES_E2E_DATABASE, POSTGRES_TEST_DATABASE
from backend.app.domain.compensation_provenance import capture_ashby_compensation, hosted_posting_id


def seed_matching_posting_descriptions(session: Session, *postings: JobPosting) -> None:
    for posting in postings:
        snapshot = session.scalar(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == posting.id,
            JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
        ))
        if snapshot is None:
            session.add(JobPostingSnapshot(
                id=str(uuid4()), posting_id=posting.id, subscription_id=posting.subscription_id,
                run_id=posting.last_seen_run_id, source_raw_hash=posting.current_raw_hash, title="AI Engineer",
                workplace_type="remote", description_plain="Build and test reliable AI backend services.",
            ))
        else:
            snapshot.description_plain = "Build and test reliable AI backend services."


def seed_trusted_compensation(
    session: Session, posting_id: str, *, amount: int = 360_000,
) -> JobPostingSnapshot:
    """Attach synthetic evidence to an existing test posting, without changing its internal ID."""
    bind = session.get_bind()
    url = bind.engine.url if isinstance(bind, Connection) else bind.url
    if bind.dialect.name != "sqlite" and (
        bind.dialect.name != "postgresql" or url.host not in LOOPBACK_HOSTS
        or url.database not in (POSTGRES_TEST_DATABASE, POSTGRES_E2E_DATABASE)
    ):
        raise ValueError("Trusted fixture requires an isolated test database.")

    posting = session.get(JobPosting, posting_id)
    assert posting is not None, "Fixture requires an internal posting ID"
    subscription = session.get(EmployerSubscription, posting.subscription_id)
    assert subscription is not None
    snapshot = session.scalar(select(JobPostingSnapshot).where(
        JobPostingSnapshot.posting_id == posting_id,
        JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
    ))
    assert snapshot is not None
    now = datetime.now(timezone.utc)

    source = session.get(JobSource, "ashby")
    if source is None:
        source = JobSource(source_name="ashby", display_name="Ashby")
        session.add(source)
    source.capability_status = "VERIFIED_READ_ONLY"
    source.is_enabled = True
    source.terms_reviewed_at = now
    source.terms_review_reference = "Synthetic approved acquisition for regression testing"
    session.flush()

    subscription.source_name = "ashby"
    subscription.is_enabled = True
    board = subscription.employer_handle
    canonical_matches = hosted_posting_id(board, snapshot.canonical_url) == posting.posting_id
    if not canonical_matches:
        posting.posting_id = str(uuid5(NAMESPACE_URL, f"trusted-compensation-test:{posting.id}"))
    if not canonical_matches or not snapshot.workplace_type:
        url = f"https://jobs.ashbyhq.com/{board}/{posting.posting_id}"
        workplace = snapshot.workplace_type or "remote"
        content_hash = sha256(f"synthetic-ashby:{posting.current_raw_hash}:{url}:{workplace}".encode()).hexdigest()
        columns = {column.name: getattr(snapshot, column.name) for column in JobPostingSnapshot.__table__.columns}
        columns.update(
            id=str(uuid4()), source_raw_hash=content_hash, captured_at=now,
            canonical_url=url, apply_url=f"{url}/application", workplace_type=workplace,
        )
        snapshot = JobPostingSnapshot(**columns)
        session.add(snapshot)
        posting.current_raw_hash = content_hash

    posting.compensation_provenance = capture_ashby_compensation(
        board=board, posting_id=posting.posting_id, job_url=snapshot.canonical_url,
        raw_hash=posting.current_raw_hash, title=snapshot.title, description=snapshot.description_plain or "",
        compensation={"summaryComponents": [{
            "compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "INR",
            "minValue": amount, "maxValue": amount,
        }]},
        observed_at=now,
    )
    assert posting.compensation_provenance is not None
    session.flush()
    return snapshot


def review_frozen_test_packet(
    client: TestClient, plan: dict[str, Any], *, headers: dict[str, str],
) -> Response:
    """Record candidate review through the same endpoint the workbench uses."""
    return client.post(
        f"/api/v1/preparation/plan/{plan['plan_id']}/review", headers=headers,
        json={"packet_sha256": plan.get("packet_sha256") or plan["plan_hash"]},
    )
