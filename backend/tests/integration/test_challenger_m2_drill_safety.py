"""Live recovery and rollback checks inside the isolated PostgreSQL test database."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import secrets
from uuid import uuid4

import pytest
from psycopg.errors import ForeignKeyViolation

from backend.app.services import data_backup
from backend.tests.integration.conftest import PostgresDatabase, upgrade

pytestmark = pytest.mark.postgres


def _backup(database: PostgresDatabase, temporary_path: Path, passphrase: str | None = None) -> Path:
    return data_backup.create_workspace_backup(
        database_name="jobpilot_test",
        source_schema=database.schema,
        evidence_dir=temporary_path / "evidence",
        backup_root=temporary_path,
        passphrase=passphrase,
    )


def _assert_absent(database: PostgresDatabase, schema: str) -> None:
    with database.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT pg_catalog.to_regnamespace(%s)", (schema,)).scalar() is None


def test_live_recovery_drill_restores_archived_revision_and_upgrades_in_disposable_schema(
    postgres_database: PostgresDatabase, tmp_path: Path
) -> None:
    # The preceding revision predates the new settings column.
    archive_revision = "0012_expand_simulated_receipt"
    upgrade(postgres_database, archive_revision)
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    original = bytes(range(256))
    _record_blob(postgres_database, original)
    (evidence / "sample.bin").write_bytes(original)

    passphrase = secrets.token_hex(24)
    backup = _backup(postgres_database, tmp_path, passphrase)
    report = data_backup.execute_restore_drill(backup, passphrase=passphrase)

    assert report["drill_database"] == "jobpilot_test"
    assert report["drill_schema_cleaned"] is True
    assert report["manifest_authenticated"] is True
    assert report["restored_alembic_version"] == archive_revision
    assert report["alembic_head_verified"] is True
    assert report["restored_alembic_head"] != archive_revision
    assert report["table_counts_matched"] is True
    assert report["row_content_hashes_verified"] is True
    assert report["referential_integrity_verified"] is True
    assert report["evidence_files_verified"] == 1
    assert report["evidence_restored_and_verified"] is True
    assert report["evidence_blob_references_verified"] is True
    _assert_absent(postgres_database, report["drill_schema"])

    with postgres_database.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == archive_revision


@pytest.mark.parametrize("fault", ["wrong_revision", "wrong_count", "missing_table", "wrong_row_hash"])
def test_live_recovery_rolls_back_scratch_schema_after_archive_verification_failure(
    postgres_database: PostgresDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    upgrade(postgres_database)
    backup = _backup(postgres_database, tmp_path)
    manifest_path = backup / "backup_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dump = manifest["database_dump"]
    expected_error = "Table count mismatch"
    if fault == "wrong_revision":
        dump["alembic_version"] = "unavailable_test_revision"
        expected_error = "Alembic version mismatch"
    elif fault == "wrong_count":
        dump["table_counts"]["alembic_version"] = 2
    elif fault == "missing_table":
        dump["table_counts"].pop("alembic_version")
    else:
        dump.setdefault("table_content_sha256", {})["alembic_version"] = "0" * 64
        expected_error = "Table content hash mismatch"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    drill_id = uuid4()
    monkeypatch.setattr(data_backup, "uuid4", lambda: drill_id)
    with pytest.raises(ValueError, match=expected_error):
        data_backup.execute_restore_drill(backup)
    _assert_absent(postgres_database, f"hire_steward_drill_{drill_id.hex}")


def test_live_recovery_rejects_orphan_rows_enforcing_migrated_constraints(
    postgres_database: PostgresDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(postgres_database)
    with postgres_database.engine.begin() as connection:
        connection.exec_driver_sql(
            "ALTER TABLE compensation_preference_audits DROP CONSTRAINT fk_comp_pref_audit_preference"
        )
        connection.exec_driver_sql(
            "INSERT INTO compensation_preference_audits "
            "(preference_id, previous_amount, new_amount, currency, period, settings_version, actor_type, actor_id) "
            "VALUES (9999, 100000, 120000, 'INR', 'YEAR', 2, 'TEST', 'fixture')"
        )
    backup = _backup(postgres_database, tmp_path)

    drill_id = uuid4()
    monkeypatch.setattr(data_backup, "uuid4", lambda: drill_id)
    with pytest.raises(ForeignKeyViolation):
        data_backup.execute_restore_drill(backup)
    _assert_absent(postgres_database, f"hire_steward_drill_{drill_id.hex}")


def _record_blob(database: PostgresDatabase, content: bytes) -> None:
    with database.engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO candidate_document_blobs (content_hash, storage_key, byte_size, media_type) "
            "VALUES (%s, %s, %s, %s)",
            (hashlib.sha256(content).hexdigest(), "sample.bin", len(content), "application/octet-stream"),
        )


def test_live_recovery_rejects_missing_files_referenced_by_database(
    postgres_database: PostgresDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgrade(postgres_database)
    content = b"must be present in the backup"
    _record_blob(postgres_database, content)
    with pytest.raises(ValueError, match="evidence blob"):
        _backup(postgres_database, tmp_path)
    assert not any(tmp_path.glob("data_*"))

    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / "sample.bin").write_bytes(content)
    backup = _backup(postgres_database, tmp_path)
    manifest_path = backup / "backup_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["evidence_storage"].update(total_files=0, total_bytes=0, files=[])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    (backup / "evidence" / "sample.bin").unlink()

    drill_id = uuid4()
    monkeypatch.setattr(data_backup, "uuid4", lambda: drill_id)
    with pytest.raises(ValueError, match="evidence blob"):
        data_backup.execute_restore_drill(backup)
    _assert_absent(postgres_database, f"hire_steward_drill_{drill_id.hex}")
