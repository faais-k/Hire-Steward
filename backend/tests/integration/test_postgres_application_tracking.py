"""Application tracking with independently loaded PostgreSQL sessions."""

import pytest

from backend.app.domain.application_tracking import (
    ConcurrencyConflictError,
    SubmissionConfirmRequest,
    TrackJobRequest,
    compute_content_sha256,
)
from backend.app.domain.job_posting import UserJobIntake
from backend.app.services.application_tracking import (
    build_application_detail_view,
    confirm_application_submission,
    get_tracked_application,
    save_or_track_job,
)
from backend.app.services.job_discovery import create_user_job_intake
from backend.tests.integration.conftest import upgrade


@pytest.mark.postgres
def test_stale_confirmation_cannot_replace_frozen_application(postgres_database):
    upgrade(postgres_database)
    factory = postgres_database.session_factory
    with factory() as setup:
        posting, _ = create_user_job_intake(
            setup,
            UserJobIntake(
                title="Portfolio analyst",
                employer_name="Example employer",
                description_plain="Prepare analytics reports and maintain the portfolio records.",
            ),
        )
        saved = save_or_track_job(setup, TrackJobRequest(job_posting_id=posting.id))
        application_id = saved.id
        version = saved.version

    with factory() as stale, factory() as winner:
        stale_row = get_tracked_application(stale, application_id)
        confirm_application_submission(
            winner,
            application_id,
            SubmissionConfirmRequest(resume_markdown="# Original confirmation", expected_version=version),
        )
        assert stale_row.version == version
        with pytest.raises(ConcurrencyConflictError):
            confirm_application_submission(
                stale,
                application_id,
                SubmissionConfirmRequest(resume_markdown="# Stale confirmation", expected_version=version),
            )

    with factory() as check:
        row = get_tracked_application(check, application_id)
        assert row.version == version + 1
        assert row.submitted_resume_snapshot == "# Original confirmation"
        assert row.submitted_resume_sha256 == compute_content_sha256("# Original confirmation")
        audit = build_application_detail_view(check, row).status_history
        assert [event.to_status for event in audit].count("APPLIED") == 1
