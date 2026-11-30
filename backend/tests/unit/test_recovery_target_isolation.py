import os
from pathlib import Path

import pytest

from backend.app.services import data_backup


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_published_recovery_evidence_stays_private(tmp_path):
    staged = tmp_path / "staged"
    staged.mkdir()
    staged.chmod(0o755)
    (staged / "document").write_bytes(b"synthetic evidence")
    destination = tmp_path / "recovered"
    data_backup._publish_recovered_evidence(staged, destination)
    assert destination.stat().st_mode & 0o777 == 0o700
    assert (destination / "document").read_bytes() == b"synthetic evidence"


@pytest.mark.parametrize(
    "target",
    [
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_workspace",
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_e2e",
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_test?dbname=jobpilot_workspace",
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_test?service=other",
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_test?hostaddr=192.0.2.1",
        "postgresql+psycopg://operator@db.invalid/jobpilot_test",
        "postgresql+psycopg:///jobpilot_test",
        "postgresql://operator@127.0.0.1/jobpilot_test",
    ],
)
def test_test_backup_rejects_ambiguous_or_unapproved_target_before_io(monkeypatch, tmp_path, target):
    monkeypatch.setenv("JOBPILOT_TEST_DATABASE_URL", target)
    monkeypatch.setattr(data_backup, "_run_postgres_cmd", lambda *a, **kw: pytest.fail("started a subprocess"))
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))

    with pytest.raises(ValueError, match="test database"):
        data_backup.create_workspace_backup(database_name="jobpilot_test", backup_root=tmp_path)


def test_unknown_full_restore_fails_before_reading_the_archive(monkeypatch, tmp_path):
    monkeypatch.setattr(data_backup, "_run_postgres_cmd", lambda *a, **kw: pytest.fail("started a subprocess"))

    with pytest.raises(PermissionError, match="not authorized"):
        data_backup.restore_to_target_database(tmp_path / "absent", "unknown_restore_target")


RECOVERY_TARGET = "hire_steward_recovery_" + "a" * 32


@pytest.mark.parametrize(
    "configured",
    [
        None,
        "postgresql+psycopg://operator@127.0.0.1/jobpilot_test",
        "postgresql+psycopg://operator@db.invalid/" + RECOVERY_TARGET,
        "postgresql+psycopg://operator@127.0.0.1/" + RECOVERY_TARGET + "?dbname=jobpilot_test",
    ],
)
def test_full_restore_requires_exact_loopback_dsn_before_reading_archive(
    monkeypatch, tmp_path, configured
):
    if configured is None:
        monkeypatch.delenv("JOBPILOT_RECOVERY_DATABASE_URL", raising=False)
    else:
        monkeypatch.setenv("JOBPILOT_RECOVERY_DATABASE_URL", configured)
    monkeypatch.setattr(data_backup, "_archive_path", lambda *a: pytest.fail("read archive"))
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))

    with pytest.raises(ValueError, match="JOBPILOT_RECOVERY_DATABASE_URL"):
        data_backup.restore_to_target_database(
            tmp_path / "backup", RECOVERY_TARGET, evidence_dir=tmp_path / "recovered"
        )


def test_full_restore_rejects_existing_evidence_output(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "JOBPILOT_RECOVERY_DATABASE_URL",
        f"postgresql+psycopg://operator@127.0.0.1/{RECOVERY_TARGET}",
    )
    evidence_dir = tmp_path / "existing"
    evidence_dir.mkdir()
    original = evidence_dir / "original.txt"
    original.write_text("existing contents", encoding="utf-8")
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))

    with pytest.raises(FileExistsError, match="evidence"):
        data_backup.restore_to_target_database(
            tmp_path / "backup", RECOVERY_TARGET, evidence_dir=evidence_dir
        )
    assert original.read_text(encoding="utf-8") == "existing contents"


def test_full_restore_rejects_non_synthetic_archive_before_database(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "JOBPILOT_RECOVERY_DATABASE_URL",
        f"postgresql+psycopg://operator@127.0.0.1/{RECOVERY_TARGET}",
    )
    (tmp_path / "backup_manifest.json").write_text(
        '{"format_version":"hire-steward-data-backup-v2-etm","source_database":"jobpilot_workspace"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))

    with pytest.raises(PermissionError, match="synthetic"):
        data_backup.restore_to_target_database(
            tmp_path, RECOVERY_TARGET, evidence_dir=tmp_path.parent / f"{tmp_path.name}-recovered"
        )


def test_backup_without_explicit_database_cannot_use_ambient_configuration(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://operator@127.0.0.1/jobpilot_workspace")
    monkeypatch.setattr(data_backup, "get_default_evidence_dir", lambda: pytest.fail("resolved private data path"))

    with pytest.raises(ValueError, match="explicit database"):
        data_backup.create_workspace_backup()


def test_backup_rejects_nested_destination_before_database_io(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBPILOT_TEST_DATABASE_URL", "postgresql+psycopg://operator@127.0.0.1/jobpilot_test")
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))
    evidence = tmp_path / "evidence"
    with pytest.raises(ValueError, match="outside the evidence source"):
        data_backup.create_workspace_backup("jobpilot_test", evidence, evidence / "nested")


def test_old_database_name_override_cannot_retarget_tests(monkeypatch, tmp_path):
    monkeypatch.setenv("JOBPILOT_TEST_DATABASE_URL", "postgresql+psycopg://operator@127.0.0.1/jobpilot_test")
    monkeypatch.setenv("JOBPILOT_TEST_DATABASE_NAME", "unexpected")
    monkeypatch.setattr(data_backup, "create_engine", lambda *a, **kw: pytest.fail("built an engine"))
    with pytest.raises(ValueError, match="dedicated test database"):
        data_backup.create_workspace_backup(database_name="jobpilot_test", backup_root=tmp_path)


def test_archive_decoding_rejects_database_connection_arguments(monkeypatch):
    monkeypatch.setattr(data_backup.subprocess, "run", lambda *a, **kw: pytest.fail("started a subprocess"))
    with pytest.raises(ValueError, match="offline"):
        data_backup._run_postgres_cmd(
            "pg_restore", ["--data-only", "--file=-", "--dbname=unexpected"], container_name="irrelevant", stdout=None
        )


@pytest.mark.parametrize("filename", ["../outside.dump", "nested/../../outside.dump", "..\\outside.dump", "C:/outside.dump"])
def test_backup_manifest_file_cannot_resolve_outside_archive(tmp_path, filename):
    manifest = {
        "format_version": data_backup.BACKUP_FORMAT_VERSION,
        "database_dump": {"filename": filename},
        "evidence_storage": {"files": []},
    }

    with pytest.raises(ValueError, match="backup-relative path"):
        data_backup.verify_backup_authenticity(Path(tmp_path), manifest)
