"""Integration tests for resume parser and candidate evidence workflow (P0 Remediation)."""

import base64
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import shutil
import tempfile
from urllib.parse import quote
from uuid import uuid4
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes import candidate_profile as profile_routes
from backend.app.db.models import CandidateDocumentVersion, CandidateFactEvidence
from backend.app.evidence_config import EvidenceSettings
from backend.app.domain.candidate_evidence import CandidateEvidenceError, storage_key_for_hash
from backend.app.domain.data_portability import compute_bundle_checksum
from backend.app.main import create_app
from backend.app.services.candidate_evidence import facts_with_active_sources, github_evidence_source
from backend.tests.unit.test_document_parser import _build_synthetic_xlsx
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def client(tmp_path: Path):
    engine = create_migrated_sqlite_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = Path(tempfile.gettempdir()) / "hire-steward-parser-tests" / uuid4().hex
    settings = EvidenceSettings(storage_root=storage_root)
    with TestClient(create_app(session_factory=factory, evidence_settings=settings)) as client:
        yield client
    engine.dispose()
    shutil.rmtree(storage_root, ignore_errors=True)


def test_resume_parser_creates_document_and_extracts_sections_without_auto_facts(client: TestClient):
    content = "# Skills\nPython, FastAPI, SQLite\n\n# Experience\nSenior Backend Engineer at Acme Corp"
    resp = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "my_resume.md"},
        content=content.encode("utf-8"),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["document_id"] is not None
    assert data["document_version_id"] is not None
    assert data["sections_count"] >= 2
    # Verify no facts were automatically created
    facts_resp = client.get("/api/v1/facts", headers=local_headers())
    assert facts_resp.status_code == 200
    assert len(facts_resp.json()) == 0

    # Verify sections have byte offsets and suggestions
    skills_sec = next(s for s in data["sections"] if s.get("heading") == "Skills")
    assert skills_sec["suggested_fact_type"] == "SKILL"
    assert skills_sec["byte_start"] >= 0
    assert skills_sec["byte_end"] > skills_sec["byte_start"]

    exp_sec = next(s for s in data["sections"] if s.get("heading") == "Experience")
    assert exp_sec["suggested_fact_type"] == "EMPLOYMENT"


def test_unicode_filename_round_trips_through_both_artifact_downloads(client: TestClient):
    filename = "履歴書.txt"
    original = b"Python evidence\r\n"
    uploaded = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.txt", "x-filename-utf8": f"UTF-8''{quote(filename)}"},
        content=original,
    )
    assert uploaded.status_code == 200, uploaded.text
    parsed = uploaded.json()
    assert parsed["filename"] == filename
    path = f"/api/v1/profile/documents/{parsed['document_id']}/versions/{parsed['document_version_id']}"
    for endpoint, disposition, suffix in (
        ("original", "attachment", ""),
        ("text-artifact", "inline", ".txt"),
    ):
        downloaded = client.get(f"{path}/{endpoint}")
        assert downloaded.status_code == 200
        header = downloaded.headers["Content-Disposition"]
        assert header.startswith(f'{disposition}; filename="')
        assert header.isascii()
        assert header.endswith(f"filename*=UTF-8''{quote(filename + suffix)}")
        assert downloaded.content == (original if endpoint == "original" else b"Python evidence\n")


def test_saved_document_preview_preserves_utf8_coordinates_without_making_facts(client: TestClient):
    uploaded = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.md"},
        content="# Skills\r\nExemple café and PostgreSQL\r\n".encode(),
    )
    assert uploaded.status_code == 200
    document = uploaded.json()
    path = f"/api/v1/profile/documents/{document['document_id']}/versions/{document['document_version_id']}/preview"
    preview = client.get(path)
    assert preview.status_code == 200
    assert preview.headers["cache-control"] == "no-store"
    assert preview.json() == document
    assert client.get("/api/v1/facts").json() == []
    assert len(client.get("/api/v1/documents").json()) == 1
    assert len(client.get(f"/api/v1/documents/{document['document_id']}/versions").json()) == 1


def test_declared_evidence_source_is_version_bound_and_does_not_verify_facts(client: TestClient):
    headers = {**local_headers(), "x-filename": "portfolio.md", "x-evidence-source-classification": "PUBLIC"}
    uploaded = client.post("/api/v1/profile/parse-document", headers=headers, content=b"# Project\nSynthetic personal work")
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()
    assert document["metadata"]["declared_source_classification"] == "PUBLIC"
    path = f"/api/v1/profile/documents/{document['document_id']}/versions/{document['document_version_id']}/preview"
    assert client.get(path).json() == document
    assert client.get("/api/v1/facts").json() == []

    legacy = client.post("/api/v1/profile/parse-document", headers=local_headers(), content=b"Unclassified synthetic evidence")
    assert legacy.status_code == 200, legacy.text
    assert "declared_source_classification" not in legacy.json()["metadata"]


