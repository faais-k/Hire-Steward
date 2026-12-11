import httpx
import pytest

from backend.app.evaluation.credentials import load_provider_credentials
from backend.app.evaluation.provider_connection import check_provider_connection


@pytest.mark.parametrize(
    ("provider", "name", "host", "header", "value", "collection"),
    [
        ("groq", "GROQ", "api.groq.com", "authorization", "Bearer fixture-key", "data"),
        ("gemini", "GEMINI", "generativelanguage.googleapis.com", "x-goog-api-key", "fixture-key", "models"),
        ("openai", "OPENAI", "api.openai.com", "authorization", "Bearer fixture-key", "data"),
        ("anthropic", "ANTHROPIC", "api.anthropic.com", "x-api-key", "fixture-key", "data"),
    ],
)
def test_connection_check_uses_fixed_read_only_metadata_api(provider, name, host, header, value, collection):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.host == host
        assert request.url.scheme == "https"
        assert request.headers[header] == value
        assert not request.url.query and not request.content
        return httpx.Response(200, json={collection: [{"id": "fixture-model", "name": "models/fixture-model"}]})

    settings = load_provider_credentials({f"HIRE_STEWARD_{name}_API_KEY": "fixture-key"})
    assert check_provider_connection(provider, settings, transport=httpx.MockTransport(handler)) == "VERIFIED"


@pytest.mark.parametrize(("code", "expected"), [(401, "AUTH_FAILED"), (403, "AUTH_FAILED"),
                                               (429, "RATE_LIMITED"), (302, "UNAVAILABLE"), (502, "UNAVAILABLE")])
def test_connection_returns_safe_status_and_does_not_follow_redirect(code, expected):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        return httpx.Response(code, headers={"Location": "https://example.invalid"}, text="provider private error")

    settings = load_provider_credentials({"HIRE_STEWARD_OPENAI_API_KEY": "fixture-key"})
    assert check_provider_connection("openai", settings, transport=httpx.MockTransport(handler)) == expected
    assert requests == ["api.openai.com"]


def test_missing_configuration_cannot_open_connection():
    def handler(_: httpx.Request) -> httpx.Response:
        pytest.fail("Missing credential opened a connection")

    assert check_provider_connection("groq", load_provider_credentials({}), transport=httpx.MockTransport(handler)) == "NOT_CONFIGURED"


@pytest.mark.parametrize(("cloud", "expected"), [(True, "UNAVAILABLE"), (False, "VERIFIED")])
def test_ollama_connection_requires_cloud_disabled_and_configured_model(cloud, expected):
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        assert request.method == "GET" and request.url.host == "127.0.0.1"
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": not cloud}})
        return httpx.Response(200, json={"models": [{"name": "local-fixture:1b"}]})

    settings = load_provider_credentials({"HIRE_STEWARD_OLLAMA_MODEL": "local-fixture:1b"})
    assert check_provider_connection("ollama", settings, transport=httpx.MockTransport(handler)) == expected
    assert paths == (["/api/status"] if cloud else ["/api/status", "/api/tags"])


def test_unexpected_success_body_is_unavailable():
    settings = load_provider_credentials({"HIRE_STEWARD_OPENAI_API_KEY": "fixture-key"})
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"data": ["fixture"]}))
    assert check_provider_connection("openai", settings, transport=transport) == "UNAVAILABLE"
