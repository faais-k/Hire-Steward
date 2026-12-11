from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.app.adapters import source_registry
from backend.app.db.models import CapabilityPermission, DiscoveryCheckpoint, DiscoveryRun, JobPosting, JobSource
from backend.app.main import create_app
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


HEADERS = {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.delenv("LIVE_DISCOVERY_ENABLED", raising=False)
    monkeypatch.setenv(
        "HIRE_STEWARD_LIVE_DISCOVERY_BOARDS",
        " greenhouse/EXAMPLE-Company,greenhouse/a-second-board,ashby/example-company,lever/example-company ",
    )
    engine = create_migrated_sqlite_engine()
    factory = sessionmaker(bind=engine)
    app = create_app(session_factory=factory, enable_background_services=False)
    with TestClient(app, base_url="http://localhost") as client:
        yield app, client, factory
    engine.dispose()


def _configure_board(client, source="greenhouse"):
    created = client.post(
        f"/api/v1/sources/{source}/subscriptions",
        json={"employer_handle": "example-company", "display_name": "Example Company"},
        headers=HEADERS,
    )
    assert created.status_code == 201
    reviewed = client.patch(
        f"/api/v1/sources/{source}",
        json={
            "capability_status": "VERIFIED_READ_ONLY",
            "terms_reviewed_at": datetime.now(timezone.utc).isoformat(),
            "terms_review_reference": "Synthetic contract review",
            "is_enabled": True,
        },
        headers=HEADERS,
    )
    assert reviewed.status_code == 200
    return created.json()["id"]


def test_sync_returns_an_explicit_offline_gate_without_work(workspace):
    _, client, factory = workspace
    response = client.post("/api/v1/sources/greenhouse/sync", headers=HEADERS)
    assert response.status_code == 409
    assert response.json()["detail"] == "LIVE_DISCOVERY_DISABLED"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(DiscoveryRun)) == 0


def test_source_capabilities_identify_supported_paths_without_enabling_them(workspace):
    _, client, _ = workspace
    response = client.get("/api/v1/sources", headers=HEADERS)
    assert response.status_code == 200
    sources = {source["source_name"]: source for source in response.json()}
    assert {name: source["supported_actions"] for name, source in sources.items()} == {
        "ashby": ["PUBLIC_READ", "MANUAL_ONLY"],
        "fixtures": ["UNSUPPORTED"],
        "greenhouse": ["PUBLIC_READ", "PUBLIC_FORM_PREVIEW", "MANUAL_ONLY"],
        "lever": ["PUBLIC_READ", "AUTHORIZED_API_SUBMIT"],
        "manual": ["MANUAL_ONLY"],
    }
    assert all(not source["live_fetching_enabled"] for source in sources.values())


def test_operation_metadata_separates_public_reads_from_employer_authority(workspace):
    _, client, _ = workspace
    sources = {source["source_name"]: source for source in client.get("/api/v1/sources", headers=HEADERS).json()}
    lever = {item["operation"]: item for item in sources["lever"]["capabilities"]}
    assert lever["DISCOVER_LIST"]["principal"] == "LOCAL_OPERATOR"
    assert lever["DISCOVER_LIST"]["state"] == "DISABLED"
    assert lever["API_SUBMIT"]["principal"] == "EMPLOYER"
    assert lever["API_SUBMIT"]["state"] == "REQUIRES_EXTERNAL_AUTHORITY"
    assert lever["API_SUBMIT"]["tier"] == 5
    greenhouse = {item["operation"]: item for item in sources["greenhouse"]["capabilities"]}
    assert greenhouse["READ_QUESTIONS"]["operation"] != greenhouse["DISCOVER_LIST"]["operation"]
    assert greenhouse["MANUAL_HANDOFF"]["tier"] == 4


def test_manual_job_identity_uses_exact_provider_link_as_review_evidence(workspace):
    _, client, _ = workspace
    response = client.post("/api/v1/jobs/intake", headers=HEADERS, json={
        "title": "Engineer", "employer_name": "Example Company",
        "description_plain": "Build production software on a cross-functional engineering team.",
        "canonical_url": "https://jobs.lever.co/example-company/00000000-1234-5678-9000-000000000000?utm_source=feed",
    })
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/v1/jobs/{response.json()['id']}", headers=HEADERS).json()
    assert detail["job_identity"]["state"] == "POSSIBLE"
    assert detail["job_identity"]["verified_match_id"] is None