@pytest.fixture
def public_github(client: TestClient, monkeypatch):
    monkeypatch.setenv("EVIDENCE_GITHUB_REPOSITORIES", "FixtureOwner/Project,FixtureOwner/Swarm-Lens")
    fixture = {
        "readme": "# Project\r\nSynthetic café README.\r\n".encode(),
        "sha": "1" * 40,
        "private": False,
        "status": 200,
        "calls": [],
    }

    def github(request: httpx.Request) -> httpx.Response:
        fixture["calls"].append(request)
        assert request.url.host == "api.github.com"
        assert request.url.scheme == "https"
        assert request.method == "GET"
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        root = "/repos/FixtureOwner/Project"
        if request.url.path == root:
            return httpx.Response(fixture["status"], json={
                "full_name": "FixtureOwner/Project",
                "private": fixture["private"],
                "visibility": "private" if fixture["private"] else "public",
            }, headers={"Location": "http://127.0.0.1:9000/"})
        if request.url.path == f"{root}/commits":
            assert dict(request.url.params) == {"per_page": "1"}
            return httpx.Response(200, json=[{"sha": fixture["sha"], "commit": {"tree": {"sha": "a" * 40}}}])
        if artifact := fixture.get("file"):
            blob = hashlib.sha1(f"blob {len(artifact)}\0".encode() + artifact, usedforsecurity=False).hexdigest()
            path = request.url.path.removeprefix(root)
            if path == f"/git/trees/{'a' * 40}":
                return httpx.Response(200, json={"sha": "a" * 40, "truncated": False, "tree": [
                    {"path": "portfolio.md", "type": "blob", "mode": "100644", "sha": blob, "size": len(artifact)},
                ]})
            if path == f"/git/blobs/{blob}":
                return httpx.Response(200, json={"sha": blob, "size": len(artifact), "encoding": "base64",
                                                "content": base64.b64encode(artifact).decode()})
        assert request.url.path == f"{root}/readme"
        assert dict(request.url.params) == {"ref": fixture["sha"]}
        return httpx.Response(200, json={
            "path": "docs/README.md",
            "type": "file",
            "size": len(fixture["readme"]),
            "encoding": "base64",
            "content": base64.encodebytes(fixture["readme"]).decode(),
            "download_url": "http://127.0.0.1:9000/unused",
        })

    dependency = getattr(profile_routes, "get_github_evidence_client", None)
    if dependency is not None:
        from backend.app.adapters.github_evidence import GitHubEvidenceClient

        client.app.dependency_overrides[dependency] = lambda: GitHubEvidenceClient(transport=httpx.MockTransport(github))
    return fixture


_GITHUB_EVIDENCE = "/api/v1/profile/evidence/github"


def test_github_preview_is_read_only_and_import_persists_exact_public_origin(client, public_github):
    assert client.get(f"{_GITHUB_EVIDENCE}/repositories").json() == {"repositories": ["FixtureOwner/Project"]}
    payload = {"repository": "FixtureOwner/Project"}
    assert client.post(f"{_GITHUB_EVIDENCE}/preview", json=payload).status_code == 403
    assert public_github["calls"] == []
    preview = client.post(f"{_GITHUB_EVIDENCE}/preview", json=payload, headers=local_headers())
    assert preview.status_code == 200, preview.text
    assert preview.headers["cache-control"] == "no-store"
    document = preview.json()
    digest = hashlib.sha256(public_github["readme"]).hexdigest()
    assert document["document_version_id"] is None
    assert document["original_sha256"] == digest
    assert "Synthetic café README." in document["raw_text"]
    source = document["metadata"]["github_source"]
    assert source == {
        "repository": "FixtureOwner/Project", "commit_sha": public_github["sha"], "path": "docs/README.md",
        "source_url": f"https://github.com/FixtureOwner/Project/blob/{public_github['sha']}/docs/README.md",
    }
    assert client.get("/api/v1/documents").json() == []
    assert client.get("/api/v1/facts").json() == []

    approval = {**payload, "commit_sha": public_github["sha"], "original_sha256": digest, "approved": True}
    imported = client.post(f"{_GITHUB_EVIDENCE}/import", json=approval, headers=local_headers())
    assert imported.status_code == 200, imported.text
    saved = imported.json()
    location = f"/api/v1/profile/documents/{saved['document_id']}/versions/{saved['document_version_id']}"
    assert client.get(f"{location}/preview").json() == saved
    assert client.get(f"{location}/original").content == public_github["readme"]
    assert saved["metadata"]["github_source"] == source
    assert saved["metadata"]["declared_source_classification"] == "PUBLIC"
    retry = client.post(f"{_GITHUB_EVIDENCE}/import", json=approval, headers=local_headers())
    assert retry.json() == saved
    assert len(client.get("/api/v1/documents").json()) == 1
    assert client.get("/api/v1/facts").json() == []


