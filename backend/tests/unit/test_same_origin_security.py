"""Regression tests for same-origin security and loopback protection.

Verifies:
1. require_local_same_origin dependency:
   - Legitimate same-origin mutations succeed.
   - Cross-origin requests (evil.com) fail with 403.
   - Port mismatches fail with 403.
   - Missing origin on protected endpoints fails with 403.
   - Null origin (sandboxed iframe / opaque origin) fails with 403.
   - Malformed origins with userinfo, path, query, or fragment fail with 403.
2. LocalClientOnlyMiddleware:
   - Non-loopback client IPs are blocked with 403.
   - Untrusted external origins are blocked with 403.
   - Allowed loopback client hosts succeed.
"""

from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from backend.app.api.dependencies import require_local_same_origin
from backend.app.main import LocalClientOnlyMiddleware


def _create_guarded_test_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(LocalClientOnlyMiddleware)

    @app.post("/test-mutation", dependencies=[Depends(require_local_same_origin)])
    def test_mutation() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/test-protected-get", dependencies=[Depends(require_local_same_origin)])
    def test_protected_get() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/test-query")
    def test_query() -> dict[str, str]:
        return {"status": "ok"}

    return app


def test_legitimate_same_origin_mutation_succeeds() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    resp = client.post(
        "/test-mutation",
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "http://127.0.0.1:8000",
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_cross_origin_write_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    resp = client.post(
        "/test-mutation",
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "http://evil.com",
        },
    )
    assert resp.status_code == 403


def test_port_mismatch_cross_origin_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    resp = client.post(
        "/test-mutation",
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "http://127.0.0.1:3000",
        },
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "LOCAL_SAME_ORIGIN_REQUIRED"}


def test_scheme_mismatch_cross_origin_fails() -> None:
    client = TestClient(_create_guarded_test_app(), base_url="http://localhost")
    resp = client.post("/test-mutation", headers={"Origin": "https://localhost"})
    assert resp.status_code == 403


def test_missing_origin_on_protected_endpoint_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # In Starlette TestClient, omitting Origin header
    resp = client.post(
        "/test-mutation",
        headers={
            "Host": "127.0.0.1:8000",
        },
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "LOCAL_SAME_ORIGIN_REQUIRED"}


def test_null_origin_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    resp = client.post(
        "/test-mutation",
        headers={
            "Host": "127.0.0.1:8000",
            "Origin": "null",
        },
    )
    assert resp.status_code == 403


def test_malformed_origin_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Origin with credentials or paths or queries
    for bad_origin in [
        "http://user:pass@127.0.0.1:8000",
        "http://127.0.0.1:8000/some/path",
        "http://127.0.0.1:8000?query=1",
        "javascript:alert(1)",
        "file:///etc/passwd",
    ]:
        resp = client.post(
            "/test-mutation",
            headers={
                "Host": "127.0.0.1:8000",
                "Origin": bad_origin,
            },
        )
        assert resp.status_code == 403


def test_non_loopback_client_ip_blocked() -> None:
    app = _create_guarded_test_app()
    # Starlette TestClient uses 'testclient' which is in ALLOWED_CLIENT_HOSTS.
    # We can test LocalClientOnlyMiddleware directly via an ASGI scope.
    import asyncio

    received_status = None

    async def fake_send(msg: dict) -> None:
        nonlocal received_status
        if msg["type"] == "http.response.start":
            received_status = msg["status"]

    scope = {
        "type": "http",
        "client": ("192.168.1.100", 54321),
        "headers": [(b"host", b"127.0.0.1:8000")],
    }

    middleware = LocalClientOnlyMiddleware(app)
    asyncio.run(middleware(scope, None, fake_send))
    assert received_status == 403


