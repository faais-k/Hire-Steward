"""Tests verifying frontend React SPA static asset serving, routes, and entry points."""

from __future__ import annotations

from fastapi.testclient import TestClient
from backend.app import main
from backend.app.main import create_app


def test_frontend_workbench_serving_and_views(tmp_path, monkeypatch) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        '<title>Hire-Steward</title><div id="root"></div><script src="/assets/index.js"></script>',
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)
    app = create_app()
    with TestClient(app, base_url="http://localhost") as client:
        # 1. Root index.html serving React SPA entry point
        res = client.get("/")
        assert res.status_code == 200
        assert "text/html" in res.headers["content-type"]
        html = res.text

        # Verify React root mount and SPA assets
        assert '<div id="root"></div>' in html
        assert any(marker in html for marker in ['/assets/', 'main.tsx'])
        assert "Hire-Steward" in html
        assert "ssr-template" not in html
        assert "script-src 'self'" in res.headers["content-security-policy"]

        # 2. Explicit /workbench route
        res_wb = client.get("/workbench")
        assert res_wb.status_code == 200
        assert '<div id="root"></div>' in res_wb.text
        assert "Hire-Steward" in res_wb.text
        assert "ssr-template" not in res_wb.text


def test_missing_frontend_build_does_not_serve_source_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path / "missing")
    client = TestClient(create_app(), base_url="http://localhost")
    assert client.get("/workbench").json() == {"detail": "FRONTEND_BUILD_REQUIRED"}
    assert client.get("/vite.config.ts").status_code == 404
    assert client.get("/health").status_code == 200