def test_selected_github_file_persists_commit_witness_and_requires_fact_review(client, public_github, monkeypatch):
    repo = "FixtureOwner/Project"
    public_github["file"] = b"# Skills\nSynthetic deployment evidence."
    monkeypatch.setenv("EVIDENCE_GITHUB_FILES", f"{repo}:portfolio.md")
    headers = local_headers()
    assert client.get(f"{_GITHUB_EVIDENCE}/repositories").json() == {"repositories": [repo], "files": {repo: ["portfolio.md"]}}
    payload = {"repository": repo, "path": "portfolio.md"}
    preview = client.post(f"{_GITHUB_EVIDENCE}/preview", json=payload, headers=headers)
    assert preview.status_code == 200, preview.text
    data = preview.json()
    assert data["metadata"]["github_source"]["path"] == "portfolio.md"
    approval = {**payload, "commit_sha": public_github["sha"], "original_sha256": data["original_sha256"], "approved": True}
    public_github["sha"] = "3" * 40
    assert client.post(f"{_GITHUB_EVIDENCE}/import", json=approval, headers=headers).status_code == 409
    assert client.get("/api/v1/documents").json() == []
    public_github["sha"] = approval["commit_sha"]
    response = client.post(f"{_GITHUB_EVIDENCE}/import", json=approval, headers=headers)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["metadata"]["github_source"] == data["metadata"]["github_source"]
    assert client.post(f"{_GITHUB_EVIDENCE}/import", json=approval, headers=headers).json() == saved
    assert client.get("/api/v1/facts").json() == []
    section = saved["sections"][-1]
    review = client.post("/api/v1/profile/evidence/review", headers=headers, json={"selections": [{
        "document_id": saved["document_id"], "document_version_id": saved["document_version_id"],
        "original_sha256": saved["original_sha256"], "byte_start": section["byte_start"], "byte_end": section["byte_end"],
    }]})
    assert review.status_code == 200, review.text
    assert review.json()["facts"][0]["verification_state"] == "UNREVIEWED"


@pytest.mark.parametrize("repository", ["FixtureOwner/Swarm-Lens", "FixtureOwner/other", "https://github.com/a/b"])
def test_github_preview_rejects_out_of_scope_before_network(client, public_github, repository):
    result = client.post(f"{_GITHUB_EVIDENCE}/preview", json={"repository": repository}, headers=local_headers())
    assert result.status_code in {403, 422}, result.text
    assert public_github["calls"] == []


@pytest.mark.parametrize("field,value,expected", [
    ("private", True, 403), ("status", 302, 502), ("readme", b"x" * (64 * 1024 + 1), 422),
], ids=["private", "redirect", "oversized"])
def test_github_preview_fails_closed_on_private_redirected_or_oversized_content(client, public_github, field, value, expected):
    public_github[field] = value
    response = client.post(
        f"{_GITHUB_EVIDENCE}/preview", json={"repository": "FixtureOwner/Project"}, headers=local_headers(),
    )
    assert response.status_code == expected, response.text
    assert len(public_github["calls"]) == (3 if field == "readme" else 1)
    assert client.get("/api/v1/documents").json() == []


@pytest.mark.parametrize("change", ["approval", "sha", "bytes"])
def test_github_import_requires_explicit_review_of_current_exact_bytes(client, public_github, change):
    passed = {"repository": "FixtureOwner/Project", "commit_sha": public_github["sha"], "approved": True,
              "original_sha256": hashlib.sha256(public_github["readme"]).hexdigest()}
    if change == "approval":
        passed["approved"] = False
    elif change == "sha":
        public_github["sha"] = "2" * 40
    else:
        public_github["readme"] = b"Changed bytes"
    response = client.post(f"{_GITHUB_EVIDENCE}/import", json=passed, headers=local_headers())
    assert response.status_code == (422 if change == "approval" else 409), response.text
    assert len(public_github["calls"]) == {"approval": 0, "sha": 2, "bytes": 3}[change]
    assert client.get("/api/v1/documents").json() == []


def test_github_origin_cannot_be_added_to_a_local_copy(client, public_github):
    original = public_github["readme"]
    local = client.post("/api/v1/profile/parse-document", content=original, headers={
        **local_headers(), "x-filename": "README.md",
    }).json()
    imported = client.post(f"{_GITHUB_EVIDENCE}/import", headers=local_headers(), json={
        "repository": "FixtureOwner/Project", "commit_sha": public_github["sha"], "approved": True,
        "original_sha256": hashlib.sha256(original).hexdigest(),
    })
    assert imported.status_code == 409, imported.text
    location = f"/api/v1/profile/documents/{local['document_id']}/versions/{local['document_version_id']}"
    assert "github_source" not in client.get(f"{location}/preview").json()["metadata"]


def test_github_incremental_import_preserves_versions_and_deduplicates_bytes(client, public_github):
    def import_current():
        response = client.post(f"{_GITHUB_EVIDENCE}/import", headers=local_headers(), json={
            "repository": "FixtureOwner/Project", "commit_sha": public_github["sha"], "approved": True,
            "original_sha256": hashlib.sha256(public_github["readme"]).hexdigest(),
        })
        assert response.status_code == 200, response.text
        return response.json()

    first = import_current()
    public_github["sha"] = "2" * 40
    unchanged = import_current()
    assert unchanged["document_id"] == first["document_id"]
    assert unchanged["document_version_id"] == first["document_version_id"]
    assert unchanged["original_sha256"] == first["original_sha256"]
    assert unchanged["metadata"]["github_source"]["commit_sha"] == "2" * 40
    assert import_current() == unchanged

    public_github["sha"] = "3" * 40
    public_github["readme"] = b"# Project\nNew public contribution\n"
    changed = import_current()
    assert changed["document_id"] == first["document_id"]
    assert changed["document_version_id"] not in {first["document_version_id"], unchanged["document_version_id"]}
    assert changed["metadata"]["github_source"]["commit_sha"] == "3" * 40
    versions = client.get(f"/api/v1/documents/{first['document_id']}/versions").json()
    assert [version["version_number"] for version in versions] == [1, 2]
    history = f"/api/v1/profile/documents/{first['document_id']}/versions/{first['document_version_id']}/preview"
    assert client.get(history).json() == unchanged
    with client.app.state.session_factory() as session:
        assert github_evidence_source(session, first["document_version_id"], commit_sha="1" * 40) == first["metadata"]["github_source"]
    bundle = client.get("/api/v1/data/export", headers=local_headers()).json()
    assert sum(blob["content_hash"] == first["original_sha256"] for blob in bundle["candidate_document_blobs"]) == 1


