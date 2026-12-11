import httpx
import pytest
from sqlalchemy import select

from backend.app.db.models import JobPosting, JobSource
from backend.app.services import job_discovery
from backend.tests.unit.test_source_registry_workflow import HEADERS, _configure_board, workspace


@pytest.fixture
def greenhouse_posting(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    # Model an already witnessed listing without a real request.
    monkeypatch.setattr(job_discovery, "is_verified_public_adapter", lambda _adapter: True)
    subscription_id = _configure_board(client)
    app.state.discovery_transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={
        "jobs": [{
            "id": 206, "title": "AI Engineer", "location": {"name": "Remote"},
            "absolute_url": "https://boards.greenhouse.io/example-company/jobs/206",
            "content": "<p>Build reliable retrieval pipelines.</p>",
        }],
    }))
    sync = client.post("/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
    assert sync.status_code == 200, sync.text
    with factory() as session:
        posting_id = session.scalar(select(JobPosting.id))
    return app, client, factory, posting_id


def test_preview_reads_only_the_exact_current_greenhouse_form(greenhouse_posting):
    app, client, _, posting_id = greenhouse_posting
    calls = []

    def fetch(request):
        calls.append((request.method, str(request.url), request.content))
        assert "authorization" not in request.headers and "cookie" not in request.headers
        return httpx.Response(200, json={
            "id": 206,
            "questions": [
                {"required": False, "label": "Phone", "fields": [{"name": "phone", "type": "input_text"}]},
                {"required": True, "label": "<p>Can you accept arbitration?</p>", "fields": [{
                    "name": "question_2222", "type": "multi_value_single_select", "values": [
                        {"value": 0, "label": "No"}, {"value": 1, "label": "Yes"},
                    ],
                }]},
                {"required": True, "label": "New provider field", "fields": [{"name": "question_2223", "type": "new"}]},
            ],
            "location_questions": [{"required": True, "label": "Longitude", "fields": [
                {"name": "longitude", "type": "input_hidden"},
            ]}],
            "data_compliance": [{"type": "gdpr", "requires_consent": True}],
        })

    app.state.discovery_transport = httpx.MockTransport(fetch)
    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert calls == [("GET", "https://boards-api.greenhouse.io/v1/boards/example-company/jobs/206?questions=true", b"")]
    body = response.json()
    assert body["posting_id"] == posting_id and body["snapshot_id"] and body["observed_at"]
    assert body["review_required"] and body["data_consent_review_required"]
    phone, custom, unknown, location = body["questions"]
    assert phone["category"] == "STANDARD" and not phone["review_required"]
    assert custom["label"] == "Can you accept arbitration?" and custom["review_required"]
    assert custom["fields"][0]["options"] == ["No", "Yes"]
    assert unknown["fields"][0]["kind"] == "unknown" and unknown["review_required"]
    assert location["category"] == "LOCATION" and location["review_required"]


@pytest.mark.parametrize(("block", "code"), [
    ("offline", "LIVE_DISCOVERY_DISABLED"),
    ("board_not_allowed", "SOURCE_BOARD_NOT_ALLOWED"),
    ("unwitnessed", "SOURCE_POSTING_NOT_OBSERVED"),
    ("inactive", "SOURCE_POSTING_NOT_ACTIVE"),
])
def test_preview_rejects_postings_without_current_read_authority(greenhouse_posting, monkeypatch, block, code):
    app, client, factory, posting_id = greenhouse_posting
    if block == "offline":
        monkeypatch.delenv("LIVE_DISCOVERY_ENABLED")
    elif block == "board_not_allowed":
        monkeypatch.delenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS")
    else:
        with factory.begin() as session:
            posting = session.get(JobPosting, posting_id)
            if block == "unwitnessed":
                posting.public_snapshot_observation = None
            else:
                posting.lifecycle_status = "REMOVED"

    app.state.discovery_transport = httpx.MockTransport(lambda _: pytest.fail("Unauthorized form reached transport"))
    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 409
    assert response.json()["detail"] == code


@pytest.mark.parametrize("payload", [
    {"id": 207, "questions": []},
    {"id": 206},
    {"id": 206, "questions": [None] * 101},
])
def test_preview_rejects_invalid_provider_metadata(greenhouse_posting, payload):
    app, client, _, posting_id = greenhouse_posting
    app.state.discovery_transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 502
    assert response.json() == {"detail": "GREENHOUSE_FORM_INVALID"}


def test_preview_uses_existing_shared_provider_budget(greenhouse_posting):
    app, client, factory, posting_id = greenhouse_posting
    with factory.begin() as session:
        session.get(JobSource, "greenhouse").rate_limit_requests_per_minute = 1
    app.state.discovery_transport = httpx.MockTransport(lambda _: pytest.fail("Exceeded durable budget reached transport"))

    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
    assert response.json()["detail"] == "RATE_LIMIT_EXCEEDED"


def test_preview_pauses_source_when_provider_demands_manual_action(greenhouse_posting):
    app, client, factory, posting_id = greenhouse_posting
    app.state.discovery_transport = httpx.MockTransport(lambda _: httpx.Response(
        503, headers={"cf-mitigated": "challenge"}, content=b"Untrusted provider content",
    ))

    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 409 and response.json() == {"detail": "MANUAL_ACTION_REQUIRED"}
    with factory() as session:
        assert not session.get(JobSource, "greenhouse").is_enabled


def test_preview_rechecks_posting_after_response(greenhouse_posting):
    app, client, factory, posting_id = greenhouse_posting

    def fetch(_request):
        with factory.begin() as session:
            session.get(JobPosting, posting_id).lifecycle_status = "REMOVED"
        return httpx.Response(200, json={"id": 206, "questions": []})

    app.state.discovery_transport = httpx.MockTransport(fetch)
    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 409 and response.json()["detail"] == "SOURCE_POSTING_NOT_ACTIVE"
