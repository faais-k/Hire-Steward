import pytest
from fastapi.testclient import TestClient

from backend.app.api.routes import lever_dispatch as routes
from backend.app.services import lever_dispatch as service


def test_disabled_dispatch_stops_before_loading_packet(monkeypatch):
    monkeypatch.delenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION", raising=False)
    with pytest.raises(service.LeverDispatchError, match="LEVER_SUBMISSION_DISABLED"):
        service.review_lever_application(None, "unavailable")


@pytest.mark.parametrize("postings", ["", "job", "job:short", "job:" + "a" * 64 + ",job:" + "b" * 64])
def test_invalid_posting_configuration_fails_closed(monkeypatch, postings):
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_LEVER_SUBMISSION", "true")
    monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_SITE", "fixture-site")
    monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_KEY", "fixture-key")
    monkeypatch.setenv("HIRE_STEWARD_LEVER_SUBMISSION_POSTINGS", postings)
    with pytest.raises(service.LeverDispatchError, match="LEVER_SUBMISSION_CONFIGURATION_INVALID"):
        service.review_lever_application(None, "unavailable")


def test_unconfirmed_wire_request_cannot_enter_dispatch(monkeypatch):
    from fastapi import FastAPI
    from backend.app.api.dependencies import get_session

    def forbidden(*args, **kwargs):
        pytest.fail("Entered dispatch without confirmation")

    monkeypatch.setattr(service, "send_lever_application", forbidden)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_session] = lambda: None
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 4000)) as client:
        endpoint = "/api/v1/integrations/lever/plans/plan-id/send"
        payload = {"confirm_send": False, "submission_sha256": "a" * 64}
        assert client.post(endpoint, headers={"Origin": "http://localhost"}, json=payload).status_code == 422
        assert client.post(endpoint, json={**payload, "confirm_send": True}).status_code == 403


@pytest.mark.parametrize("value", [1, 1.0, "true", "yes", False, None])
def test_explicit_provider_actions_require_a_json_boolean_true(value):
    from pydantic import ValidationError

    from backend.app.api.routes.ai_router import ProviderConnectionRequest
    from backend.app.api.routes.gmail_connection import EmailSendRequest

    with pytest.raises(ValidationError):
        routes.LeverConfirm(confirm_send=value, submission_sha256="a" * 64)
    with pytest.raises(ValidationError):
        EmailSendRequest(confirm_send=value, recipient="fixture@example.test", message_sha256="a" * 64)
    with pytest.raises(ValidationError):
        ProviderConnectionRequest(provider="groq", confirm_connection_check=value)