def test_portable_audit_cannot_claim_a_local_upload_was_witnessed_on_github(client):
    local = client.post("/api/v1/profile/parse-document", content=b"Private synthetic note", headers={
        **local_headers(), "x-filename": "note.txt",
    }).json()
    bundle = client.get("/api/v1/data/export", headers=local_headers()).json()
    origin = {
        "repository": "FixtureOwner/Project", "commit_sha": "1" * 40, "path": "README.md",
        "source_url": f"https://github.com/FixtureOwner/Project/blob/{'1' * 40}/README.md",
    }
    for kind in ("EVIDENCE_SOURCE_DECLARED", "GITHUB_EVIDENCE_IMPORT_VERIFIED"):
        bundle["audit_events"].append({
            "id": str(uuid4()), "event_type": kind, "entity_type": "DOCUMENT_VERSION",
            "entity_id": local["document_version_id"], "actor_type": "USER", "actor_id": "default",
            "created_at": "2026-12-10T00:00:00+00:00",
            "payload_json": {
                "declared_source_classification": "PUBLIC", "github_source": origin,
                "original_sha256": local["original_sha256"], "document_id": local["document_id"],
            },
        })
    bundle["manifest"]["record_counts"]["audit_events"] = len(bundle["audit_events"])
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)
    preview = client.post("/api/v1/data/import/preview", headers=local_headers(), json=bundle).json()
    restore = client.post("/api/v1/data/import/commit", headers=local_headers(), json={
        "bundle": bundle, "preview_token": preview["preview_token"], "overwrite_existing": True,
    })
    assert restore.status_code == 200, restore.text
    saved = client.get(f"/api/v1/profile/documents/{local['document_id']}/versions/{local['document_version_id']}/preview")
    assert "github_source" not in saved.json()["metadata"]


def test_bulk_review_checks_every_saved_source_and_retries_without_duplicate_facts(client):
    headers = local_headers()
    selections = []
    for filename, content in [("project.md", "# Project\nBuilt a café site\n"), ("skills.md", "# Skills\nPython\n")]:
        document = client.post("/api/v1/profile/parse-document", content=content.encode(), headers={
            **headers, "x-filename": filename,
        }).json()
        section = next(item for item in document["sections"] if item["suggested_fact_type"])
        selections.append({
            "document_id": document["document_id"], "document_version_id": document["document_version_id"],
            "original_sha256": document["original_sha256"], "byte_start": section["byte_start"], "byte_end": section["byte_end"],
        })

    endpoint = "/api/v1/profile/evidence/review"
    invalid = [selections[0], {**selections[1], "original_sha256": "0" * 64}]
    assert client.post(endpoint, headers=headers, json={"selections": invalid}).status_code == 409
    assert client.get("/api/v1/facts").json() == []

    result = client.post(endpoint, headers=headers, json={"selections": selections})
    assert result.status_code == 200, result.text
    facts = result.json()["facts"]
    assert [item["verification_state"] for item in facts] == ["UNREVIEWED", "UNREVIEWED"]
    assert {item["fact_type"] for item in facts} == {"PROJECT", "SKILL"}
    for fact, selection in zip(facts, selections, strict=True):
        evidence = client.get(f"/api/v1/facts/{fact['fact_id']}/provenance?include_source=true").json()[0]
        assert evidence["document_version_id"] == selection["document_version_id"]
        assert evidence["byte_start"] == selection["byte_start"]
        assert evidence["byte_end"] == selection["byte_end"]
    assert client.post(endpoint, headers=headers, json={"selections": selections}).json() == result.json()
    assert len(client.get("/api/v1/facts").json()) == 2
    with client.app.state.session_factory.begin() as session:
        session.execute(delete(CandidateFactEvidence).where(CandidateFactEvidence.fact_id == facts[0]["fact_id"]))
    broken = client.post(endpoint, headers=headers, json={"selections": selections})
    assert broken.status_code == 409
    assert broken.json()["detail"] == "EVIDENCE_SUGGESTION_CONFLICT"


def test_classified_retries_and_parse_errors_keep_one_active_source(client: TestClient):
    endpoint = "/api/v1/profile/parse-document"
    headers = {**local_headers(), "x-evidence-source-classification": "PERSONAL"}
    original = b"# Project\r\nPrivate user-authorized synthetic attribution\r\n"
    first = client.post(endpoint, headers={**headers, "x-filename": "portfolio.md"}, content=original)
    assert first.status_code == 200, first.text
    failed = client.post(endpoint, headers={**headers, "x-filename": "broken.pdf"}, content=b"Invalid synthetic PDF")
    assert failed.status_code == 422, failed.text
    duplicate = client.post(endpoint, headers={
        **headers, "x-filename": "renamed.md", "x-evidence-source-classification": "PUBLIC",
    }, content=original)
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["detail"] == "EVIDENCE_ALREADY_IMPORTED"

    document = first.json()
    documents = client.get("/api/v1/documents").json()
    assert [item["document_id"] for item in documents] == [document["document_id"]]
    path = f"/api/v1/profile/documents/{document['document_id']}/versions/{document['document_version_id']}"
    assert client.get(f"{path}/preview").json()["metadata"]["declared_source_classification"] == "PERSONAL"
    assert client.get(f"{path}/original").content == original