def test_board_permission_is_exact_nontransitive_and_origin_guarded(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client)
    route = f"/api/v1/sources/greenhouse/subscriptions/{subscription_id}"
    patch = {"operation": "DISCOVER_LIST", "is_enabled": False}
    assert client.patch(route, json=patch, headers={**HEADERS, "origin": "https://other.test"}).status_code == 403
    assert client.patch(route, json={**patch, "operation": "API_SUBMIT"}, headers=HEADERS).status_code == 422
    assert client.patch(route.replace("greenhouse", "lever"), json=patch, headers=HEADERS).status_code == 404
    response = client.patch(route, json=patch, headers=HEADERS)
    assert response.status_code == 200
    operations = {item["operation"]: item for item in response.json()["capabilities"]}
    assert operations["DISCOVER_LIST"]["reason"] == "SOURCE_OPERATION_REVOKED"
    assert operations["API_SUBMIT"]["state"] == "UNSUPPORTED"
    calls = []
    app.state.discovery_transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"jobs": []}))
    result = client.post("/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
    assert result.status_code == 409 and result.json()["detail"] == "SOURCE_OPERATION_REVOKED"
    assert calls == []
    with factory() as session:
        grant = session.get(CapabilityPermission, (subscription_id, "DISCOVER_LIST"))
        assert grant.revoked_at is not None and grant.method == "GET"
        assert session.get(CapabilityPermission, (subscription_id, "READ_QUESTIONS")) is None


def test_revocation_during_response_preserves_uncommitted_page(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client)
    route = f"/api/v1/sources/greenhouse/subscriptions/{subscription_id}"

    def fetch(request):
        stopped = client.patch(route, json={"operation": "DISCOVER_LIST", "is_enabled": False}, headers=HEADERS)
        assert stopped.status_code == 200
        restored = client.patch(route, json={"operation": "DISCOVER_LIST", "is_enabled": True}, headers=HEADERS)
        assert restored.status_code == 200
        return httpx.Response(200, json={"jobs": [{"id": 42, "title": "Engineer", "content": "Build software."}]})

    app.state.discovery_transport = httpx.MockTransport(fetch)
    result = client.post("/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
    assert result.status_code == 409 and result.json()["detail"] == "SOURCE_OPERATION_REVOKED"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(JobPosting)) == 0
        run = session.scalars(select(DiscoveryRun)).one()
        assert run.status == "FAILED" and run.items_seen_count == 0


def test_revocation_on_later_page_preserves_committed_cursor_and_observations(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client, "lever")
    requests = []

    def fetch(request):
        requests.append(int(request.url.params["skip"]))
        limit = int(request.url.params["limit"])
        if requests[-1] == 0:
            return httpx.Response(200, json=[{"id": f"case-{i}", "text": "Backend Engineer"} for i in range(limit)])
        route = f"/api/v1/sources/lever/subscriptions/{subscription_id}"
        assert client.patch(route, json={"operation": "DISCOVER_LIST", "is_enabled": False}, headers=HEADERS).status_code == 200
        return httpx.Response(200, json=[{"id": "denied-later-page", "text": "Backend Engineer"}])

    app.state.discovery_transport = httpx.MockTransport(fetch)
    denied = client.post("/api/v1/sources/lever/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
    assert denied.status_code == 409 and denied.json()["detail"] == "SOURCE_OPERATION_REVOKED"
    assert len(requests) == 2 and requests[0] == 0 and requests[1] > 0
    with factory() as session:
        run = session.scalars(select(DiscoveryRun)).one()
        assert run.status == "FAILED" and run.current_skip == requests[0]
        assert run.items_seen_count == requests[1]
        stored = session.scalars(select(JobPosting)).all()
        assert {row.posting_id for row in stored} == {f"case-{i}" for i in range(requests[1])}
        assert all(row.lifecycle_status == "ACTIVE" for row in stored)


def test_expired_read_permission_agrees_with_catalog_and_does_not_reach_transport(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client)
    route = f"/api/v1/sources/greenhouse/subscriptions/{subscription_id}"
    assert client.patch(route, json={"operation": "DISCOVER_LIST", "is_enabled": True}, headers=HEADERS).status_code == 200
    with factory.begin() as session:
        grant = session.get(CapabilityPermission, (subscription_id, "DISCOVER_LIST"))
        grant.approved_at = datetime.now(timezone.utc) - timedelta(days=2)
        grant.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    row = client.get("/api/v1/sources/greenhouse/subscriptions", headers=HEADERS).json()[0]
    actions = {item["operation"]: item for item in row["capabilities"]}
    assert actions["DISCOVER_LIST"]["reason"] == "SOURCE_OPERATION_EXPIRED"
    calls = []
    app.state.discovery_transport = httpx.MockTransport(lambda request: calls.append(request))
    denied = client.post("/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
    assert denied.status_code == 409 and denied.json()["detail"] == "SOURCE_OPERATION_EXPIRED"
    assert not calls


def test_native_id_reused_by_two_boards_cannot_select_an_arbitrary_posting(workspace, monkeypatch):
    app, client, _ = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    first = _configure_board(client)
    other = client.post("/api/v1/sources/greenhouse/subscriptions", json={"employer_handle": "a-second-board"}, headers=HEADERS)
    assert other.status_code == 201
    app.state.discovery_transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"jobs": [
        {"id": 42, "title": "Engineer", "content": "Build software."},
    ]}))
    for subscription_id in (first, other.json()["id"]):
        response = client.post("/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS)
        assert response.status_code == 200, response.text
    response = client.get("/api/v1/jobs/42", headers=HEADERS)
    assert response.status_code == 409 and response.json()["detail"] == "POSTING_ID_AMBIGUOUS"


def test_live_sync_denies_a_reviewed_board_without_operator_authorization(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "greenhouse/example-company-other")
    subscription_id = _configure_board(client)
    calls = []

    def fetch(request):
        calls.append(request)
        return httpx.Response(200, json={"jobs": []})

    app.state.discovery_transport = httpx.MockTransport(fetch)
    response = client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "SOURCE_BOARD_NOT_ALLOWED"
    assert calls == []
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(DiscoveryRun)) == 0
        assert session.get(DiscoveryCheckpoint, subscription_id).consecutive_failure_count == 0


