"""Unit tests for cross-platform evidence paths and docker backup command parity."""

import os
from pathlib import Path
import unittest.mock as mock
import pytest
from sqlalchemy.engine import URL

from backend.app.evidence_config import (
    EvidenceSettings,
    _get_platform_data_dir,
    get_default_evidence_dir,
    evidence_settings_from_environment,
)
from backend.app.services.data_backup import (
    _get_platform_data_dir as backup_get_platform_data_dir,
    get_default_evidence_dir as backup_get_default_evidence_dir,
    _run_postgres_cmd,
)


def test_get_platform_data_dir_prefers_localappdata(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "C:\\CustomAppData")
    monkeypatch.setenv("XDG_DATA_HOME", "/custom/xdg")
    assert _get_platform_data_dir() == Path("C:\\CustomAppData")
    assert backup_get_platform_data_dir() == Path("C:\\CustomAppData")


def test_get_platform_data_dir_falls_back_to_xdg(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "/custom/xdg")
    assert _get_platform_data_dir() == Path("/custom/xdg")
    assert backup_get_platform_data_dir() == Path("/custom/xdg")


def test_get_platform_data_dir_os_defaults(monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    if os.name == "nt":
        assert _get_platform_data_dir() == Path.home() / "AppData" / "Local"
    else:
        assert _get_platform_data_dir() == Path.home() / ".local" / "share"


def test_get_default_evidence_dir_uses_explicit_env(monkeypatch, tmp_path):
    target = tmp_path / "explicit_evidence"
    monkeypatch.setenv("EVIDENCE_STORAGE_ROOT", str(target))
    assert get_default_evidence_dir() == target.resolve()
    assert backup_get_default_evidence_dir() == target.resolve()


def test_evidence_settings_from_environment_uses_platform_fallback(monkeypatch, tmp_path):
    monkeypatch.delenv("EVIDENCE_STORAGE_ROOT", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData"))
    settings = evidence_settings_from_environment()
    assert isinstance(settings, EvidenceSettings)
    expected = (tmp_path / "AppData" / "HireSteward" / "workspace" / "evidence").resolve()
    assert settings.storage_root == expected


def test_connected_dump_does_not_fall_back_to_another_network_namespace():
    from subprocess import PIPE

    url = URL.create(
        "postgresql+psycopg", username="jobpilot", password="disposable-test-value",
        host="127.0.0.1", port=5432, database="jobpilot_test",
    )
    with mock.patch("shutil.which", return_value=None), mock.patch("subprocess.run") as run:
        with pytest.raises(RuntimeError, match="Install pg_dump locally"):
            _run_postgres_cmd("pg_dump", ["-Fc"], container_name="test-pg-container", url=url, stdout=PIPE)
    run.assert_not_called()


def test_docker_archive_decoding_has_no_database_arguments_or_password(monkeypatch):
    from subprocess import PIPE

    monkeypatch.setenv("PGPASSWORD", "ambient-configuration")
    with mock.patch("shutil.which", return_value=None), mock.patch("subprocess.run") as run:
        source = mock.Mock()
        _run_postgres_cmd(
            "pg_restore", ["--data-only", "--file=-"], container_name="test-pg-container", stdin=source, stdout=PIPE,
        )

    assert run.call_args.args[0] == [
        "docker", "exec", "-i", "test-pg-container", "pg_restore", "--data-only", "--file=-",
    ]
    assert run.call_args.kwargs["stdin"] is source
    assert "PGPASSWORD" not in run.call_args.kwargs["env"]


def test_local_dump_preserves_explicit_endpoint(monkeypatch):
    from subprocess import PIPE

    url = URL.create(
        "postgresql+psycopg", username="jobpilot", host="127.0.0.1", port=5433, database="jobpilot_test"
    )
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")
    with mock.patch("shutil.which", return_value="/usr/bin/pg_dump"), mock.patch("subprocess.run") as run:
        _run_postgres_cmd("pg_dump", ["-Fc"], container_name="test-pg-container", url=url, stdout=PIPE)

    assert run.call_args.args[0] == [
        "/usr/bin/pg_dump", "-h", "127.0.0.1", "-p", "5433", "-U", "jobpilot", "-d", "jobpilot_test", "-w", "-Fc",
    ]
    assert "PGHOSTADDR" not in run.call_args.kwargs["env"]
