"""Execute shared API contracts and an isolated local workflow against the mounted app."""

import base64
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib
import re
from uuid import uuid4

from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.github_evidence import GitHubEvidenceClient
from backend.app.api.dependencies import require_local_same_origin
from backend.app.api.routes.candidate_profile import get_github_evidence_client
from backend.app.domain.user_settings import UserSettingsError
from backend.app.evidence_config import EvidenceSettings
from backend.app import main
from backend.app.services.background_worker import enqueue_task
from backend.app.services.submission_orchestrator import issue_permit, reserve_delivery, settle_delivery
from backend.app.services.vector_store import PersistentVectorStore, VectorSyncService
from backend.tests.integration.conftest import upgrade
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from backend.tests.trusted_compensation_fixtures import seed_trusted_compensation


METHODS = {"get", "post", "patch", "put", "delete"}
LOCAL_HEADERS = {"Origin": "http://localhost"}
ABSENT_ID = "aef239f9-d5cc-4949-8476-98ff5a6aca0b"


def api_routes(routes) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute) and route.include_in_schema:
            yield route
        elif original_router := getattr(route, "original_router", None):
            yield from api_routes(original_router.routes)


def operations(app: FastAPI) -> dict[tuple[str, str], dict]:
    return {
        (method.upper(), path): operation
        for path, methods in app.openapi()["paths"].items()
        for method, operation in methods.items()
        if method in METHODS
    }


def has_origin_guard(dependant) -> bool:
    return dependant.call is require_local_same_origin or any(
        has_origin_guard(child) for child in dependant.dependencies
    )


def concrete_path(path: str) -> str:
    return re.sub(
        r"\{([^}]+)\}",
        lambda parameter: "greenhouse" if parameter.group(1) == "source_name" else ABSENT_ID,
        path,
    )


@contextmanager
def mounted_contract_app(root, factory):
    frontend = root / "frontend"
    frontend.mkdir()
    (frontend / "index.html").write_text("<title>Contract workspace</title>", encoding="utf-8")
    vector_index = PersistentVectorStore(root / "vector-index")
    ai_routes = importlib.import_module("backend.app.api.routes.ai_router")
    try:
        with pytest.MonkeyPatch.context() as settings:
            settings.setattr(main, "FRONTEND_DIST", frontend)
            settings.setattr(ai_routes, "vector_store", vector_index)
            settings.setattr(ai_routes, "vector_sync_service", VectorSyncService(vector_index))
            settings.setenv("LIVE_DISCOVERY_ENABLED", "false")
            settings.setenv("HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", "false")
            settings.setenv("HIRE_STEWARD_ENABLE_GMAIL_SEND", "false")
            settings.setenv("HIRE_STEWARD_ENABLE_GMAIL_DRAFTS", "false")
            settings.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://127.0.0.1:1")
            settings.delenv("HIRE_STEWARD_PROVIDER_VAULT_DIR", raising=False)
            settings.delenv("HIRE_STEWARD_PROVIDER_VAULT_KEY", raising=False)
            settings.setenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION", "false")
            settings.delenv("EVIDENCE_GITHUB_REPOSITORIES", raising=False)
            settings.delenv("HIRE_STEWARD_PROVIDER_CONFIG_FILE", raising=False)
            for provider in ("GROQ", "GEMINI", "OPENAI", "ANTHROPIC"):
                settings.delenv(f"HIRE_STEWARD_{provider}_API_KEY", raising=False)
            for name in ("CLIENT_ID", "CLIENT_SECRET", "TOKEN_KEY", "TOKEN_DIR"):
                settings.delenv(f"HIRE_STEWARD_GMAIL_{name}", raising=False)
            yield main.create_app(
                session_factory=factory,
                evidence_settings=EvidenceSettings(storage_root=root / "evidence"),
                enable_background_services=False,
            )
    finally:
        vector_index.close()


@pytest.fixture(scope="module")
def contract_app(tmp_path_factory):
    engine = create_migrated_sqlite_engine()
    try:
        root = tmp_path_factory.mktemp("mounted-api")
        with mounted_contract_app(root, sessionmaker(bind=engine, expire_on_commit=False)) as app:
            yield app
    finally:
        engine.dispose()


def test_all_mounted_operations_enforce_loopback_and_modifying_origin(contract_app):
    assert_operation_access_guards(contract_app)


def assert_operation_access_guards(contract_app):
    contract = operations(contract_app)
    routes = {
        (method, route.path): route
        for route in api_routes(contract_app.routes)
        for method in route.methods
    }
    assert routes.keys() == contract.keys()
    assert Counter(method for method, _ in contract) == {
        "GET": 59, "POST": 71, "PATCH": 8, "PUT": 8, "DELETE": 2,
    }
    assert len({operation["operationId"] for operation in contract.values()}) == len(contract)

    with (
        TestClient(contract_app, base_url="http://localhost", client=("192.0.2.8", 50000)) as remote,
        TestClient(contract_app, base_url="http://localhost") as local,
    ):
        for (method, path), route in routes.items():
            url = concrete_path(path)
            declared = contract[method, path]["responses"]["403"]
            assert resolve_schema(contract_app, declared["content"]["application/json"]["schema"])["properties"]["detail"]["type"] == "string"
            denied = remote.request(method, url, headers=LOCAL_HEADERS)
            assert (denied.status_code, denied.json()) == (403, {"detail": "LOCAL_LOOPBACK_REQUIRED"}), (method, path)
            assert denied.headers["cross-origin-resource-policy"] == "same-origin", (method, path)
            assert denied.headers["x-content-type-options"] == "nosniff", (method, path)
            if method != "GET" or path in {
                "/api/v1/data/export", "/api/v1/campaign/candidates/{candidate_id}/draft",
                "/api/v1/preparation/plan/current/{posting_id}",
                "/api/v1/profile/knowledge",
                "/api/v1/evidence/sources",
                "/api/v1/preparation/plan/{plan_id}/export.docx",
                "/api/v1/preparation/plan/{plan_id}/export.pdf",
                "/api/v1/preparation/plan/{plan_id}/export.tex",
                "/api/v1/integrations/gmail/status",
                "/api/v1/integrations/gmail/drafts/status",
                "/api/v1/integrations/gmail/drafts/plans/{plan_id}",
                "/api/v1/ai/providers/vault",
                "/api/v1/integrations/connections",
                "/api/v1/integrations/lever/standing",
                "/api/v1/sources/greenhouse/postings/{posting_id}/question-review",
                "/api/v1/integrations/gmail/plans/{plan_id}/delivery",
                "/api/v1/integrations/browser/plans/{plan_id}/delivery",
                "/api/v1/integrations/browser/plans/{plan_id}/site-permission",
            }:
                assert has_origin_guard(route.dependant), (method, path)
                for headers in ({}, {"Origin": "http://localhost:4100"}):
                    missing_origin = local.request(method, url, headers=headers)
                    assert (missing_origin.status_code, missing_origin.json()) == (
                        403, {"detail": "LOCAL_SAME_ORIGIN_REQUIRED"},
                    ), (method, path)


def test_declared_json_body_and_numeric_query_operations_reject_malformed_input(contract_app):
    assert_operation_input_validation(contract_app)


