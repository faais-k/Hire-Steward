from hashlib import sha256
import logging
from pathlib import Path

import pytest

from backend.app.adapters.github_evidence import GitHubEvidenceClient
from backend.app.domain.candidate_evidence import CandidateEvidenceError
from backend.app.logging_config import RedactingFormatter
from backend.app.services.evidence_source_scan import read_scanned_file, scan_folder
from backend.app.services.document_parser import DOCUMENT_EXTRACTOR_REPOSITORY, parse_document_file


def test_scan_excludes_restricted_names_and_refuses_old_signature(tmp_path: Path) -> None:
    (tmp_path / "Credentials.md").write_text("non-evidence", encoding="utf-8")
    (tmp_path / "company").mkdir()
    (tmp_path / "company" / "README.md").write_text("non-evidence", encoding="utf-8")
    file = tmp_path / "Overview.md"
    file.write_text("Practice evidence", encoding="utf-8")
    scan = scan_folder(tmp_path, {".md"})
    assert scan.complete
    assert [entry.relative_path for entry in scan.files] == ["Overview.md"]
    content, digest = read_scanned_file(tmp_path, scan.files[0])
    assert sha256(content).hexdigest() == digest
    file.write_text("Replaced evidence with a different length", encoding="utf-8")
    with pytest.raises(ValueError, match="CANDIDATE_CHANGED"):
        read_scanned_file(tmp_path, scan.files[0])


def test_repository_passages_preserve_original_coordinate_text() -> None:
    content = b"def greet():\n    return 'hello'\n"
    parsed = parse_document_file("module.py", content, extractor_version=DOCUMENT_EXTRACTOR_REPOSITORY)
    assert parsed.metadata["format"] == "repository_code"
    assert parsed.sections[0].heading == "greet · Lines 1–2"
    assert content[parsed.sections[0].byte_start:parsed.sections[0].byte_end].decode() == parsed.sections[0].text


def test_repository_manifest_reports_declarations_without_claiming_experience() -> None:
    manifest = b'[project]\ndependencies = ["fastapi>=1", "uvicorn[standard]"]\n'
    parsed = parse_document_file("pyproject.toml", manifest, extractor_version=DOCUMENT_EXTRACTOR_REPOSITORY)
    assert parsed.metadata["declared_dependencies"] == ["fastapi", "uvicorn"]
    assert parsed.metadata["format"] == "repository_code"


def test_repository_requests_are_redacted_in_application_logs() -> None:
    url = "https://api.github.com/repos/owner/repository/git/blobs/abcd"
    token = "github_pat_" + "x" * 40
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "%s %s", (url, token), None)
    message = RedactingFormatter().format(record)
    assert url not in message and token not in message


def test_private_repository_requires_exact_configuration_before_transport(monkeypatch) -> None:
    monkeypatch.delenv("EVIDENCE_GITHUB_PRIVATE_TOKEN", raising=False)
    monkeypatch.delenv("EVIDENCE_GITHUB_PRIVATE_REPOSITORIES", raising=False)
    with pytest.raises(CandidateEvidenceError) as exc:
        GitHubEvidenceClient().read_registered_revision("owner/allowed", ["README.md"], private=True, previous=None)
    assert exc.value.code == "GITHUB_PRIVATE_AUTHORIZATION_REQUIRED"
