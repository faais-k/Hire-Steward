from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.app.db.models import (
    DiscoveryRun, EmployerSubscription, JobIdentityAlias, JobPosting, JobSource, TrackedApplication, WorkspaceIdentity,
)
from backend.tests.integration.conftest import upgrade


@pytest.mark.postgres
def test_stage1_upgrade_backfills_isolated_postings_and_preserves_historical_packets(postgres_database):
    upgrade(postgres_database, "0026_browser_dispatches")
    factory = postgres_database.session_factory
    with factory.begin() as session:
        source = session.get(JobSource, "lever")
        assert source is not None
        for tenant in ("synthetic-one", "synthetic-two"):
            subscription_id, run_id, posting_id = (str(uuid4()) for _ in range(3))
            session.add(EmployerSubscription(id=subscription_id, source_name="lever", employer_handle=tenant))
            session.flush()
            session.add(DiscoveryRun(id=run_id, subscription_id=subscription_id, status="SUCCEEDED",
                                     finished_at=datetime.now(timezone.utc)))
            session.flush()
            session.add(JobPosting(id=posting_id, subscription_id=subscription_id, posting_id="same-native-id",
                                   current_raw_hash="a" * 64, last_seen_run_id=run_id))
            session.flush()
            session.add(TrackedApplication(id=str(uuid4()), job_posting_id=posting_id, status="APPLIED",
                                           submitted_resume_snapshot="Synthetic packet", submitted_resume_sha256=sha256(b"Synthetic packet").hexdigest()))

    upgrade(postgres_database)
    with factory() as session:
        identity = session.get(WorkspaceIdentity, 1).id
        aliases = session.scalars(select(JobIdentityAlias)).all()
        assert len({row.canonical_job_id for row in aliases}) == 2
        assert {row.state for row in aliases} == {"UNRESOLVED"}
        assert {row.workspace_id for row in aliases} == {identity}
        historical = session.scalars(select(TrackedApplication)).all()
        assert len(historical) == 2 and all(row.status == "APPLIED" for row in historical)
        assert {row.submitted_resume_sha256 for row in historical} == {sha256(b"Synthetic packet").hexdigest()}
    upgrade(postgres_database)
    with factory() as session:
        assert session.get(WorkspaceIdentity, 1).id == identity