def test_subscription_lifecycle_is_source_scoped(workspace):
    _, client, factory = workspace
    subscription_id = _configure_board(client)
    duplicate = client.post(
        "/api/v1/sources/greenhouse/subscriptions",
        json={"employer_handle": "example-company"},
        headers=HEADERS,
    )
    assert duplicate.status_code == 409
    invalid = client.post(
        "/api/v1/sources/greenhouse/subscriptions",
        json={"employer_handle": "not a board handle"},
        headers=HEADERS,
    )
    assert invalid.status_code == 422
    wrong_source = client.patch(
        f"/api/v1/sources/ashby/subscriptions/{subscription_id}",
        json={"is_enabled": False},
        headers=HEADERS,
    )
    assert wrong_source.status_code == 404
    disabled = client.patch(
        f"/api/v1/sources/greenhouse/subscriptions/{subscription_id}",
        json={"is_enabled": False},
        headers=HEADERS,
    )
    assert disabled.status_code == 200
    subscriptions = client.get("/api/v1/sources/greenhouse/subscriptions", headers=HEADERS)
    assert [(sub["id"], sub["is_enabled"]) for sub in subscriptions.json()] == [(subscription_id, False)]
    with factory() as session:
        assert session.get(DiscoveryCheckpoint, subscription_id) is not None


def test_live_opt_in_sync_persists_all_pages_through_public_transport(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("GREENHOUSE_API_BASE_URL", "https://invalid.example")
    subscription_id = _configure_board(client)

    def get_board(request):
        assert str(request.url) == "https://boards-api.greenhouse.io/v1/boards/example-company/jobs?content=true"
        assert request.method == "GET"
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"jobs": [
            {
                "id": index, "title": f"AI Engineer {index}", "location": {"name": "Remote"},
                "absolute_url": f"https://boards.greenhouse.io/example-company/jobs/{index}",
                "content": "<p>Build retrieval and evaluation pipelines.</p>",
            }
            for index in range(1, 102)
        ]})

    app.state.discovery_transport = httpx.MockTransport(get_board)
    result = client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS
    )
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "COMPLETED"
    assert result.json()["jobs_ingested"] == 101
    assert result.json()["pages_processed"] == 2
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(JobPosting)) == 101
        assert session.get(DiscoveryCheckpoint, subscription_id).last_successful_run_at is not None
    assert client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS
    ).status_code == 429


def test_discovery_applies_persisted_role_settings_without_dropping_ats_rows(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client)
    titles_and_departments = [
        ("AI Engineer", "Engineering"),
        ("Data Scientist", "Applied AI"),
        ("Backend Engineer", "Applied AI"),
        ("Accountant", "Finance"),
    ]
    app.state.discovery_transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"jobs": [
        {
            "id": index, "title": title, "departments": [{"name": department}],
            "absolute_url": f"https://boards.greenhouse.io/example-company/jobs/{index}",
        }
        for index, (title, department) in enumerate(titles_and_departments, 1)
    ]}))
    result = client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": subscription_id}, headers=HEADERS
    )
    assert result.status_code == 200, result.text
    assert result.json()["jobs_ingested"] == 4

    visible = client.get("/api/v1/jobs").json()["items"]
    assert {item["title"] for item in visible} == {"AI Engineer", "Backend Engineer"}
    all_postings = {
        item["title"]: item
        for item in client.get("/api/v1/jobs?include_filtered=true").json()["items"]
    }
    excluded = all_postings["Data Scientist"]
    assert excluded["targeting_status"] == "FILTERED_OUT"
    assert excluded["targeting_reason"] == "BROADENED_ROLES_DISABLED"
    assert all_postings["Accountant"]["targeting_reason"] == "OUTSIDE_TARGET_ROLES"
    detail = client.get(f"/api/v1/jobs/{excluded['id']}")
    assert detail.status_code == 200
    assert detail.json()["posting"]["targeting_status"] == "FILTERED_OUT"

    update = client.patch(
        "/api/v1/settings",
        json={"target_roles": ["Data Scientist"], "allow_broadened_roles": True},
        headers=HEADERS,
    )
    assert update.status_code == 200, update.text
    visible = client.get("/api/v1/jobs").json()["items"]
    assert [item["title"] for item in visible] == ["Data Scientist"]
    assert visible[0]["id"] == excluded["id"]
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(JobPosting)) == 4