@pytest.mark.parametrize("fault", ["stage", "declaration"])
def test_failed_classified_import_does_not_publish_an_empty_document(client: TestClient, monkeypatch, fault):
    if fault == "stage":
        def fail_stage(*_args):
            raise CandidateEvidenceError("EVIDENCE_STORAGE_UNAVAILABLE", 503)

        monkeypatch.setattr(client.app.state.evidence_storage, "stage_binary", fail_stage)
    else:
        monkeypatch.setattr(profile_routes.candidate_evidence, "record_audit_event", lambda *_args: None)

    response = client.post("/api/v1/profile/parse-document", content=b"Synthetic personal source", headers={
        **local_headers(), "x-filename": "portfolio.txt", "x-evidence-source-classification": "PERSONAL",
    })
    assert response.status_code == 503
    assert client.get("/api/v1/documents").json() == []


@pytest.mark.parametrize(("filename", "classification"), [
    ("Swarm-Lens notes.txt", "PERSONAL"), ("safe.txt", "RESTRICTED"), ("safe.txt", "unknown"),
])
def test_restricted_evidence_selection_is_rejected_before_parsing(client: TestClient, monkeypatch, filename, classification):
    def unexpected_parse(*args, **kwargs):
        pytest.fail("Restricted selection reached the parser")

    monkeypatch.setattr(profile_routes, "parse_document_file", unexpected_parse)
    result = client.post("/api/v1/profile/parse-document", content=b"Synthetic restricted selection", headers={
        **local_headers(), "x-filename": filename, "x-evidence-source-classification": classification,
    })
    assert result.status_code == 422
    assert result.json()["detail"] == "EVIDENCE_SOURCE_RESTRICTED"
    assert client.get("/api/v1/documents").json() == []


def test_direct_version_upload_rejects_a_quarantined_source(client: TestClient):
    document = client.post("/api/v1/documents", headers=local_headers(), json={"display_name": "Fixture"}).json()
    response = client.post(
        f"/api/v1/documents/{document['document_id']}/versions", content=b"Synthetic restricted selection",
        headers={**local_headers(), "content-type": "text/plain", "x-original-filename": "Swarm-Lens notes.txt"},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "EVIDENCE_SOURCE_RESTRICTED"


def test_pdf_upload_rejects_metadata_only_and_preserves_supported_text(client: TestClient):
    def report(with_text: bool, compressed: bool) -> bytes:
        output = io.BytesIO()
        pdf = Canvas(output, pageCompression=int(compressed), invariant=1)
        pdf.setTitle("Metadata only")
        if with_text:
            pdf.drawString(72, 720, "Café evidence at BT Group")
        pdf.showPage()
        pdf.save()
        return output.getvalue()

    headers = {**local_headers(), "x-filename": "resume.pdf"}
    endpoint = "/api/v1/profile/parse-document"
    for unsupported in (report(False, False), report(False, True)):
        response = client.post(endpoint, headers=headers, content=unsupported)
        assert response.status_code == 422, response.text
        assert response.json()["detail"].startswith("PARSE_ERROR: No supported PDF page text was found.")
    assert client.get("/api/v1/documents").json() == []

    upload = client.post(endpoint, headers=headers, content=report(True, True))
    assert upload.status_code == 200, upload.text
    result = upload.json()
    assert result["raw_text"] == "Café evidence at BT Group"
    assert result["metadata"]["pdf_text_blocks"][0]["page"] == 1
    path = f"/api/v1/profile/documents/{result['document_id']}/versions/{result['document_version_id']}/preview"
    assert client.get(path).json() == result


def test_new_source_version_excludes_old_passages_from_live_evidence(client: TestClient):
    headers = local_headers()
    first = client.post('/api/v1/profile/parse-document', headers={**headers, 'x-filename': 'portfolio.txt'}, content=b'Archived Python skill.')
    assert first.status_code == 200, first.text
    source = first.json()
    section = source['sections'][0]
    saved = client.post('/api/v1/profile/map-fact', headers=headers, json={
        'document_version_id': source['document_version_id'], 'fact_type': 'SKILL', 'value': {'name': 'Python'},
        'byte_start': section['byte_start'], 'byte_end': section['byte_end'], 'excerpt': section['text'],
    })
    assert saved.status_code == 201, saved.text
    fact_id = saved.json()['fact_id']
    path = f'/api/v1/facts/{fact_id}/verify'
    assert client.post(path, headers=headers).status_code == 200
    doc = source['document_id']
    with client.app.state.session_factory() as session:
        assert facts_with_active_sources(session, [fact_id]) == {fact_id}
    new = client.post(f'/api/v1/documents/{doc}/versions', headers={**headers, 'content-type': 'text/plain',
                      'x-original-filename': 'portfolio.txt'}, content=b'Corrected evidence.')
    assert new.status_code == 201, new.text
    with client.app.state.session_factory() as session:
        assert facts_with_active_sources(session, [fact_id], lock=True) == set()
    assert client.post(path, headers=headers).status_code == 422
    prior = f"/api/v1/profile/documents/{doc}/versions/{source['document_version_id']}/text-artifact"
    assert client.get(prior).content == b'Archived Python skill.'


@pytest.mark.parametrize("stored_version", ["hire-steward-doc-parser-v3", "hire-steward-doc-parser-v2", "hire-steward-doc-parser-v1", None, "unknown-parser"])
def test_saved_pdf_preview_checks_extractor_version(client: TestClient, stored_version: str | None):
    output = io.BytesIO()
    pdf = Canvas(output, pageCompression=0, invariant=1)
    pdf.drawString(72, 720, "Café evidence")
    pdf.save()
    uploaded = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.pdf"},
        content=output.getvalue(),
    )
    assert uploaded.status_code == 200, uploaded.text
    document = uploaded.json()
    version_id = document["document_version_id"]
    with client.app.state.session_factory.begin() as session:
        version = session.get(CandidateDocumentVersion, version_id)
        assert version is not None
        assert version.extractor_version == "hire-steward-doc-parser-v3"
        version.extractor_version = stored_version

    path = f"/api/v1/profile/documents/{document['document_id']}/versions/{version_id}"
    preview = client.get(f"{path}/preview")
    if stored_version == "unknown-parser":
        assert preview.status_code == 409
        assert preview.json() == {"detail": "DOCUMENT_PREVIEW_UNAVAILABLE"}
    else:
        assert preview.status_code == 200
        saved = preview.json()
        assert saved["raw_text"] == document["raw_text"] == "Café evidence"
        assert saved["sections"] == document["sections"]
        if stored_version == "hire-steward-doc-parser-v3":
            assert saved == document
        else:
            assert saved["metadata"] == {"format": "pdf"}
    assert client.get(f"{path}/text-artifact").content == "Café evidence".encode()


