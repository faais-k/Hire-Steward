"""Byte-level export contract captured before export decomposition."""
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.app.api.routes.data_portability import ExportBundleResponse
from backend.app.db.models import CandidateProfile, JobSource
from backend.app.services import data_portability

_CAPTURE = Path(__file__).parents[1] / "fixtures" / "export_round2_bytes"
_TIMESTAMP = datetime(2025, 1, 1, tzinfo=timezone.utc)


class FrozenExportClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return _TIMESTAMP.astimezone(tz) if tz is not None else _TIMESTAMP.replace(tzinfo=None)


def export_bytes(fixture, implementation):
    engine = create_engine("sqlite://")
    try:
        if fixture == "profile-and-source":
            CandidateProfile.__table__.create(engine)
            JobSource.__table__.create(engine)
        with Session(engine) as session:
            if fixture == "profile-and-source":
                session.add_all([
                    CandidateProfile(
                        id="default", name="Example Candidate", headline="Research Engineer",
                        summary="Evaluation and reproducibility", created_at=_TIMESTAMP,
                        updated_at=_TIMESTAMP,
                    ),
                    JobSource(
                        source_name="lever", display_name="Example board",
                        capability_status="NEEDS_REVIEW", is_enabled=False,
                        created_at=_TIMESTAMP, updated_at=_TIMESTAMP,
                    ),
                ])
                session.commit()
            with patch.object(implementation, "datetime", FrozenExportClock):
                bundle = implementation.export_dataset(session)
            return ExportBundleResponse.model_validate(bundle).model_dump_json().encode("utf-8")
    finally:
        engine.dispose()


@pytest.mark.parametrize("fixture", ["empty", "profile-and-source"])
def test_export_is_byte_identical_to_before_refactor(fixture):
    expected = (_CAPTURE / f"{fixture}.json").read_bytes()
    assert export_bytes(fixture, data_portability) == expected