def test_provider_access_denial_pauses_source_without_returning_provider_body(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client, "ashby")
    app.state.discovery_transport = httpx.MockTransport(
        lambda _: httpx.Response(403, text="CAPTCHA: provider diagnostic text")
    )
    response = client.post(
        "/api/v1/sources/ashby/sync", json={"subscription_id": subscription_id}, headers=HEADERS
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "MANUAL_ACTION_REQUIRED"
    with factory() as session:
        assert not session.get(JobSource, "ashby").is_enabled
        run = session.scalar(select(DiscoveryRun))
        assert "provider diagnostic text" not in (run.error_message_redacted or "")


def test_redirect_is_reported_without_requesting_another_origin(workspace, monkeypatch):
    app, client, _ = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    subscription_id = _configure_board(client, "lever")
    requests = []

    def handler(request):
        requests.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://invalid.example/board"})

    app.state.discovery_transport = httpx.MockTransport(handler)
    response = client.post(
        "/api/v1/sources/lever/sync", json={"subscription_id": subscription_id}, headers=HEADERS
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "HTTP_302"
    assert requests == ["api.lever.co"]


def test_sync_budget_survives_losing_process_request_history(workspace, monkeypatch):
    app, client, _ = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    first_board = _configure_board(client)
    second_board = client.post(
        "/api/v1/sources/greenhouse/subscriptions",
        json={"employer_handle": "a-second-board"}, headers=HEADERS,
    ).json()["id"]
    assert client.patch(
        "/api/v1/sources/greenhouse", json={"rate_limit_requests_per_minute": 1}, headers=HEADERS,
    ).status_code == 200
    monkeypatch.setattr(source_registry, "_request_times", {}, raising=False)
    monkeypatch.setattr(source_registry, "_blocked_until", {}, raising=False)
    requests = []

    def fetch(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"jobs": []})

    app.state.discovery_transport = httpx.MockTransport(fetch)
    assert client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": first_board}, headers=HEADERS,
    ).status_code == 200

    # The next request has the same database but no memory from the first process.
    monkeypatch.setattr(source_registry, "_request_times", {}, raising=False)
    blocked = client.post(
        "/api/v1/sources/greenhouse/sync", json={"subscription_id": second_board}, headers=HEADERS,
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "RATE_LIMIT_EXCEEDED"
    assert requests == ["/v1/boards/example-company/jobs"]


def test_provider_retry_after_survives_app_restart_without_tripping_breaker(workspace, monkeypatch):
    app, client, factory = workspace
    monkeypatch.setenv("LIVE_DISCOVERY_ENABLED", "true")
    board = _configure_board(client, "lever")
    monkeypatch.setattr(source_registry, "_request_times", {}, raising=False)
    monkeypatch.setattr(source_registry, "_blocked_until", {}, raising=False)
    requests = []

    def fetch(request):
        requests.append(request.url.path)
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, json=[])

    app.state.discovery_transport = httpx.MockTransport(fetch)
    path = "/api/v1/sources/lever/sync"
    throttled = client.post(path, json={"subscription_id": board}, headers=HEADERS)
    assert throttled.status_code == 429
    assert throttled.headers["Retry-After"] == "120"

    monkeypatch.setattr(source_registry, "_request_times", {}, raising=False)
    monkeypatch.setattr(source_registry, "_blocked_until", {}, raising=False)
    reopened = create_app(session_factory=factory, enable_background_services=False)
    reopened.state.discovery_transport = httpx.MockTransport(fetch)
    with TestClient(reopened, base_url="http://localhost") as new_client:
        for _ in range(3):
            response = new_client.post(path, json={"subscription_id": board}, headers=HEADERS)
            assert response.status_code == 429
            assert response.json()["detail"] == "RATE_LIMIT_EXCEEDED"
            assert 0 < int(response.headers["Retry-After"]) <= 120
    assert requests == ["/v0/postings/example-company"]
    with factory() as session:
        checkpoint = session.get(DiscoveryCheckpoint, board)
        assert not checkpoint.circuit_breaker_tripped
        assert checkpoint.consecutive_failure_count == 0