def test_saved_preview_refuses_coordinates_when_extracted_text_changes(client: TestClient, monkeypatch):
    uploaded = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.txt"},
        content=b"Python evidence\r\n",
    )
    assert uploaded.status_code == 200
    document = uploaded.json()
    parse = profile_routes.parse_document_file

    def changed_parser(filename, body, **kwargs):
        return replace(parse(filename, body, **kwargs), raw_text="Different text\n")

    monkeypatch.setattr(profile_routes, "parse_document_file", changed_parser)
    path = f"/api/v1/profile/documents/{document['document_id']}/versions/{document['document_version_id']}/preview"
    preview = client.get(path)
    assert preview.status_code == 409
    assert preview.json() == {"detail": "DOCUMENT_PREVIEW_TEXT_MISMATCH"}
    assert client.get("/api/v1/facts").json() == []


@pytest.mark.parametrize("filename", ["UTF-8''%XX.txt", "UTF-8''%FF.txt", "UTF-8''%00.txt", "utf16.txt", ""])
def test_bad_extended_filename_is_rejected_before_storing_a_document(client: TestClient, filename):
    response = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.txt", "x-filename-utf8": filename},
        content=b"Python",
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "INVALID_DOCUMENT_FILENAME"}
    assert client.get("/api/v1/documents").json() == []


def test_whitespace_only_upload_returns_readable_empty_document_error(client: TestClient):
    response = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "blank.md"},
        content=b" \r\n\t",
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "EMPTY_DOCUMENT"}
    assert client.get("/api/v1/documents").json() == []


def test_streaming_body_size_limit_enforced(client: TestClient):
    # Empty body
    resp_empty = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "empty.txt"},
        content=b"",
    )
    assert resp_empty.status_code == 400
    assert "EMPTY_DOCUMENT_BODY" in resp_empty.text

    # Too large body (> 10MB)
    large_body = b"A" * (10 * 1024 * 1024 + 1024)
    resp_large = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "huge.txt"},
        content=large_body,
    )
    assert resp_large.status_code == 413
    assert "DOCUMENT_TOO_LARGE" in resp_large.text


def test_map_fact_validates_fact_type_and_attaches_provenance(client: TestClient):
    content = "# Skills\nPython, SQL, PyTest"
    resp = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "skills.md"},
        content=content.encode("utf-8"),
    )
    assert resp.status_code == 200
    doc_ver_id = resp.json()["document_version_id"]
    skills_sec = resp.json()["sections"][0]

    # 1. Invalid fact type is rejected with 422
    bad_map = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "document_version_id": doc_ver_id,
            "fact_type": "PARAGRAPH",  # Not a valid FactType
            "value": {"skill": "Python"},
        },
    )
    assert bad_map.status_code == 422
    assert "INVALID_FACT_TYPE" in bad_map.text

    # 2. Valid mapping creates fact in UNREVIEWED state with provenance
    good_map = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "document_version_id": doc_ver_id,
            "fact_type": "SKILL",
            "value": {"skill": "Python", "category": "Backend"},
            "byte_start": skills_sec["byte_start"],
            "byte_end": skills_sec["byte_end"],
            "excerpt": skills_sec["text"],
        },
    )
    assert good_map.status_code == 201, good_map.text
    fact_data = good_map.json()
    assert fact_data["verification_state"] == "UNREVIEWED"
    assert fact_data["provenance_id"] is not None

    fact_id = fact_data["fact_id"]

    # 3. Explicit verification transitions state to USER_VERIFIED
    verify_resp = client.post(f"/api/v1/facts/{fact_id}/verify", headers=local_headers())
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verification_state"] == "USER_VERIFIED"


