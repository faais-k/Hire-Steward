"""Integration tests for resume parser and candidate evidence workflow (P0 Remediation)."""

from dataclasses import replace
import io
from pathlib import Path
import shutil
import tempfile
from urllib.parse import quote
from uuid import uuid4
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from backend.app.api.routes import candidate_profile as profile_routes
from backend.app.evidence_config import EvidenceSettings
from backend.app.domain.candidate_evidence import storage_key_for_hash
from backend.app.main import create_app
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


def test_saved_preview_refuses_coordinates_when_extracted_text_changes(client: TestClient, monkeypatch):
    uploaded = client.post(
        "/api/v1/profile/parse-document",
        headers={**local_headers(), "x-filename": "resume.txt"},
        content=b"Python evidence\r\n",
    )
    assert uploaded.status_code == 200
    document = uploaded.json()
    parse = profile_routes.parse_document_file

    def changed_parser(filename, body):
        return replace(parse(filename, body), raw_text="Different text\n")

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
