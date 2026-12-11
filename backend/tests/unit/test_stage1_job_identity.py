from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from backend.app.db.models import DiscoveryRun, EmployerSubscription, JobPosting, JobSource
from backend.app.domain.job_posting import UserJobIntake
from backend.app.services.job_discovery import create_user_job_intake
from backend.app.services.job_identity import identity_from_reference, identity_view, observe_identity
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


def test_reference_requires_exact_provider_region_board_and_supported_variants():
    native = "00000000-1234-5678-9000-000000000000"
    url = f"https://jobs.lever.co/one/{native}"
    assert identity_from_reference(url) == identity_from_reference(url + "/apply?utm_campaign=feed")
    assert identity_from_reference(url) != identity_from_reference(url.replace("/one/", "/two/"))
    assert identity_from_reference(url) != identity_from_reference(url.replace("jobs.lever.co", "jobs.eu.lever.co"))
    assert identity_from_reference(f"https://jobs.ashbyhq.com/One/{native}") != identity_from_reference(f"https://jobs.ashbyhq.com/one/{native}")
    assert identity_from_reference(url + "?redirect=elsewhere") is None
    assert identity_from_reference(url.replace("jobs.lever.co", "jobs.lever.co.example.test")) is None


def test_authoritative_link_corroborates_a_manual_alias_without_merging_or_mutating_it():
    native = "00000000-1234-5678-9000-000000000000"
    url = f"https://jobs.lever.co/one/{native}"
    now = datetime.now(timezone.utc)
    engine = create_migrated_sqlite_engine()
    try:
        with Session(engine) as session, session.begin():
            manual, _ = create_user_job_intake(session, UserJobIntake(
                title="Engineer", description_plain="Build durable storage with a local engineering team.", canonical_url=url,
            ))
            original_alias = identity_view(session, manual.id)
            assert original_alias.state == "POSSIBLE" and original_alias.verified_match_id is None
            assert session.get(JobSource, "lever") is not None
            sub = EmployerSubscription(id=str(uuid4()), source_name="lever", employer_handle="one")
            session.add(sub)
            session.flush()
            run = DiscoveryRun(id=str(uuid4()), subscription_id=sub.id, status="SUCCEEDED", finished_at=now)
            session.add(run)
            session.flush()
            original = JobPosting(id=str(uuid4()), subscription_id=sub.id, posting_id=native,
                                  current_raw_hash="a" * 64, last_seen_run_id=run.id)
            session.add(original)
            session.flush()
            observe_identity(session, original, sub, url, url + "/apply", now, authoritative_witness="b" * 64)
            verified = identity_view(session, original.id)
            related = identity_view(session, manual.id)
            assert verified.state == "VERIFIED" and related.state == "POSSIBLE"
            assert related.verified_match_id == verified.canonical_job_id and related.related_posting_id == original.id
            assert related.canonical_job_id == original_alias.canonical_job_id != verified.canonical_job_id
            observe_identity(session, original, sub, url.replace("/one/", "/two/"), None, now, authoritative_witness="c" * 64)
            rejected = identity_view(session, original.id)
            assert rejected.state == "REJECTED" and rejected.canonical_job_id == verified.canonical_job_id
            assert identity_view(session, manual.id).verified_match_id is None
    finally:
        engine.dispose()