def test_map_fact_rolls_back_on_invalid_provenance_excerpt(client: TestClient):
    content = "# Projects\nAutonomous Job Search Agent"
    resp = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "proj.md"},
        content=content.encode("utf-8"),
    )
    assert resp.status_code == 200
    doc_ver_id = resp.json()["document_version_id"]
    sec = resp.json()["sections"][0]

    # Pass mismatched excerpt -> attach_provenance will fail with INVALID_PROVENANCE
    bad_prov = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "document_version_id": doc_ver_id,
            "fact_type": "PROJECT",
            "value": {"title": "Autonomous Agent"},
            "byte_start": sec["byte_start"],
            "byte_end": sec["byte_end"],
            "excerpt": "This does not match the actual text in the span",
        },
    )
    assert bad_prov.status_code == 422
    assert "INVALID_PROVENANCE" in bad_prov.text

    # Verify no fact was persisted due to rollback
    facts = client.get("/api/v1/facts", headers=local_headers()).json()
    assert len(facts) == 0


def test_csv_upload_dual_blob_storage_and_fact_mapping_unreviewed(client: TestClient):
    csv_content = (
        "Skill,Proficiency,Category,Years\n"
        "Python,Expert,Backend,8\n"
        "PostgreSQL,Advanced,Database,6\n"
    )
    resp = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "skills.csv"},
        content=csv_content.encode("utf-8"),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["media_type"] == "text/csv"
    assert data["metadata"]["format"] == "csv"
    assert data["metadata"]["row_count"] == 3
    doc_id = data["document_id"]
    doc_ver_id = data["document_version_id"]
    assert doc_id is not None
    assert doc_ver_id is not None

    # Check suggested fact types from column headers
    skill_sec = data["sections"][1]
    assert skill_sec["suggested_fact_type"] == "SKILL"
    assert "Skill: Python" in skill_sec["text"]

    # Verify dual-blob storage endpoints:
    # 1. Original CSV blob
    orig_resp = client.get(
        f"/api/v1/profile/documents/{doc_id}/versions/{doc_ver_id}/original",
        headers=local_headers(),
    )
    assert orig_resp.status_code == 200
    assert orig_resp.headers["content-type"].startswith("text/csv")
    assert orig_resp.content == csv_content.encode("utf-8")

    # 2. UTF-8 text artifact blob
    text_resp = client.get(
        f"/api/v1/profile/documents/{doc_id}/versions/{doc_ver_id}/text-artifact",
        headers=local_headers(),
    )
    assert text_resp.status_code == 200
    assert "text/plain" in text_resp.headers["content-type"]
    assert text_resp.content == data["raw_text"].encode("utf-8")

    # Map fact and verify UNREVIEWED state
    map_resp = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "document_version_id": doc_ver_id,
            "fact_type": "SKILL",
            "value": {"skill": "Python", "category": "Backend"},
            "byte_start": skill_sec["byte_start"],
            "byte_end": skill_sec["byte_end"],
            "excerpt": skill_sec["text"],
        },
    )
    assert map_resp.status_code == 201, map_resp.text
    fact_data = map_resp.json()
    assert fact_data["verification_state"] == "UNREVIEWED"
    assert fact_data["provenance_id"] is not None

    # Verify fact transitions to USER_VERIFIED only upon deliberate user action
    fact_id = fact_data["fact_id"]
    sources = client.get(f"/api/v1/facts/{fact_id}/provenance?include_source=true")
    assert sources.status_code == 200, sources.text
    source = sources.json()[0]
    assert source["snippet"] == skill_sec["text"]
    assert [cell["cell_reference"] for cell in source["cells"]] == ["A2", "B2", "C2", "D2"]
    verify_resp = client.post(f"/api/v1/facts/{fact_id}/verify", headers=local_headers())
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verification_state"] == "USER_VERIFIED"


def test_xlsx_upload_dual_blob_storage_and_fact_mapping_unreviewed(client: TestClient):
    sheets = {
        "Experience": [
            [("Company", "inlineStr", "A1"), ("Role", "inlineStr", "B1"), ("Years", "inlineStr", "C1")],
            [("Acme Corp", "inlineStr", "A2"), ("Principal Engineer", "inlineStr", "B2"), ("5", "inlineStr", "C2")],
        ]
    }
    xlsx_bytes = _build_synthetic_xlsx(sheets=sheets)

    resp = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "history.xlsx"},
        content=xlsx_bytes,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["media_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert data["metadata"]["format"] == "xlsx"
    doc_id = data["document_id"]
    doc_ver_id = data["document_version_id"]

    # Verify section and fact inference: Company/Role headers suggest EMPLOYMENT
    emp_sec = next(s for s in data["sections"] if s["type"] == "table_row")
    assert emp_sec["suggested_fact_type"] == "EMPLOYMENT"
    assert "Company: Acme Corp" in emp_sec["text"]

    # Verify original blob retrieval
    orig_resp = client.get(
        f"/api/v1/profile/documents/{doc_id}/versions/{doc_ver_id}/original",
        headers=local_headers(),
    )
    assert orig_resp.status_code == 200
    assert "openxmlformats-officedocument.spreadsheetml.sheet" in orig_resp.headers["content-type"]
    assert orig_resp.content == xlsx_bytes

    # Verify text artifact retrieval
    text_resp = client.get(
        f"/api/v1/profile/documents/{doc_id}/versions/{doc_ver_id}/text-artifact",
        headers=local_headers(),
    )
    assert text_resp.status_code == 200
    assert text_resp.content == data["raw_text"].encode("utf-8")

    # Map fact and verify UNREVIEWED state
    map_resp = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "document_version_id": doc_ver_id,
            "fact_type": "EMPLOYMENT",
            "value": {"company": "Acme Corp", "role": "Principal Engineer"},
            "byte_start": emp_sec["byte_start"],
            "byte_end": emp_sec["byte_end"],
            "excerpt": emp_sec["text"],
        },
    )
    assert map_resp.status_code == 201, map_resp.text
    assert map_resp.json()["verification_state"] == "UNREVIEWED"