def test_protected_get_with_same_origin_referer_succeeds() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Browser GET without Origin, but with valid same-origin Referer
    resp = client.get(
        "/test-protected-get",
        headers={
            "Host": "127.0.0.1:8000",
            "Referer": "http://127.0.0.1:8000/workbench",
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_protected_get_with_cross_origin_referer_fails() -> None:
    app = _create_guarded_test_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Browser GET with malicious Referer
    resp = client.get(
        "/test-protected-get",
        headers={
            "Host": "127.0.0.1:8000",
            "Referer": "http://evil.com/phishing",
        },
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "LOCAL_SAME_ORIGIN_REQUIRED"}



def test_response_isolation_headers_present_on_workbench_and_api(tmp_path, monkeypatch) -> None:
    """Verify response isolation headers on standard direct navigation and API queries."""
    from backend.app import main
    from backend.app.main import create_app

    (tmp_path / "index.html").write_text("<title>Hire-Steward</title>", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path)
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # 1. Direct browser navigation to /workbench (no Origin, no Referer)
    resp_wb = client.get("/workbench")
    assert resp_wb.status_code == 200
    assert resp_wb.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_wb.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_wb.headers["x-content-type-options"] == "nosniff"
    assert resp_wb.headers["x-frame-options"] == "DENY"

    # 2. Operational probe /health (no Origin, no Referer)
    resp_health = client.get("/health")
    assert resp_health.status_code == 200
    assert resp_health.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_health.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_health.headers["x-content-type-options"] == "nosniff"
    assert resp_health.headers["x-frame-options"] == "DENY"

    # 3. Operational probe /ready (no Origin, no Referer)
    resp_ready = client.get("/ready")
    assert resp_ready.status_code in (200, 503)
    assert resp_ready.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_ready.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_ready.headers["x-content-type-options"] == "nosniff"
    assert resp_ready.headers["x-frame-options"] == "DENY"

    # 4. Static favicon response (204 No Content)
    resp_fav = client.get("/favicon.ico")
    assert resp_fav.status_code == 204
    assert resp_fav.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_fav.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_fav.headers["x-content-type-options"] == "nosniff"
    assert resp_fav.headers["x-frame-options"] == "DENY"


def test_response_isolation_headers_present_on_error_responses() -> None:
    """Verify response isolation headers are preserved on 403 and 404 responses."""
    from backend.app.main import create_app

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # Blocked untrusted external origin (403 from LocalClientOnlyMiddleware)
    resp_403 = client.get("/health", headers={"Origin": "http://evil.com"})
    assert resp_403.status_code == 403
    assert resp_403.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_403.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_403.headers["x-content-type-options"] == "nosniff"
    assert resp_403.headers["x-frame-options"] == "DENY"

    # 404 Not Found route
    resp_404 = client.get("/api/v1/nonexistent-endpoint")
    assert resp_404.status_code == 404
    assert resp_404.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp_404.headers["cross-origin-opener-policy"] == "same-origin"
    assert resp_404.headers["x-content-type-options"] == "nosniff"
    assert resp_404.headers["x-frame-options"] == "DENY"


def test_remediated_mutating_endpoints_require_same_origin() -> None:
    """Verify that newly guarded mutating routes reject cross-origin requests with 403."""
    from backend.app.main import create_app

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8000")

    # 1. POST /api/v1/profile/completeness with cross-origin Origin
    r1 = client.post(
        "/api/v1/profile/completeness",
        json={"full_name": "Test Candidate"},
        headers={"Host": "127.0.0.1:8000", "Origin": "http://evil.com"},
    )
    assert r1.status_code == 403

    # 2. POST /api/v1/applications/track with cross-origin Origin
    r2 = client.post(
        "/api/v1/applications/track",
        json={"job_id": "test-job-id"},
        headers={"Host": "127.0.0.1:8000", "Origin": "http://evil.com"},
    )
    assert r2.status_code == 403

    # 3. POST /api/v1/system/worker/pause with cross-origin Origin
    r3 = client.post(
        "/api/v1/system/worker/pause",
        headers={"Host": "127.0.0.1:8000", "Origin": "http://evil.com"},
    )
    assert r3.status_code == 403
