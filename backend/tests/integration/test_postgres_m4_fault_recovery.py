"""PostgreSQL Integration & Fault Recovery Drills for Milestone 4.

Verifies against real PostgreSQL (jobpilot_test):
1. PostgreSQL durable queue: FOR UPDATE SKIP LOCKED, lease fencing tokens,
   exponential backoff with jitter, bounded retries, and permanent failure transitions.
2. SQLite vector sync rebuild drill: index reconstruction from PostgreSQL
   authoritative CandidateFact records via VectorSyncService.rebuild_from_postgres(),
   wipe corruption simulation, and automated index self-healing.
3. Document storage path traversal defenses: relative_to root boundary validation,
   rejection of directory escape payloads (../), and end-to-end HTTP rejection.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.adapters.storage import EvidenceStorage
from backend.tests.evidence_fixtures import attach_text_source
from backend.app.db.models import (
    BackgroundTask,
    BackgroundTaskRun,
    CandidateDocument,
    CandidateFact,
)
from backend.app.domain.candidate_evidence import (
    CandidateEvidenceError,
    FactVerificationState,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.background_worker import (
    LeaseFencingError,
    TaskRunStatus,
    TaskStatus,
    claim_next_task,
    complete_task,
    enqueue_task,
    fail_task,
)
from backend.app.services.candidate_evidence import (
    create_document,
    create_fact,
    reject_fact,
    verify_fact,
)
from backend.app.services.vector_store import (
    PersistentVectorStore,
    VectorSyncService,
)
from backend.tests.integration.conftest import PostgresDatabase, local_headers, upgrade

pytestmark = pytest.mark.postgres


def test_postgres_durable_queue_exponential_backoff_and_retry(
    postgres_database: PostgresDatabase,
) -> None:
    """Verify durable queue exponential backoff, jitter, retry bounds, and permanent failure on PostgreSQL."""
    upgrade(postgres_database)
    factory = postgres_database.session_factory

    # 1. Enqueue task configured for 3 max attempts and 5-second backoff base
    with factory() as session:
        task, _ = enqueue_task(
            session,
            task_type="RESUME_PARSE",
            payload={"doc_id": "test-doc-123"},
            max_attempts=3,
            backoff_base_seconds=5,
            priority=50,
        )
        session.commit()
        task_id = task.id

    # 2. Worker 1 claims task -> attempt 1
    with factory() as session:
        claimed1, token1 = claim_next_task(
            session, worker_id="worker-1", lease_duration_seconds=30
        )
        session.commit()
        assert claimed1 is not None
        assert claimed1.id == task_id
        assert claimed1.status == TaskStatus.RUNNING.value
        assert claimed1.attempts_count == 1
        assert token1 is not None

    # 3. Task fails on attempt 1 -> fail_task applies exponential backoff
    with factory() as session:
        failed1 = fail_task(
            session,
            task_id=task_id,
            lease_token=token1,
            worker_id="worker-1",
            error="Connection timeout to parsing service",
            duration_ms=250,
        )
        session.commit()
        assert failed1 is True

        t1 = session.get(BackgroundTask, task_id)
        assert t1.status == TaskStatus.PENDING.value
        assert t1.attempts_count == 1
        assert t1.lease_token is None
        assert t1.last_error == "Connection timeout to parsing service"
        # Verify scheduled_at has backoff delay: base * 2^0 + jitter (between 5.1 and 6.5s)
        delay1 = (t1.scheduled_at - t1.updated_at).total_seconds()
        assert 5.0 <= delay1 <= 7.0

        runs1 = list(
            session.scalars(
                select(BackgroundTaskRun).where(BackgroundTaskRun.task_id == task_id)
            )
        )
        assert len(runs1) == 1
        assert runs1[0].attempt_number == 1
        assert runs1[0].status == TaskRunStatus.FAILED.value
        assert runs1[0].worker_id == "worker-1"

    # 4. Advance scheduled_at to past to simulate backoff window elapsing
    with factory() as session:
        t = session.get(BackgroundTask, task_id)
        t.scheduled_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    # 5. Worker 2 claims task -> attempt 2
    with factory() as session:
        claimed2, token2 = claim_next_task(
            session, worker_id="worker-2", lease_duration_seconds=30
        )
        session.commit()
        assert claimed2 is not None
        assert claimed2.id == task_id
        assert claimed2.attempts_count == 2
        assert token2 != token1

    # 6. Task fails on attempt 2 -> fail_task applies second exponential backoff
    with factory() as session:
        failed2 = fail_task(
            session,
            task_id=task_id,
            lease_token=token2,
            worker_id="worker-2",
            error="Memory pressure during OCR extraction",
            duration_ms=450,
        )
        session.commit()
        assert failed2 is True

        t2 = session.get(BackgroundTask, task_id)
        assert t2.status == TaskStatus.PENDING.value
        assert t2.attempts_count == 2
        # Verify scheduled_at has 2nd backoff delay: base * 2^1 + jitter (between 10.1 and 11.5s)
        delay2 = (t2.scheduled_at - t2.updated_at).total_seconds()
        assert 10.0 <= delay2 <= 12.0

    # 7. Advance scheduled_at again for 3rd attempt
    with factory() as session:
        t = session.get(BackgroundTask, task_id)
        t.scheduled_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    # 8. Worker 3 claims task -> attempt 3 (max_attempts reached)
    with factory() as session:
        claimed3, token3 = claim_next_task(
            session, worker_id="worker-3", lease_duration_seconds=30
        )
        session.commit()
        assert claimed3 is not None
        assert claimed3.id == task_id
        assert claimed3.attempts_count == 3

    # 9. Task fails on 3rd attempt -> transitions permanently to FAILED
    with factory() as session:
        failed3 = fail_task(
            session,
            task_id=task_id,
            lease_token=token3,
            worker_id="worker-3",
            error="Permanent corrupt document header",
            duration_ms=120,
        )
        session.commit()
        assert failed3 is True

        t3 = session.get(BackgroundTask, task_id)
        assert t3.status == TaskStatus.FAILED.value
        assert t3.finished_at is not None
        assert t3.lease_token is None

        # Verify all 3 task runs are recorded in order
        runs = list(
            session.scalars(
                select(BackgroundTaskRun)
                .where(BackgroundTaskRun.task_id == task_id)
                .order_by(BackgroundTaskRun.attempt_number.asc())
            )
        )
        assert len(runs) == 3
        assert [r.attempt_number for r in runs] == [1, 2, 3]
        assert [r.worker_id for r in runs] == ["worker-1", "worker-2", "worker-3"]
        assert all(r.status == TaskRunStatus.FAILED.value for r in runs)

    # 10. Verify queue is now exhausted (no pending runnable tasks)
    with factory() as session:
        claimed_empty, _ = claim_next_task(session, worker_id="worker-1")
        assert claimed_empty is None


def test_postgres_vector_sync_rebuild_from_postgres_drill(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    """Verify Chroma vector rebuild and recovery using canonical PostgreSQL facts."""
    upgrade(postgres_database)
    factory = postgres_database.session_factory

    # Initialize persistent vector store and sync service
    vector_dir = tmp_path / "chroma_pg_drill"
    store = PersistentVectorStore(storage_dir=vector_dir)
    sync_service = VectorSyncService(vector_store=store)

    # 1. Populate real PostgreSQL CandidateFact records with distinct states
    with factory() as session:
        # Verified skill fact
        f1 = create_fact(
            session,
            fact_type="SKILL",
            value={"name": "PostgreSQL High Availability", "level": "Expert"},
        )
        storage = EvidenceStorage(EvidenceSettings(storage_root=tmp_path / "evidence"))
        attach_text_source(session, storage, f1.id, "PostgreSQL High Availability")
        verify_fact(session, f1.id, storage)

        # Document-supported employment fact
        f2 = create_fact(
            session,
            fact_type="EMPLOYMENT",
            value={"title": "Principal SRE", "employer": "Reliability Labs Inc"},
        )
        f2.verification_state = FactVerificationState.DOCUMENT_SUPPORTED.value
        session.commit()

        # Unreviewed project fact (must NOT be indexed)
        f3 = create_fact(
            session,
            fact_type="PROJECT",
            value={"name": "Distributed Lease Fencing Engine"},
        )
        session.commit()

        # Rejected education fact (must NOT be indexed)
        f4 = create_fact(
            session,
            fact_type="EDUCATION",
            value={"institution": "Outdated Institute"},
        )
        reject_fact(session, f4.id)

        fact1_id = f1.id
        fact2_id = f2.id
        fact3_id = f3.id
        fact4_id = f4.id

    # 2. Execute full rebuild drill from PostgreSQL authoritative state
    with factory() as session:
        rebuilt_count = sync_service.rebuild_from_postgres(session)
        assert rebuilt_count == 2
        assert store.count() == 2

        # Verify only USER_VERIFIED and DOCUMENT_SUPPORTED facts were indexed
        indexed_items = store.get()
        assert set(indexed_items["ids"]) == {fact1_id, fact2_id}
        assert fact3_id not in indexed_items["ids"]
        assert fact4_id not in indexed_items["ids"]

    # 3. Verify semantic similarity query against indexed PostgreSQL facts
    results = store.query(query_texts=["PostgreSQL High Availability"], n_results=2)
    assert len(results["ids"][0]) >= 1
    assert results["ids"][0][0] == fact1_id

    # 4. Simulate catastrophic vector store index wipe / corruption drill
    store.wipe()
    assert store.count() == 0

    # 5. Execute automated self-healing recovery drill against PostgreSQL
    with factory() as session:
        recovered = sync_service.check_and_recover_index(session)
        assert recovered is True
        assert store.count() == 2

        # Verify 100% data fidelity restored after wipe
        restored_items = store.get()
        assert set(restored_items["ids"]) == {fact1_id, fact2_id}

        # Verify search query succeeds with identical results
        recovered_results = store.query(query_texts=["Principal SRE Reliability"], n_results=2)
        assert len(recovered_results["ids"][0]) >= 1
        assert recovered_results["ids"][0][0] == fact2_id


def test_postgres_document_storage_path_traversal_defenses(
    postgres_database: PostgresDatabase,
    tmp_path: Path,
) -> None:
    """Verify document storage path traversal defenses on real filesystem with PostgreSQL metadata."""
    upgrade(postgres_database)
    storage_root = tmp_path / "safe_storage_root"
    settings = EvidenceSettings(
        storage_root=storage_root,
        max_version_bytes=1024,
        max_total_bytes=10240,
    )
    storage = EvidenceStorage(settings)
    storage.initialize()

    # 1. Direct path traversal attempts through storage adapter
    malicious_keys = [
        "../escaped_file.txt",
        "../../etc/passwd",
        "subdir/../../../root_escape.bin",
        "staging/../../private.key",
    ]

    for key in malicious_keys:
        with pytest.raises(CandidateEvidenceError) as exc_info:
            storage._path(key)
        assert exc_info.value.code == "EVIDENCE_STORAGE_INTEGRITY_ERROR"
        assert exc_info.value.status_code == 503

    # 2. Legitimate relative path within root succeeds
    safe_path = storage._path("documents/valid_evidence.pdf")
    assert safe_path.is_relative_to(storage_root)
    assert not safe_path.exists()  # Not created yet, but resolved safely

    # 3. End-to-end API path traversal defense with PostgreSQL session
    app = create_app(
        session_factory=postgres_database.session_factory,
        evidence_settings=settings,
    )
    client = TestClient(app)

    # Create candidate document in PostgreSQL
    with postgres_database.session_factory() as session:
        doc = create_document(session, "Resume Traversal Test")
        doc_id = doc.id

    # Attempt version upload with path traversal header
    traversal_upload = client.post(
        f"/api/v1/documents/{doc_id}/versions",
        headers={
            **local_headers(),
            "content-type": "text/plain",
            "x-original-filename": "../../../traversal_exploit.txt",
        },
        content=b"Valid plain text payload",
    )
    assert traversal_upload.status_code == 422
    assert traversal_upload.json() == {"detail": "INVALID_DOCUMENT_CONTENT"}

    # Confirm zero files written outside storage root
    parent_files = list(storage_root.parent.glob("*traversal*"))
    assert len(parent_files) == 0