@pytest.mark.parametrize("extension", ["csv", "xlsx", "txt"])
def test_reopen_fact_source_returns_exact_snippet_and_cells(client: TestClient, extension: str):
    word = "日本語"
    if extension == "csv":
        body = f"Language,Skill\n\n{word},{word}\n".encode()
    elif extension == "xlsx":
        rows = [[("Skill", "inlineStr", "B1")], [(word, "inlineStr", "B2")]]
        body = _build_synthetic_xlsx(sheets={"First": rows, "History": rows})
    else:
        body = f"{word} and {word}".encode()

    upload = client.post("/api/v1/profile/parse-document", content=body,
                         headers={**local_headers(), "x-filename": f"history.{extension}"})
    assert upload.status_code == 200, upload.text
    version = upload.json()
    start = version["raw_text"].encode().rindex(word.encode())
    mapped = client.post("/api/v1/profile/map-fact", headers=local_headers(), json={
        "document_version_id": version["document_version_id"], "fact_type": "SKILL",
        "section_text": word, "excerpt": word, "byte_start": start, "byte_end": start + len(word.encode()),
    })
    assert mapped.status_code == 201, mapped.text
    response = client.get(f"/api/v1/facts/{mapped.json()['fact_id']}/provenance?include_source=true")
    assert response.status_code == 200, response.text
    source = response.json()[0]
    assert source["snippet"] == word
    assert source["cells"] == ({
        "csv": [{"sheet_name": None, "row_index": 3, "column_index": 2, "cell_reference": "B3"}],
        "xlsx": [{"sheet_name": "History", "row_index": 2, "column_index": 2, "cell_reference": "B2"}],
        "txt": [],
    }[extension])
    blob_path = client.app.state.evidence_settings.storage_root / storage_key_for_hash(version["original_sha256"])
    blob_path.write_bytes(b"changed synthetic fixture")
    unavailable = client.get(f"/api/v1/facts/{mapped.json()['fact_id']}/provenance?include_source=true")
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "EVIDENCE_STORAGE_INTEGRITY_ERROR"


def test_generated_csv_row_label_cannot_be_cited_as_a_source_cell(client: TestClient):
    upload = client.post("/api/v1/profile/parse-document", content=b"Skill\nPython\n",
                         headers={**local_headers(), "x-filename": "skills.csv"}).json()
    start = upload["raw_text"].index("Skill: ")
    mapped = client.post("/api/v1/profile/map-fact", headers=local_headers(), json={
        "document_version_id": upload["document_version_id"], "fact_type": "SKILL",
        "section_text": "Skill", "excerpt": "Skill", "byte_start": start, "byte_end": start + 5,
    })
    assert mapped.status_code == 422
    assert client.get("/api/v1/facts").json() == []


def test_csv_and_xlsx_parse_error_transaction_rollback(client: TestClient):
    # 1. Malformed CSV with null bytes
    bad_csv = b"Col1,Col2\x00\nVal1,Val2"
    resp_csv = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "bad.csv"},
        content=bad_csv,
    )
    assert resp_csv.status_code == 422
    assert "PARSE_ERROR" in resp_csv.text

    # 2. Corrupt XLSX archive
    resp_xlsx = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "corrupt.xlsx"},
        content=b"PK\x03\x04not a valid xlsx",
    )
    assert resp_xlsx.status_code == 422
    assert "PARSE_ERROR" in resp_xlsx.text

    # 3. Decompression bomb XLSX (>20MB)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b" " * (21 * 1024 * 1024))
    bomb_bytes = buf.getvalue()

    resp_bomb = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "bomb.xlsx"},
        content=bomb_bytes,
    )
    assert resp_bomb.status_code == 422
    assert "DECOMPRESSION_BOMB_DETECTED" in resp_bomb.text or "PARSE_ERROR" in resp_bomb.text

    # Verify zero documents or facts exist in database
    docs_resp = client.get("/api/v1/documents", headers=local_headers())
    assert docs_resp.status_code == 200
    assert len(docs_resp.json()) == 0

    facts_resp = client.get("/api/v1/facts", headers=local_headers())
    assert facts_resp.status_code == 200
    assert len(facts_resp.json()) == 0
