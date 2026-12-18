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
                {"required": True, "label": "Review interview policy", "fields": [{
                    "name": "question_2224[]", "type": "multi_value_multi_select", "values": [{"value": 1, "label": "Reviewed"}],
                }]},
            ],
            "location_questions": [{"required": True, "label": "Longitude", "fields": [
                {"name": "longitude", "type": "input_hidden"},
            ]}],
            "compliance": None,
            "demographic_questions": None,
            "data_compliance": [{"type": "gdpr", "requires_consent": True}],
        })

    app.state.discovery_transport = httpx.MockTransport(fetch)
    response = client.post(f"/api/v1/sources/greenhouse/postings/{posting_id}/application-questions", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert calls == [("GET", "https://boards-api.greenhouse.io/v1/boards/example-company/jobs/206?questions=true", b"")]
    body = response.json()
    assert body["posting_id"] == posting_id and body["snapshot_id"] and body["observed_at"]
    assert body["review_required"] and body["data_consent_review_required"]
    phone, custom, unknown, multi_select, location = body["questions"]
    assert phone["category"] == "STANDARD" and not phone["review_required"]
    assert custom["label"] == "Can you accept arbitration?" and custom["review_required"]
    assert custom["fields"][0]["options"] == ["No", "Yes"]
    assert unknown["fields"][0]["kind"] == "unknown" and unknown["review_required"]
    assert multi_select["fields"][0]["name"] == "question_2224[]"
    assert body["writable_questions"] == []
    assert location["category"] == "LOCATION" and location["review_required"]


def test_saved_question_review_resumes_locally_and_clears_answers_after_form_drift(greenhouse_posting, monkeypatch):
    app, client, factory, posting_id = greenhouse_posting
    current = {"id": 206, "questions": [
        {"required": True, "label": "Describe your Python experience", "fields": [
            {"name": "question_1", "type": "textarea"},
        ]},
        {"required": True, "label": "I accept arbitration", "fields": [
            {"name": "question_2", "type": "input_text"},
        ]},
    ]}
    network = []

    def fetch(request):
        network.append(request.method)
        return httpx.Response(200, json=current)

    app.state.discovery_transport = httpx.MockTransport(fetch)
    base = f"/api/v1/sources/greenhouse/postings/{posting_id}"
    review = base + "/question-review"
    assert client.get(review, headers=HEADERS).status_code == 404
    form = client.post(base + "/application-questions", headers=HEADERS).json()
    assert form["status"] == "NEEDS_ACTION" and form["writable_questions"] == [0]
    payload = {"form_sha256": form["form_sha256"], "revision": form["revision"], "index": 0,
               "answer": "I maintained a Python API."}
    legal = client.put(review, headers=HEADERS, json={**payload, "index": 1})
    assert legal.status_code == 422 and legal.json()["detail"] == "QUESTION_REQUIRES_MANUAL_HANDOFF"
    response = client.put(review, headers=HEADERS, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "NEEDS_ACTION"
    assert client.put(review, headers=HEADERS, json=payload).status_code == 409
    assert client.get(review, headers=HEADERS).json()["answers"] == {"0": payload["answer"]}
    assert network == ["GET"]
    unchanged = client.post(base + "/application-questions", headers=HEADERS).json()
    assert unchanged["answers"] == {"0": payload["answer"]}
    current["questions"][0]["label"] = "Describe a production data migration"
    changed = client.post(base + "/application-questions", headers=HEADERS).json()
    assert changed["form_sha256"] != form["form_sha256"]
    assert changed["answers"] == {}
    assert network == ["GET", "GET", "GET"]
    monkeypatch.delenv("LIVE_DISCOVERY_ENABLED")
    assert client.get(review, headers=HEADERS).json()["status"] == "STALE"
    from backend.app.db.models import AnswerBankItem
    with factory() as session:
        assert session.scalars(select(AnswerBankItem)).all() == []


def test_greenhouse_saves_a_current_choice_but_fences_legal_answers_and_option_drift(greenhouse_posting):
    app, client, _, posting_id = greenhouse_posting
    timezone = {"required": True, "label": "Which time zone do you usually work in?", "fields": [{
        "name": "question_1", "type": "multi_value_single_select",
        "values": [{"value": 31, "label": "Pacific"}, {"value": 32, "label": "Eastern"}],
    }]}
    legal = {**timezone, "label": "Are you subject to any non-compete agreements?"}
    app.state.discovery_transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
        "id": 206, "questions": [timezone, legal], "compliance": None, "demographic_questions": None,
    }))
    base = f"/api/v1/sources/greenhouse/postings/{posting_id}"
    form = client.post(base + "/application-questions", headers=HEADERS).json()
    assert form["writable_questions"] == [0]
    payload = {"form_sha256": form["form_sha256"], "revision": form["revision"], "index": 0, "answer": "Pacific"}
    review = base + "/question-review"
    assert client.put(review, headers=HEADERS, json={**payload, "answer": "Other"}).json() == {
        "detail": "QUESTION_ANSWER_NOT_OFFERED",
    }
    assert client.put(review, headers=HEADERS, json={**payload, "index": 1}).status_code == 422
    assert client.put(review, headers=HEADERS, json=payload).json()["answers"] == {"0": "Pacific"}
    assert client.get(review, headers=HEADERS).json()["answers"] == {"0": "Pacific"}
    timezone["fields"][0]["values"][0]["value"] = 42
    changed = client.post(base + "/application-questions", headers=HEADERS).json()
    assert changed["form_sha256"] != form["form_sha256"] and changed["answers"] == {}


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
    {"id": 206, "questions": [{"label": "Unexpected field", "required": True, "fields": [
        {"name": "question_1[]", "type": "input_text"},
    ]}]},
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
