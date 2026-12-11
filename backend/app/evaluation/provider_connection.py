"""Explicit read-only model metadata checks. No candidate data or inference."""

import json
from time import monotonic
from typing import Literal

import httpx

from backend.app.evaluation.credentials import ProviderCredentials

ProviderName = Literal["groq", "gemini", "openai", "anthropic", "ollama"]
ConnectionStatus = Literal["NOT_CONFIGURED", "CONFIGURED_UNVERIFIED", "VERIFIED", "UNAVAILABLE", "AUTH_FAILED", "RATE_LIMITED"]

_HOSTED_ENDPOINTS = {
    "groq": ("https://api.groq.com/openai/v1/models", "data"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models", "models"),
    "openai": ("https://api.openai.com/v1/models", "data"),
    "anthropic": ("https://api.anthropic.com/v1/models", "data"),
}
_MAX_METADATA_BYTES = 256 * 1024


def _read_metadata(client: httpx.Client, url: str, headers: dict[str, str]) -> tuple[int, dict[str, object]]:
    deadline = monotonic() + 5
    with client.stream("GET", url, headers={**headers, "Accept-Encoding": "identity"}) as response:
        code = response.status_code
        if code not in {200, 400} or response.headers.get("content-encoding", "identity").lower() != "identity":
            return code, {}
        body = bytearray()
        for block in response.iter_bytes():
            body.extend(block)
            if len(body) > _MAX_METADATA_BYTES or monotonic() > deadline:
                return code, {}
    payload = json.loads(body)
    return code, payload if isinstance(payload, dict) else {}


def _ollama_status(client: httpx.Client, credentials: ProviderCredentials) -> ConnectionStatus:
    base_url, model = credentials.ollama_base_url, credentials.ollama_model
    if not base_url or not model:
        return "NOT_CONFIGURED"
    code, payload = _read_metadata(client, f"{base_url}/api/status", {})
    cloud = payload.get("cloud")
    if code != 200 or not isinstance(cloud, dict) or cloud.get("disabled") is not True:
        return "UNAVAILABLE"
    code, payload = _read_metadata(client, f"{base_url}/api/tags", {})
    models = payload.get("models")
    tag = model if ":" in model else f"{model}:latest"
    if code == 200 and isinstance(models, list) and any(
        isinstance(item, dict) and item.get("name") in (model, tag) for item in models
    ):
        return "VERIFIED"
    return "UNAVAILABLE"


def check_provider_connection(
    provider: ProviderName, credentials: ProviderCredentials, *, transport: httpx.BaseTransport | None = None,
) -> ConnectionStatus:
    key = {
        "groq": credentials.groq_api_key, "gemini": credentials.gemini_api_key,
        "openai": credentials.openai_api_key, "anthropic": credentials.anthropic_api_key,
    }.get(provider)
    if provider != "ollama" and (key is None or not key.get_secret_value()):
        return "NOT_CONFIGURED"
    try:
        with httpx.Client(transport=transport, timeout=5, trust_env=False, follow_redirects=False) as client:
            if provider == "ollama":
                return _ollama_status(client, credentials)
            assert key is not None
            secret = key.get_secret_value()
            headers = {"Authorization": f"Bearer {secret}"}
            if provider == "gemini":
                headers = {"x-goog-api-key": secret}
            if provider == "anthropic":
                headers = {"x-api-key": secret, "anthropic-version": "2023-06-01"}
            url, collection = _HOSTED_ENDPOINTS[provider]
            code, payload = _read_metadata(client, url, headers)
    except (httpx.HTTPError, ValueError, RecursionError):
        return "UNAVAILABLE"
    if code in {401, 403}:
        return "AUTH_FAILED"
    if code == 429:
        return "RATE_LIMITED"
    error = payload.get("error")
    if code == 400 and provider == "gemini" and isinstance(error, dict):
        details = error.get("details")
        if isinstance(details, list) and any(
            isinstance(item, dict) and item.get("reason") in ("API_KEY_INVALID", "API_KEY_EXPIRED") for item in details
        ):
            return "AUTH_FAILED"
    models = payload.get(collection)
    id_field = "name" if provider == "gemini" else "id"
    if code == 200 and isinstance(models, list) and all(
        isinstance(item, dict) and isinstance(item.get(id_field), str) and item[id_field] for item in models
    ):
        return "VERIFIED"
    return "UNAVAILABLE"