def assert_operation_input_validation(contract_app):
    exercised = Counter()
    with TestClient(contract_app, base_url="http://localhost") as client:
        for (method, path), operation in operations(contract_app).items():
            request_body = operation.get("requestBody", {}).get("content", {})
            if "application/json" in request_body:
                result = client.request(
                    method, concrete_path(path), content=b"[",
                    headers={**LOCAL_HEADERS, "Content-Type": "application/json"},
                )
                assert (result.status_code, result.json()) == (422, {"detail": "INVALID_REQUEST"}), (method, path)
                wrong_type = client.request(method, concrete_path(path), json=0, headers=LOCAL_HEADERS)
                assert (wrong_type.status_code, wrong_type.json()) == (422, {"detail": "INVALID_REQUEST"}), (method, path)
                exercised["body"] += 1

            for parameter in operation.get("parameters", []):
                if parameter["in"] != "query" or parameter["schema"].get("type") not in {"integer", "boolean"}:
                    continue
                result = client.request(
                    method, concrete_path(path), params={parameter["name"]: "invalid-value"},
                    headers=LOCAL_HEADERS,
                )
                assert (result.status_code, result.json()) == (422, {"detail": "INVALID_REQUEST"}), (
                    method, path, parameter["name"],
                )
                exercised["query"] += 1
    assert exercised == {"body": 64, "query": 13}


def test_validation_error_openapi_matches_the_redacted_wire_response(contract_app):
    with TestClient(contract_app, base_url="http://localhost") as client:
        result = client.post("/api/v1/interview/evaluate", json={}, headers=LOCAL_HEADERS)
    assert (result.status_code, result.json()) == (422, {"detail": "INVALID_REQUEST"})
    for key, operation in operations(contract_app).items():
        response = operation["responses"].get("422")
        if response is None:
            continue
        schema = response["content"]["application/json"]["schema"]
        schema = resolve_schema(contract_app, schema)
        assert schema["properties"]["detail"]["type"] == "string", key


