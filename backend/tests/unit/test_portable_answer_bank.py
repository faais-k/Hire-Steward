"""Mounted restore coverage for portable Answer Bank history and reuse consent."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import AnswerBankItem, AuditEvent
from backend.app.domain.data_portability import compute_bundle_checksum
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"autocommit": False, "check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        AnswerBankItem.__table__.create(engine)
        AuditEvent.__table__.create(engine)
        app = create_app(
            session_factory=sessionmaker(bind=engine),
            evidence_settings=EvidenceSettings(storage_root=tmp_path / "evidence"),
            enable_background_services=False,
        )
        with TestClient(app, base_url="http://localhost", headers={"Origin": "http://localhost"}) as test_client:
            yield test_client
    finally:
        engine.dispose()


def _export_consented_answer(client: TestClient) -> tuple[str, dict[str, Any]]:
    created = client.post("/api/v1/answers", json={
        "question": "What technical role did you perform?",
        "answer": "Synthetic answer saved in the backup.",
        "reuse_consent": True,
    })
    assert created.status_code == 201, created.text
    exported = client.post("/api/v1/data/export")
    assert exported.status_code == 200, exported.text
    return f"/api/v1/answers/{created.json()['id']}", exported.json()


@pytest.mark.parametrize(("field", "value"), [("question", " "), ("category", "unknown"), ("fact_ids", None)])
def test_restore_preview_rejects_malformed_answer_records(client: TestClient, field: str, value: object) -> None:
    answer_url, bundle = _export_consented_answer(client)
    bundle["answer_bank_items"][0][field] = value
    bundle["manifest"]["checksum_sha256"] = compute_bundle_checksum(bundle)

    response = client.post("/api/v1/data/import/preview", json=bundle)

    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["is_valid"] is False
    assert any("answer_bank_items[0]" in warning for warning in preview["warnings"])
    commit = client.post("/api/v1/data/import/commit", json={
        "bundle": bundle, "preview_token": preview["preview_token"], "overwrite_existing": True,
    })
    assert commit.status_code == 422, commit.text
    assert client.get(answer_url).json()[field] != value


@pytest.mark.parametrize("local_changes", [
    {"question": "What task was assigned?"},
    {"answer": "Different synthetic answer approved locally."},
    {"fact_ids": ["different-test-fact"]},
    {},
])
def test_restore_requires_fresh_consent_for_changed_answer_content(
    client: TestClient, local_changes: dict[str, Any],
) -> None:
    answer_url, bundle = _export_consented_answer(client)
    local = client.patch(answer_url, json={**local_changes, "reuse_consent": True})
    assert local.status_code == 200, local.text
    prospective = client.post("/api/v1/data/import/preview", json=bundle)
    assert prospective.status_code == 200, prospective.text
    assert prospective.json()["is_valid"] is True

    committed = client.post("/api/v1/data/import/commit", json={
        "bundle": bundle,
        "preview_token": prospective.json()["preview_token"],
        "overwrite_existing": True,
    })

    assert committed.status_code == 200, committed.text
    restored = client.get(answer_url).json()
    assert restored["answer"] == bundle["answer_bank_items"][0]["answer"]
    assert restored["reuse_consent"] is (not local_changes)