def resolve_schema(app, schema):
    if "$ref" in schema:
        return app.openapi()["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
    return schema


def test_candidate_qa_reports_canonical_failure_without_storage_details(contract_app, monkeypatch):
    ai_routes = importlib.import_module("backend.app.api.routes.ai_router")

    def fail_to_read(**kwargs):
        raise OperationalError("fixture driver message", {}, RuntimeError("unavailable"))

    monkeypatch.setattr(ai_routes.rag_service, "query_and_synthesize", fail_to_read)
    with TestClient(contract_app, base_url="http://localhost") as client:
        result = client.post(
            "/api/v1/ai/answer-question",
            headers=LOCAL_HEADERS,
            json={"question": "What database work did I do?"},
        )
    assert result.status_code == 503
    assert result.json() == {"detail": "CANDIDATE_EVIDENCE_UNAVAILABLE"}


@pytest.mark.parametrize(("method", "path", "fields", "errors"), [
    ("GET", "/health", {"status"}, set()),
    ("GET", "/ready", {"status"}, {503}),
    ("POST", "/api/v1/ai/answer-question", {"answer", "source", "provenance"}, {503}),
    ("GET", "/api/v1/ai/vector/status", {"storage_engine", "vector_count", "job_vector_count"}, {503}),
    ("POST", "/api/v1/ai/vector/rebuild", {"indexed_facts", "indexed_jobs"}, {503}),
    ("GET", "/api/v1/settings", {"minimum_compensation", "auto_tailor_enabled", "auto_tailor_resume"}, {503}),
    ("PATCH", "/api/v1/settings", {"minimum_compensation", "daily_application_cap"}, {422, 503}),
    ("PUT", "/api/v1/settings", {"minimum_compensation", "daily_application_cap"}, {422, 503}),
    ("GET", "/api/v1/answers", {"fact_ids", "reuse_consent", "version"}, {503}),
    ("POST", "/api/v1/answers", {"fact_ids", "reuse_consent", "version"}, {422, 503}),
    ("GET", "/api/v1/answers/{answer_id}", {"id", "is_revoked"}, {404, 503}),
    ("PATCH", "/api/v1/answers/{answer_id}", {"id", "is_revoked"}, {404, 422, 503}),
    ("DELETE", "/api/v1/answers/{answer_id}", {"id", "is_revoked"}, {404, 503}),
    ("GET", "/api/v1/sources", {"source_name", "live_fetching_enabled"}, {503}),
    ("PATCH", "/api/v1/sources/{source_name}", {"source_name", "terms_review_reference"}, {400, 404, 503}),
    ("GET", "/api/v1/sources/{source_name}/subscriptions", {"employer_handle"}, {404, 409, 503}),
    ("POST", "/api/v1/sources/{source_name}/subscriptions", {"employer_handle"}, {404, 409, 503}),
    ("PATCH", "/api/v1/sources/{source_name}/subscriptions/{subscription_id}", {"employer_handle"}, {404, 409, 503}),
    ("POST", "/api/v1/sources/{source_name}/sync", {"run_id", "jobs_ingested"}, {404, 409, 429, 502, 503}),
    ("GET", "/api/v1/system/status", {"database", "worker", "scheduler", "queue"}, set()),
    ("POST", "/api/v1/system/worker/pause", {"status", "worker_id"}, {503}),
    ("POST", "/api/v1/system/worker/resume", {"status", "worker_id"}, {503}),
    ("GET", "/api/v1/system/tasks", {"tasks", "total", "offset"}, set()),
    ("GET", "/api/v1/system/tasks/{task_id}", {"id", "runs", "discovery_outcome"}, {404, 503}),
    ("POST", "/api/v1/system/tasks/{task_id}/retry", {"status", "task_id"}, {404, 409, 503}),
    ("POST", "/api/v1/system/tasks/{task_id}/cancel", {"status", "task_id"}, {404, 409, 503}),
    ("GET", "/api/v1/system/activity", {"type", "timestamp", "metadata"}, set()),
    ("GET", "/api/v1/documents", {"document_id", "state", "retired_at"}, {503}),
    ("POST", "/api/v1/documents", {"document_id", "state"}, {422, 503}),
    ("GET", "/api/v1/documents/{document_id}", {"document_id", "display_name"}, {404, 503}),
    ("POST", "/api/v1/documents/{document_id}/retire", {"document_id", "retired_at"}, {404, 503}),
    ("GET", "/api/v1/documents/{document_id}/versions", {"blob_hash", "media_type", "byte_size"}, {404, 503}),
    ("GET", "/api/v1/profile/documents/{document_id}/versions/{version_id}/preview", {"document_version_id", "raw_text", "sections"}, {404, 409, 503}),
    ("POST", "/api/v1/documents/{document_id}/versions", {"blob_hash", "media_type", "byte_size"}, {404, 409, 413, 415, 422, 503}),
    ("GET", "/api/v1/facts", {"fact_id", "value", "verification_state"}, {503}),
    ("POST", "/api/v1/facts", {"fact_id", "value", "verification_state"}, {422, 503}),
    ("GET", "/api/v1/facts/{fact_id}", {"fact_id", "fact_type"}, {404, 503}),
    ("POST", "/api/v1/facts/{fact_id}/provenance", {"provenance_id", "byte_start", "evidence_hash"}, {404, 409, 422, 503}),
    ("GET", "/api/v1/facts/{fact_id}/provenance", {"provenance_id", "byte_start", "evidence_hash"}, {404, 503}),
    ("POST", "/api/v1/facts/{fact_id}/verify", {"fact_id", "verification_state"}, {404, 422, 503}),
    ("POST", "/api/v1/facts/{fact_id}/reject", {"fact_id", "verification_state"}, {404, 503}),
    ("GET", "/api/v1/profile", {"profile", "completeness", "full_name", "skills_flat"}, {503}),
    ("PUT", "/api/v1/profile", {"profile", "completeness", "full_name", "skills_flat"}, {422, 503}),
    ("POST", "/api/v1/profile/completeness", {"score", "percentage", "missing_elements"}, {422}),
    ("POST", "/api/v1/profile/parse-document", {"sections", "original_sha256"}, {400, 413, 422, 503}),
    ("GET", "/api/v1/profile/evidence/github/repositories", {"repositories"}, set()),
    ("POST", "/api/v1/profile/evidence/github/preview", {"document_version_id", "raw_text", "original_sha256"}, {403, 404, 422, 502}),
    ("POST", "/api/v1/profile/evidence/github/import", {"document_version_id", "metadata"}, {403, 404, 409, 422, 502, 503}),
    ("POST", "/api/v1/profile/evidence/review", {"facts"}, {404, 409, 422, 503}),
    ("POST", "/api/v1/profile/map-fact", {"fact_id", "provenance_id", "document_version_id"}, {404, 409, 422, 503}),
])
def test_core_openapi_describes_success_fields_and_business_errors(contract_app, method, path, fields, errors):
    responses = operations(contract_app)[method, path]["responses"]
    success = responses.get("200", responses.get("201"))
    shape = resolve_schema(contract_app, success["content"]["application/json"]["schema"])
    if shape.get("type") == "array":
        shape = resolve_schema(contract_app, shape["items"])
    assert fields <= shape.get("properties", {}).keys()
    for status in errors:
        content = responses[str(status)]["content"]["application/json"]
        assert resolve_schema(contract_app, content["schema"])["properties"]["detail"]["type"] == "string"


def test_incomplete_provenance_mapping_creates_no_fact(contract_app):
    with TestClient(contract_app, base_url="http://localhost") as client:
        body = {"fact_type": "SKILL", "value": {"name": "Python"}}
        malformed = client.post(
            "/api/v1/profile/map-fact",
            json={**body, "document_version_id": "0" * 36, "byte_start": 0},
            headers=LOCAL_HEADERS,
        )
        assert malformed.status_code == 422
        assert malformed.json() == {"detail": "INVALID_PROVENANCE_SPAN"}
        assert client.get("/api/v1/facts").json() == []
        manual = client.post("/api/v1/profile/map-fact", json=body, headers=LOCAL_HEADERS)
        assert manual.status_code == 201
        assert manual.json()["verification_state"] == "UNREVIEWED"
        assert manual.json()["provenance_id"] is None


def test_invalid_combined_settings_compensation_leaves_both_settings_unchanged(contract_app):
    with TestClient(contract_app, base_url="http://localhost") as client:
        previous = client.get("/api/v1/settings").json()
        new_cap = 9 if previous["daily_application_cap"] != 9 else 8
        for invalid in (
            {"amount": "250000", "currency": "USD"},
            {"amount": "250000", "period": "MONTH"},
            {"amount": "2.5e5"},
            {"amount": 250000},
        ):
            response = client.patch("/api/v1/settings", headers=LOCAL_HEADERS, json={
                "daily_application_cap": new_cap,
                "minimum_compensation": invalid,
            })
            assert response.status_code == 422
            assert client.get("/api/v1/settings").json() == previous


def test_settings_database_error_exposes_only_stable_code(contract_app, monkeypatch):
    from backend.app.services import user_settings

    def unavailable(_session):
        raise UserSettingsError("FAILED_TO_LOAD_SETTINGS: private connection information")

    monkeypatch.setattr(user_settings, "get_user_settings", unavailable)
    with TestClient(contract_app, base_url="http://localhost") as client:
        result = client.get("/api/v1/settings")
    assert (result.status_code, result.json()) == (503, {"detail": "FAILED_TO_LOAD_SETTINGS"})


def test_answer_update_errors_keep_saved_consent_and_version(contract_app):
    with TestClient(contract_app, base_url="http://localhost") as client:
        probe = WireProbe(client)
        missing = {"answer_id": ABSENT_ID}
        answer_route = "/answers/{answer_id}"
        for method in ("GET", "PATCH", "DELETE"):
            request = {"json": {"reuse_consent": True}} if method == "PATCH" else {}
            probe.call(method, answer_route, 404, path_params=missing, detail="ANSWER_NOT_FOUND", **request)
        saved = probe.call("POST", "/answers", 201, json={"question": "Rollback check", "answer": "Durable"})
        answer = {"answer_id": saved["id"]}
        probe.call("PATCH", answer_route, 422, path_params=answer, detail="INVALID_CATEGORY", json={
            "category": "invalid-category",
            "reuse_consent": True,
        })
        assert probe.call("GET", answer_route, path_params=answer) == saved
        probe.call("DELETE", answer_route, path_params=answer)


class WireProbe:
    def __init__(self, client: TestClient):
        self.client = client
        self.contract = operations(client.app)
        self.routes = {
            (method, route.path): route
            for route in api_routes(client.app.routes)
            for method in route.methods
        }
        self.statuses = {}

    def call(self, method, path, expected=200, *, media="application/json", detail=None, **request):
        template = path if path in {"/health", "/ready", "/workbench"} else f"/api/v1{path}"
        url = template.format(**request.pop("path_params", {}))
        headers = {**LOCAL_HEADERS, **request.pop("headers", {})}
        response = self.client.request(method, url, headers=headers, **request)
        key = method, template
        assert response.status_code == expected, (key, response.status_code, response.text)
        assert response.headers["content-type"].split(";")[0] == media, key
        self.statuses.setdefault(key, set()).add(expected)
        if response.is_success:
            documented = self.contract[key]["responses"].get(str(expected), {})
            assert media in documented.get("content", {}), (key, expected, media)
        if media != "application/json":
            return response.content
        payload = response.json()
        if detail is not None:
            assert payload == {"detail": detail}, (key, payload)
        if response.is_success and (field := self.routes[key].response_field):
            _, errors = field.validate(payload, loc=("response",))
            assert not errors, (key, errors)
        return payload


def exercise_system(probe):
    call = probe.call
    assert call("GET", "/health") == {"status": "ok"}
    assert call("GET", "/ready") == {"status": "ready"}
    assert call("GET", "/workbench", media="text/html") == b"<title>Contract workspace</title>"
    status = call("GET", "/system/status")
    assert status["database"]["connected"] is True
    assert status["storage"]["writable"] is True
    for action in ("pause", "resume"):
        call("POST", f"/system/worker/{action}", 503, detail="WORKER_UNAVAILABLE")

    with probe.client.app.state.session_factory.begin() as session:
        task, _ = enqueue_task(session, task_type="DOC_PARSE", payload={"synthetic": True})
        task.status = "FAILED"
        task.attempts_count = 3
        task_id = {"task_id": task.id}
    assert call("POST", "/system/tasks/{task_id}/retry", path_params=task_id)["status"] == "PENDING"
    detail = call("GET", "/system/tasks/{task_id}", path_params=task_id)
    assert detail["attempts_count"] == 0
    assert call("POST", "/system/tasks/{task_id}/cancel", path_params=task_id)["status"] == "CANCELLED"
    tasks = call("GET", "/system/tasks")["tasks"]
    assert next(item for item in tasks if item["id"] == task.id)["status"] == "CANCELLED"


def exercise_settings_and_sources(probe):
    call = probe.call
    policy = {"minimum_compensation": {"amount": "120000.00", "currency": "INR", "period": "YEAR"}}
    assert call("PATCH", "/settings/policies", json=policy)["minimum_compensation"]["amount"] == "120000.00"
    assert call("GET", "/settings/policies")["minimum_compensation"]["amount"] == "120000.00"
    assert call("PATCH", "/settings", json={"daily_application_cap": 8})["daily_application_cap"] == 8
    assert call("PUT", "/settings", json={"daily_application_cap": 9})["daily_application_cap"] == 9
    assert call("GET", "/settings")["daily_application_cap"] == 9
    report = call("POST", "/compensation/assessments", 201, json={
        "job_reference": "synthetic-contract-job",
        "reported_status": "PAID",
        "amount": "250000",
        "currency": "INR",
        "period": "YEAR",
    })
    assessment_id = {"assessment_id": report["assessment_id"]}
    assert report["outcome"] == "REVIEW_REQUIRED"
    assert call("GET", "/compensation/assessments/{assessment_id}", path_params=assessment_id) == report

    assert call("GET", "/sources/board-catalog") == []
    call("POST", "/sources/posting-link", 422, detail="POSTING_LINK_UNSUPPORTED",
         json={"url": "https://unapproved.example.com/posting"})
    call("POST", "/sources/posting-link", 409, detail="LIVE_DISCOVERY_DISABLED",
         json={"url": "https://job-boards.greenhouse.io/contract-employer/jobs/123"})
    source = {"source_name": "greenhouse"}
    patched = call("PATCH", "/sources/{source_name}", path_params=source, json={
        "is_enabled": True,
        "capability_status": "VERIFIED_READ_ONLY",
        "terms_reviewed_at": datetime.now(timezone.utc).isoformat(),
        "terms_review_reference": "Synthetic contract evidence",
    })
    assert patched["is_enabled"] is True
    persisted = next(item for item in call("GET", "/sources") if item["source_name"] == source["source_name"])
    assert persisted["is_enabled"] is True
    assert persisted["terms_review_reference"] == patched["terms_review_reference"]
    assert persisted["live_fetching_enabled"] is False
    subscription = call("POST", "/sources/{source_name}/subscriptions", 201, path_params=source, json={
        "employer_handle": "contract-employer",
    })
    call("POST", "/sources/{source_name}/subscriptions", 409, path_params=source,
         json={"employer_handle": "contract-employer"}, detail="SUBSCRIPTION_ALREADY_EXISTS")
    subscription_path = {**source, "subscription_id": subscription["id"]}
    call("PATCH", "/sources/{source_name}/subscriptions/{subscription_id}", 404,
         path_params={**subscription_path, "source_name": "lever"}, json={"is_enabled": False},
         detail="SUBSCRIPTION_NOT_FOUND")
    updated = call(
        "PATCH", "/sources/{source_name}/subscriptions/{subscription_id}",
        path_params=subscription_path, json={"is_enabled": False},
    )
    assert updated["is_enabled"] is False
    assert updated in call("GET", "/sources/{source_name}/subscriptions", path_params=source)
    call("POST", "/sources/{source_name}/sync", 409, path_params=source, detail="LIVE_DISCOVERY_DISABLED")
    call("POST", "/sources/greenhouse/postings/{posting_id}/application-questions", 409,
         path_params={"posting_id": ABSENT_ID}, detail="LIVE_DISCOVERY_DISABLED")
    checkpoint = "/sources/greenhouse/postings/{posting_id}/question-review"
    call("GET", checkpoint, 404, path_params={"posting_id": ABSENT_ID}, detail="QUESTION_REVIEW_NOT_FOUND")
    call("PUT", checkpoint, 404, path_params={"posting_id": ABSENT_ID}, detail="QUESTION_REVIEW_NOT_FOUND",
         json={"form_sha256": "a" * 64, "revision": 1, "index": 0, "answer": "Local test answer."})


def exercise_candidate_evidence(probe):
    call = probe.call
    assert call("GET", "/evidence/sources") == []
    call("POST", "/evidence/sources", 422, detail="INVALID_REQUEST",
         json={"root": "relative", "confirm_local_use": False})
    call("POST", "/evidence/sources", 422, detail="EVIDENCE_ROOT_UNAVAILABLE_OR_RESTRICTED",
         json={"root": "relative", "confirm_local_use": True})
    call("POST", "/evidence/sources", 403, detail="GITHUB_PRIVATE_AUTHORIZATION_REQUIRED",
         json={"root": "contract/missing", "kind": "GITHUB_PRIVATE", "selected_paths": ["README.md"], "confirm_local_use": True})
    source_path = {"source_id": ABSENT_ID}
    call("POST", "/evidence/sources/{source_id}/sync", 404, path_params=source_path,
         json={"full": False}, detail="EVIDENCE_SOURCE_NOT_FOUND")
    call("DELETE", "/evidence/sources/{source_id}", 404, path_params=source_path, detail="EVIDENCE_SOURCE_NOT_FOUND")
    profile = {"name": "Contract Candidate", "skills": [{"name": "Python"}]}
    assert call("PUT", "/profile", json=profile)["profile"]["name"] == profile["name"]
    assert call("GET", "/profile")["profile"]["name"] == profile["name"]
    assert call("POST", "/profile/completeness", json=profile)["percentage"] > 0

    document = call("POST", "/documents", 201, json={"display_name": "Contract evidence"})
    document_path = {"document_id": document["document_id"]}
    assert document in call("GET", "/documents")
    assert call("GET", "/documents/{document_id}", path_params=document_path) == document
    version_args = {
        "path_params": document_path,
        "content": b"Python",
        "headers": {"Content-Type": "text/plain", "X-Original-Filename": "synthetic.txt"},
    }
    call("POST", "/documents/{document_id}/versions", 415, path_params=document_path,
         detail="UNSUPPORTED_MEDIA_TYPE", content=b"Python")
    version = call("POST", "/documents/{document_id}/versions", 201, **version_args)
    assert call("POST", "/documents/{document_id}/versions", **version_args) == version
    assert call("GET", "/documents/{document_id}/versions", path_params=document_path) == [version]
    fact = call("POST", "/facts", 201, json={"fact_type": "SKILL", "value": {"name": "Python"}})
    fact_path = {"fact_id": fact["fact_id"]}
    provenance = call("POST", "/facts/{fact_id}/provenance", 201, path_params=fact_path, json={
        "document_version_id": version["document_version_id"],
        "byte_start": 0,
        "byte_end": 6,
        "excerpt": "Python",
    })
    assert call("GET", "/facts/{fact_id}/provenance", path_params=fact_path) == [provenance]
    call("POST", "/facts/{fact_id}/reject", path_params=fact_path)
    assert call("GET", "/facts/{fact_id}", path_params=fact_path)["verification_state"] == "REJECTED"
    verified = call("POST", "/facts/{fact_id}/verify", path_params=fact_path)
    assert verified["verification_state"] == "USER_VERIFIED"
    assert verified in call("GET", "/facts")
    knowledge = call("GET", "/profile/knowledge")
    assert knowledge["cloud_processing"] == "DENIED"
    assert [item["fact_id"] for item in knowledge["verified_facts"]] == [fact["fact_id"]]
    assert knowledge["verified_facts"][0]["sources"][0]["version_id"] == version["document_version_id"]
    assert call("GET", "/profile/knowledge")["version_sha256"] == knowledge["version_sha256"]
    assert call("POST", "/documents/{document_id}/retire", path_params=document_path)["state"] == "RETIRED"
    retired_knowledge = call("GET", "/profile/knowledge")
    assert retired_knowledge["verified_facts"] == []
    assert retired_knowledge["version_sha256"] != knowledge["version_sha256"]
    assert call("GET", "/documents/{document_id}", path_params=document_path)["state"] == "RETIRED"

    resume = b"Contract Candidate\nSummary:\nPracticed Python and distributed systems development.\n"
    call("POST", "/profile/parse-document", 400, detail="EMPTY_DOCUMENT_BODY", content=b"")
    parsed = call(
        "POST", "/profile/parse-document", content=resume,
        headers={"X-Filename": "contract.txt", "Content-Type": "text/plain"},
    )
    version_path = {"document_id": parsed["document_id"], "version_id": parsed["document_version_id"]}
    file_path = "/profile/documents/{document_id}/versions/{version_id}"
    wrong_document = {**version_path, "document_id": document["document_id"]}
    for artifact in ("original", "text-artifact"):
        call("GET", f"{file_path}/{artifact}", 404, path_params=wrong_document, detail="DOCUMENT_VERSION_NOT_FOUND")
    call("GET", f"{file_path}/preview", 404, path_params=wrong_document, detail="DOCUMENT_VERSION_NOT_FOUND")
    assert call("GET", f"{file_path}/preview", path_params=version_path) == parsed
    assert call("GET", f"{file_path}/original", path_params=version_path, media="text/plain") == resume
    extracted = call("GET", f"{file_path}/text-artifact", path_params=version_path, media="text/plain")
    assert b"Practiced Python" in extracted
    mapped = call("POST", "/profile/map-fact", 201, json={
        "fact_type": "SKILL",
        "value": {"name": "Python"},
        "document_version_id": parsed["document_version_id"],
        "byte_start": resume.index(b"Python"),
        "byte_end": resume.index(b"Python") + len(b"Python"),
        "excerpt": "Python",
    })
    assert mapped["provenance_id"]
    assert call("GET", "/facts/{fact_id}", path_params={"fact_id": mapped["fact_id"]})["value"] == {"name": "Python"}
    exercise_github_evidence_and_bulk_review(probe)


def exercise_github_evidence_and_bulk_review(probe):
    call = probe.call
    github = "/profile/evidence/github"
    repo = "FixtureOwner/ContractPortfolio"
    repo_payload = {"repository": repo}
    assert call("GET", f"{github}/repositories") == {"repositories": []}
    call("POST", f"{github}/preview", 403, json=repo_payload, detail="GITHUB_REPOSITORY_NOT_ALLOWED")
    sha = "f" * 40
    readme = b"# Project\nBuilt a synthetic test service.\n"
    responses = {
        f"/repos/{repo}": {"private": False, "visibility": "public", "full_name": repo},
        f"/repos/{repo}/commits": [{"sha": sha}],
        f"/repos/{repo}/readme": {"path": "README.md", "type": "file", "size": len(readme),
                                 "content": base64.b64encode(readme).decode(), "encoding": "base64"},
    }

    def public_fixture(request):
        assert request.url.host == "api.github.com"
        return httpx.Response(200, json=responses[request.url.path])

    with pytest.MonkeyPatch.context() as config:
        config.setenv("EVIDENCE_GITHUB_REPOSITORIES", repo)
        config.setitem(probe.client.app.dependency_overrides, get_github_evidence_client,
                       lambda: GitHubEvidenceClient(transport=httpx.MockTransport(public_fixture)))
        assert call("GET", f"{github}/repositories") == {"repositories": [repo]}
        preview = call("POST", f"{github}/preview", json=repo_payload)
        assert preview["document_version_id"] is None
        origin = preview["metadata"]["github_source"]
        assert origin["commit_sha"] == sha
        approval = {**repo_payload, "commit_sha": sha, "original_sha256": preview["original_sha256"], "approved": True}
        call("POST", f"{github}/import", 422, json={**approval, "approved": False}, detail="GITHUB_SOURCE_APPROVAL_REQUIRED")
        saved = call("POST", f"{github}/import", json=approval)
        assert saved["metadata"]["github_source"] == origin

    suggestion = next(section for section in saved["sections"] if section["suggested_fact_type"] == "PROJECT")
    selection = {key: saved[key] for key in ("document_id", "document_version_id", "original_sha256")}
    selection.update(byte_start=suggestion["byte_start"], byte_end=suggestion["byte_end"])
    review_path = "/profile/evidence/review"
    call("POST", review_path, 409, json={"selections": [{**selection, "original_sha256": "0" * 64}]},
         detail="EVIDENCE_PREVIEW_CHANGED")
    result = call("POST", review_path, json={"selections": [selection]})
    assert result["facts"][0]["verification_state"] == "UNREVIEWED"
    assert call("POST", review_path, json={"selections": [selection]}) == result


def exercise_jobs_and_applications(probe):
    call = probe.call
    assert call("POST", "/jobs/seed-fixtures")["postings_seeded"] == 4
    jobs = call("GET", "/jobs")["items"]
    posting_id, other_id = (job["id"] for job in jobs[:2])
    with probe.client.app.state.session_factory.begin() as session:
        seed_trusted_compensation(session, posting_id, amount=480_000)
        seed_trusted_compensation(session, other_id, amount=480_000)
    posting_path = {"posting_id": posting_id}
    manual = {"title": "Contract Backend Engineer", "description": "Maintain a synthetic Python API and database."}
    intake = call("POST", "/jobs/intake", 201, json=manual)
    alias = call("POST", "/jobs", 201, json={**manual, "title": "Contract Data Engineer"})
    assert alias["is_user_entered"] is True and alias["id"] != intake["id"]
    assert call("GET", "/jobs/{posting_id}", path_params={"posting_id": intake["id"]})["snapshot"]["title"] == manual["title"]
    assert call("GET", "/jobs/{posting_id}", path_params=posting_path)["assessment"]["fit_tier"]
    assert "Python" in call(
        "GET", "/jobs/{posting_id}/application-draft", path_params=posting_path
    )["resume_markdown"]

    tracked = call("POST", "/applications/track", 201, json={"job_posting_id": posting_id})
    second = call("POST", "/applications", 201, json={"job_posting_id": other_id})
    app = {"application_id": tracked["id"]}
    assert call("GET", "/jobs/{posting_id}/tracking", path_params=posting_path)["application"]["id"] == tracked["id"]
    assert {tracked["id"], second["id"]} <= {item["id"] for item in call("GET", "/applications")}
    assert call("GET", "/applications/{application_id}", path_params=app)["status"] == "SAVED"
    assert call("PATCH", "/applications/{application_id}/status", path_params=app, json={
        "target_status": "PREPARING", "reason": "Review synthetic materials",
    })["status"] == "PREPARING"
    assert call("PATCH", "/applications/{application_id}", path_params=app, json={
        "notes": "Synthetic lifecycle",
    })["notes"] == "Synthetic lifecycle"
    assert call("PATCH", "/applications/{application_id}", 409, path_params=app, json={
        "notes": "Conflicting stale update", "expected_version": 1,
    })["detail"]
    assert call("GET", "/applications/{application_id}", path_params=app)["notes"] == "Synthetic lifecycle"

    request = {"job_posting_id": posting_id}
    draft = call("POST", "/ai/generate-draft", json=request)
    materials = {
        "resume_markdown": draft["resume_markdown"],
        "cover_letter_markdown": draft["cover_letter_markdown"],
    }
    assert "Python" in materials["resume_markdown"]
    assert call("POST", "/applications/{application_id}/mark-reviewed", path_params=app, json={
        "reviewed_resume": materials["resume_markdown"],
        "reviewed_cover_letter": materials["cover_letter_markdown"],
    })["status"] == "READY_FOR_REVIEW"
    plan = call("POST", "/applications/{application_id}/submission-plan", path_params=app, json=materials)
    assert len(plan["packet_sha256"]) == 64
    plan_path = {**app, "plan_id": plan["plan_id"]}
    call("GET", "/preparation/plan/{plan_id}/export.tex", 409, path_params={"plan_id": plan["plan_id"]},
         detail="USER_REVIEW_REQUIRED")
    assert call("POST", "/preparation/plan/{plan_id}/review", path_params={"plan_id": plan["plan_id"]},
                json={"packet_sha256": plan["packet_sha256"]})["approval_state"] == "REVIEW_REQUIRED"
    reviewed_docx = call(
        "GET", "/preparation/plan/{plan_id}/export.docx", path_params={"plan_id": plan["plan_id"]},
        media="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert reviewed_docx.startswith(b"PK\x03\x04")
    reviewed_pdf = call(
        "GET", "/preparation/plan/{plan_id}/export.pdf", path_params={"plan_id": plan["plan_id"]},
        params={"kind": "cover_letter"}, media="application/pdf",
    )
    assert reviewed_pdf.startswith(b"%PDF-")
    reviewed_latex = call(
        "GET", "/preparation/plan/{plan_id}/export.tex", path_params={"plan_id": plan["plan_id"]},
        media="text/x-tex",
    )
    assert reviewed_latex.startswith(rb"\documentclass")
    assert b"Python" in reviewed_latex
    call("POST", "/applications/{application_id}/plans/{plan_id}/approve", path_params=plan_path)
    simulation_path = "/applications/{application_id}/simulate-submission"
    simulated = call("POST", simulation_path, path_params=app, json={"mode": "SUCCESS"})
    assert simulated["success"] is True
    assert simulated["application_status"] == "READY_FOR_REVIEW"
    assert call("POST", simulation_path, path_params=app, json={"mode": "SUCCESS"})["receipt_id"] == simulated["receipt_id"]
    attempts = call("GET", "/applications/{application_id}/attempts", path_params=app)
    assert len(attempts) == 1 and attempts[0]["submission_plan_id"] == plan["plan_id"]
    assert call("GET", "/applications/{application_id}/handoff", path_params=app)["resume_markdown"] == materials["resume_markdown"]

    tailored = call("POST", "/preparation/tailor", json=request)
    assert tailored["tailored_resume"] == materials["resume_markdown"]
    assert call("POST", "/preparation/recruiter-message", json=request)["subject"]
    assert call("GET", "/preparation/readiness/{posting_id}", path_params=posting_path)
    second_plan = call("POST", "/preparation/plan", json={
        "job_posting_id": other_id,
        "resume_text": materials["resume_markdown"],
        "cover_letter_text": materials["cover_letter_markdown"],
    })
    assert len(second_plan["plan_hash"]) == 64
    current_plan_path = "/preparation/plan/current/{posting_id}"
    current = call("GET", current_plan_path, path_params={"posting_id": other_id})
    assert current["plan_id"] == second_plan["plan_id"] and current["reviewed"] is False
    assert current["cover_letter_markdown"] == materials["cover_letter_markdown"]
    call("GET", current_plan_path, 404, path_params={"posting_id": ABSENT_ID}, detail="SUBMISSION_PLAN_NOT_FOUND")
    second_tracking = call("GET", "/jobs/{posting_id}/tracking", path_params={"posting_id": other_id})
    second_app = {"application_id": second_tracking["application"]["id"]}
    displayed = call("GET", "/applications/{application_id}/handoff", path_params=second_app)
    second_plan = call("POST", "/preparation/plan", json={
        "job_posting_id": other_id,
        "resume_text": "# Updated plan resume",
        "cover_letter_text": materials["cover_letter_markdown"],
    })
    old_materials = {
        "resume_markdown": displayed["resume_markdown"],
        "cover_letter_markdown": displayed["cover_letter_markdown"],
        "expected_version": displayed["application_version"],
    }
    assert call("POST", "/applications/{application_id}/confirm-submission", 409,
                path_params=second_app, json=old_materials)["detail"] == "CONCURRENCY_CONFLICT"
    call("POST", "/preparation/plan/{plan_id}/review", path_params={"plan_id": second_plan["plan_id"]},
         json={"packet_sha256": second_plan["plan_hash"]})
    call("POST", "/preparation/plan/{plan_id}/approve", path_params={"plan_id": second_plan["plan_id"]})
    second_simulation = call("POST", "/preparation/simulate", json={
        "job_posting_id": other_id, "plan_id": second_plan["plan_id"],
    })
    assert second_simulation["dry_run"] is True
    assert call("POST", "/applications/{application_id}/delivery/reconcile", 409, path_params=second_app, json={
        "attempt_id": str(uuid4()),
        "expected_version": call("GET", "/applications/{application_id}", path_params=second_app)["version"],
        "applied_at": "2020-01-01T00:00:00Z",
    })["detail"] == "SUBMISSION_RECONCILIATION_UNAVAILABLE"

    # The confirmation endpoint records a user assertion for this synthetic posting in the
    # in-memory database. It does not transmit an application.
    confirmation = "/applications/{application_id}/confirm-submission"
    assert call("POST", confirmation, path_params=app, json=materials)["status"] == "APPLIED"
    assert call("POST", confirmation, 409, path_params=app, json=materials)["detail"]
    assert call("GET", "/applications/{application_id}", path_params=app)["status"] == "APPLIED"
    factory = probe.client.app.state.session_factory
    reference = f"contract:{uuid4()}"
    with factory() as session:
        attempt = reserve_delivery(session, second_plan["plan_id"], channel="GMAIL", source_ref=reference,
                                   reviewed_sha256="a" * 64, destination="candidate-sandbox@example.test",
                                   attachment_sha256="b" * 64, connection_scope="c" * 64)
        session.commit()
        issue_permit(session, reference, reviewed_sha256="a" * 64, seconds=10, connection_scope="c" * 64)
        settle_delivery(session, reference, "CONFIRMATION_UNKNOWN")
        session.commit()
    version = call("GET", "/applications/{application_id}", path_params=second_app)["version"]
    reconciled = call("POST", "/applications/{application_id}/delivery/reconcile", path_params=second_app, json={
        "attempt_id": attempt, "expected_version": version, "applied_at": "2020-01-01T00:00:00Z",
    })
    assert reconciled["status"] == "APPLIED"
    assert {record["state"] for record in reconciled["delivery"]["attempts"]} >= {"ATTESTED", "CONFIRMATION_UNKNOWN"}
    other_app = {"application_id": second["id"]}
    assert call("POST", "/applications/{application_id}/archive", path_params=other_app)["status"] == "ARCHIVED"
    assert call("GET", "/applications/{application_id}", path_params=other_app)["status"] == "ARCHIVED"


def exercise_ai_answers_and_interview(probe):
    call = probe.call
    question_text = "How did you build an asynchronous pipeline?"
    answer_text = "I used Python to build an asynchronous pipeline."
    answer = call("POST", "/answers", 201, json={
        "question": question_text, "answer": answer_text, "reuse_consent": True,
    })
    answer_path = {"answer_id": answer["id"]}
    assert call("GET", "/answers/{answer_id}", path_params=answer_path) == answer
    assert answer in call("GET", "/answers", params={"consent_only": "true"})
    assert call("POST", "/ai/answer-question", json={"question": question_text})["answer"] == answer_text
    updated = call("PATCH", "/answers/{answer_id}", path_params=answer_path, json={"reuse_consent": False})
    assert updated["reuse_consent"] is False and updated["version"] > answer["version"]
    assert updated not in call("GET", "/answers", params={"consent_only": "true"})
    call("DELETE", "/answers/{answer_id}", path_params=answer_path)
    assert call("GET", "/answers/{answer_id}", path_params=answer_path)["is_revoked"] is True

    assert "offline_mock" in call("GET", "/ai/status")["supported_providers"]
    assert any(provider["provider_id"] == "offline_mock" for provider in call("GET", "/ai/providers"))
    assert call("GET", "/ai/providers/vault") == {"available": False}
    call("PUT", "/ai/providers/vault", 503, detail="AI_VAULT_UNAVAILABLE",
         json={"provider": "gemini", "api_key": "fixture-key"})
    call("POST", "/ai/providers/ollama/inference-check", 503, detail="AI_LOCAL_INFERENCE_CHECK_FAILED",
         json={"confirm": True})
    assert call("POST", "/ai/providers/check", json={"provider": "groq", "confirm_connection_check": True}) == {
        "provider": "groq", "connection_status": "NOT_CONFIGURED",
    }
    approved = call("POST", "/ai/approve-spend", json={
        "task": "synthetic_contract", "provider": "offline_mock", "estimated_cost_usd": 0,
    })
    assert approved["approved"] is True and approved["reservation_token"].startswith("spend_tok_")
    hosted = call("POST", "/ai/approve-hosted-draft", 403, json={
        "job_posting_id": "synthetic-missing-posting", "consent_version": "groq-public-requirements-v1",
    })
    assert hosted["detail"] == "AI_HOSTED_DRAFTS_DISABLED"
    rebuilt = call("POST", "/ai/vector/rebuild")
    assert rebuilt["indexed_facts"] >= 1
    assert call("GET", "/ai/vector/status")["vector_count"] == rebuilt["indexed_facts"]

    question = call("POST", "/interview/questions", json={"role": "Backend Engineer", "count": 1})["questions"][0]
    evaluation = call("POST", "/interview/evaluate", json={
        "question_id": question["id"],
        "question_text": question["text"],
        "category": question["category"],
        "candidate_answer": answer_text,
        "role": "Backend Engineer",
        "duration_seconds": 30,
    })
    attempt = call("GET", "/interview/attempts")[0]
    assert attempt["id"] == evaluation["attempt_id"]
    assert attempt["duration_seconds"] == 30
    assert attempt["evaluation"]["score"] == evaluation["score"]


def exercise_portability(probe):
    call = probe.call
    posting = call("POST", "/jobs/intake", 201, json={
        "title": "Untouched import draft", "description": "Synthetic portable draft from the contract suite.",
    })
    draft = call("POST", "/applications/track", 201, json={"job_posting_id": posting["id"]})
    bundle = call("POST", "/data/export")
    assert call("GET", "/data/export")["candidate_profile"] == bundle["candidate_profile"]
    assert bundle["manifest"]["format_version"] == "hire-steward-export-v1"
    preview = call("POST", "/data/import/preview", json=bundle)
    assert preview["checksum_verified"] is True
    commit = call("POST", "/data/import/commit", json={
        "bundle": bundle, "preview_token": preview["preview_token"], "overwrite_existing": True,
    })
    assert commit["status"] == "COMPLETED"
    for application in bundle["tracked_applications"]:
        restored = call("GET", "/applications/{application_id}", path_params={"application_id": application["id"]})
        if application["id"] == draft["id"]:
            assert restored["version"] == application["version"] + 1
        elif application["applied_at"] is not None:
            assert restored["version"] == application["version"]
            before = datetime.fromisoformat(application["applied_at"])
            after = datetime.fromisoformat(restored["applied_at"])
            assert (after if after.tzinfo else after.replace(tzinfo=timezone.utc)) == (
                before if before.tzinfo else before.replace(tzinfo=timezone.utc)
            )
            assert restored["status"] == application["status"]
            assert restored["submitted_resume_snapshot"] == application["submitted_resume_snapshot"]
            assert restored["submitted_resume_sha256"] == application["submitted_resume_sha256"]
            assert restored["submitted_cover_letter_snapshot"] == application["submitted_cover_letter_snapshot"]
            assert restored["submitted_cover_letter_sha256"] == application["submitted_cover_letter_sha256"]
    assert call("GET", "/profile")["profile"]["name"] == bundle["candidate_profile"]["name"]
    assert any(item["type"] == "APPLICATION_STATUS_CHANGE" for item in call("GET", "/system/activity"))


def test_every_operation_has_local_wire_evidence(contract_app):
    assert_all_operation_outcomes(contract_app)


def exercise_campaign(probe):
    call = probe.call
    campaign = call("GET", "/campaign")
    assert campaign["enabled"] is False
    call("POST", "/campaign/runs", 409, detail="CAMPAIGN_DISABLED")
    settings = call("PATCH", "/campaign", json={"expected_revision": campaign["revision"], "enabled": True})
    assert settings["enabled"] is True
    assert call("GET", "/campaign")["revision"] == settings["revision"]
    first = call("POST", "/campaign/runs", 202)
    second = call("POST", "/campaign/runs", 202)
    assert first["created"] is True and second == {"task_id": first["task_id"], "created": False}
    call("GET", "/campaign/candidates/{candidate_id}/draft", 404, path_params={"candidate_id": ABSENT_ID}, detail="CAMPAIGN_DRAFT_NOT_FOUND")
    call("PATCH", "/campaign", json={"expected_revision": settings["revision"], "enabled": False})
    assert call("GET", "/integrations/gmail/status") == {
        "state": "not_configured", "error": None, "send_available": False,
    }
    for action in ("connect", "revoke"):
        call("POST", f"/integrations/gmail/{action}", 503, detail="GMAIL_NOT_CONFIGURED")
    connections = "/integrations/connections"
    gmail, lever_status = call("GET", connections)["items"]
    assert (gmail["provider"], gmail["ownership"], gmail["operation"], gmail["state"]) == (
        "GMAIL", "CANDIDATE", "SEND_APPLICATION_EMAIL", "REVOKED",
    )
    assert (lever_status["provider"], lever_status["ownership"], lever_status["operation"], lever_status["state"]) == (
        "LEVER", "EMPLOYER", "SUBMIT_APPLICATION", "NOT_CONFIGURED",
    )
    target = {"provider": "LEVER"}
    change = {"expected_revision": lever_status["revision"], "confirm": True}
    call("PUT", connections + "/{provider}", 409, path_params=target,
         json={**change, "enabled": True}, detail="INTEGRATION_CONNECTION_NOT_CONFIGURED")
    assert call("PUT", connections + "/{provider}", path_params=target,
                json={**change, "enabled": False})["state"] == "REVOKED"
    plan = {"plan_id": ABSENT_ID}
    base = "/integrations/gmail/plans/{plan_id}"
    assert call("GET", base + "/delivery", path_params=plan) == {"delivery": None}
    call("POST", base + "/review", 403, path_params=plan, detail="GMAIL_SEND_DISABLED",
         json={"recipient": "hiring@example.test"})
    call("POST", base + "/send", 403, path_params=plan, detail="GMAIL_SEND_DISABLED",
         json={"recipient": "hiring@example.test", "confirm_send": True, "message_sha256": "0" * 64})
    drafts = "/integrations/gmail/drafts"
    assert call("GET", drafts + "/status") == {"enabled": False, "state": "disabled", "error": None, "mailbox": None}
    assert call("GET", drafts + "/plans/{plan_id}", path_params=plan) == {"draft": None}
    call("POST", drafts + "/plans/{plan_id}/check", 403, path_params=plan, detail="GMAIL_DRAFTS_DISABLED")
    for action in ("connect", "revoke"):
        call("POST", drafts + "/" + action, 403, detail="GMAIL_DRAFTS_DISABLED")
    call("POST", drafts + "/plans/{plan_id}/review", 403, path_params=plan, detail="GMAIL_DRAFTS_DISABLED",
         json={"recipient": "hiring@example.test"})
    call("POST", drafts + "/plans/{plan_id}/create", 403, path_params=plan, detail="GMAIL_DRAFTS_DISABLED",
         json={"recipient": "hiring@example.test", "confirm_create": True, "message_sha256": "0" * 64})
    lever = "/integrations/lever/plans/{plan_id}"
    assert call("GET", lever + "/delivery", path_params=plan) == {"configured": False, "delivery": None}
    call("POST", lever + "/review", 403, path_params=plan, detail="LEVER_SUBMISSION_DISABLED")
    call("POST", lever + "/send", 403, path_params=plan, detail="LEVER_SUBMISSION_DISABLED",
         json={"confirm_send": True, "submission_sha256": "0" * 64})
    standing = "/integrations/lever/standing"
    assert call("GET", standing) == {"enabled": False, "configured": False, "authorities": []}
    call("PUT", standing, 403, detail="STANDING_LEVER_DISABLED",
         json={"site": "acme", "expected_revision": 0, "confirm_disclosures": True})
    call("POST", standing + "/{authority_id}/state", 404, path_params={"authority_id": ABSENT_ID},
         json={"expected_revision": 1, "state": "REVOKED"}, detail="STANDING_LEVER_NOT_FOUND")
    browser = "/integrations/browser/plans/{plan_id}"
    assert call("GET", browser + "/delivery", path_params=plan) == {"configured": False, "delivery": None, "question_reviews": []}
    assert call("GET", browser + "/site-permission", path_params=plan)["available"] is False
    call("PUT", browser + "/site-permission", 403, path_params=plan, detail="BROWSER_SUBMISSION_DISABLED",
         json={"confirm": True, "action": "INSPECT"})
    call("POST", browser + "/review", 403, path_params=plan, detail="BROWSER_SUBMISSION_DISABLED")
    call("POST", browser + "/chrome-progress", 403, path_params=plan, detail="BROWSER_SUBMISSION_DISABLED",
         json={"packet_fingerprint": "0" * 64, "action": "CHROME_REQUIRED_FIELDS"})
    call("PUT", browser + "/question-review", 403, path_params=plan, detail="BROWSER_SUBMISSION_DISABLED",
         json={"channel": "MANAGED_BROWSER", "form_sha256": "0" * 64, "revision": 1, "answer": "Reviewed answer"})
    call("POST", browser + "/send", 403, path_params=plan, detail="BROWSER_SUBMISSION_DISABLED",
         json={"confirm_send": True, "review_token": "1." + "0" * 64 + "." + "0" * 64})


def assert_all_operation_outcomes(contract_app):
    with TestClient(contract_app, base_url="http://localhost") as client:
        probe = WireProbe(client)
        exercise_system(probe)
        exercise_candidate_evidence(probe)
        exercise_jobs_and_applications(probe)
        exercise_settings_and_sources(probe)
        exercise_ai_answers_and_interview(probe)
        exercise_campaign(probe)
        exercise_portability(probe)
    assert probe.statuses.keys() == operations(contract_app).keys()
    assert {key for key, outcomes in probe.statuses.items() if not any(code < 400 for code in outcomes)} == {
        ("GET", "/api/v1/campaign/candidates/{candidate_id}/draft"),
        ("POST", "/api/v1/integrations/gmail/connect"),
        ("POST", "/api/v1/integrations/gmail/drafts/connect"),
        ("POST", "/api/v1/integrations/gmail/drafts/revoke"),
        ("POST", "/api/v1/integrations/gmail/drafts/plans/{plan_id}/review"),
        ("POST", "/api/v1/integrations/gmail/drafts/plans/{plan_id}/create"),
        ("POST", "/api/v1/integrations/gmail/drafts/plans/{plan_id}/check"),
        ("PUT", "/api/v1/ai/providers/vault"),
        ("POST", "/api/v1/ai/providers/ollama/inference-check"),
        ("POST", "/api/v1/integrations/gmail/revoke"),
        ("POST", "/api/v1/integrations/gmail/plans/{plan_id}/review"),
        ("POST", "/api/v1/integrations/gmail/plans/{plan_id}/send"),
        ("POST", "/api/v1/integrations/lever/plans/{plan_id}/review"),
        ("POST", "/api/v1/integrations/lever/plans/{plan_id}/send"),
        ("PUT", "/api/v1/integrations/lever/standing"),
        ("POST", "/api/v1/integrations/lever/standing/{authority_id}/state"),
        ("POST", "/api/v1/integrations/browser/plans/{plan_id}/review"),
        ("POST", "/api/v1/integrations/browser/plans/{plan_id}/chrome-progress"),
        ("PUT", "/api/v1/integrations/browser/plans/{plan_id}/question-review"),
        ("PUT", "/api/v1/integrations/browser/plans/{plan_id}/site-permission"),
        ("POST", "/api/v1/integrations/browser/plans/{plan_id}/send"),
        ("POST", "/api/v1/ai/approve-hosted-draft"),
        ("POST", "/api/v1/system/worker/pause"),
        ("POST", "/api/v1/system/worker/resume"),
        ("POST", "/api/v1/sources/{source_name}/sync"),
        ("POST", "/api/v1/sources/posting-link"),
        ("POST", "/api/v1/evidence/sources"),
        ("POST", "/api/v1/evidence/sources/{source_id}/sync"),
        ("DELETE", "/api/v1/evidence/sources/{source_id}"),
        ("POST", "/api/v1/sources/greenhouse/postings/{posting_id}/application-questions"),
        ("GET", "/api/v1/sources/greenhouse/postings/{posting_id}/question-review"),
        ("PUT", "/api/v1/sources/greenhouse/postings/{posting_id}/question-review"),
    }


def test_all_json_successes_publish_a_structured_contract(contract_app):
    assert_structured_success_contracts(contract_app)


def assert_structured_success_contracts(contract_app):
    spec = contract_app.openapi()
    missing = []
    for path, route in spec["paths"].items():
        for method, operation in route.items():
            if method not in {"get", "post", "put", "patch", "delete"}:
                continue
            for code, response in operation["responses"].items():
                if not code.startswith("2") or "application/json" not in response.get("content", {}):
                    continue
                shape = response["content"]["application/json"]["schema"]
                if shape.get("type") == "array":
                    shape = shape["items"]
                if "$ref" in shape:
                    shape = spec["components"]["schemas"][shape["$ref"].rsplit("/", 1)[1]]
                if not (shape.get("properties") or shape.get("anyOf") or shape.get("oneOf")):
                    missing.append(f"{method.upper()} {path} ({code})")
    assert not missing


def test_streamed_upload_wire_formats_are_documented(contract_app):
    contract = operations(contract_app)
    version_upload = contract["POST", "/api/v1/documents/{document_id}/versions"]
    assert version_upload["requestBody"]["content"]["text/plain"]["schema"]["type"] == "string"
    parse_upload = contract["POST", "/api/v1/profile/parse-document"]
    for media in ("application/octet-stream", "text/plain", "application/pdf"):
        assert parse_upload["requestBody"]["content"][media]["schema"]["format"] == "binary"


@pytest.mark.postgres
def test_postgres_mounted_operation_contracts(postgres_database, tmp_path):
    upgrade(postgres_database)
    with mounted_contract_app(tmp_path, postgres_database.session_factory) as app:
        assert_operation_access_guards(app)
        assert_operation_input_validation(app)
        assert_structured_success_contracts(app)
        assert_all_operation_outcomes(app)
