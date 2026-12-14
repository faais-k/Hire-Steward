from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.app.adapters.storage import EvidenceStorage
from backend.app.api.routes.application_tracking import router as application_tracking_router
from backend.app.api.routes.candidate_evidence import router as candidate_evidence_router
from backend.app.api.routes.evidence_sources import router as evidence_sources_router
from backend.app.api.routes.candidate_profile import router as candidate_profile_router
from backend.app.api.routes.answer_bank import router as answer_bank_router
from backend.app.api.routes.compensation import router as compensation_router
from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.job_discovery import router as job_discovery_router
from backend.app.api.routes.job_intake import router as job_intake_router
from backend.app.api.routes.system import router as system_router
from backend.app.api.routes.settings import router as settings_router
from backend.app.api.routes.source_registry import router as source_registry_router
from backend.app.api.routes.ai_router import router as ai_router
from backend.app.api.routes.preparation import router as preparation_router
from backend.app.api.routes.data_portability import router as data_portability_router
from backend.app.api.routes.interview import router as interview_router
from backend.app.api.routes.local_campaign import router as local_campaign_router
from backend.app.api.routes.gmail_connection import router as gmail_connection_router
from backend.app.api.routes.integration_connections import router as integration_connections_router
from backend.app.api.routes.lever_dispatch import router as lever_dispatch_router
from backend.app.api.routes.browser_dispatch import router as browser_dispatch_router
from backend.app.api.routes.greenhouse_questions import router as greenhouse_questions_router
from backend.app.api.schemas import error_response
from backend.app.db.session import make_session_factory
from backend.app.evidence_config import EvidenceSettings, evidence_settings_from_environment
from backend.app.logging_config import configure_logging, correlation_id_ctx
from backend.app.services.redis_runtime import redis_runtime_from_environment

configure_logging()

ALLOWED_CLIENT_HOSTS = {
    "127.0.0.1",
    "::1",
    "::ffff:127.0.0.1",
    "localhost",
    "testclient",
}

ALLOWED_ORIGIN_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
}
CORRELATION_ID_PATTERN = re.compile(rb"[a-zA-Z0-9_-]{1,64}")
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class CorrelationIdMiddleware:
    """Assign or propagate X-Correlation-ID for every request and set contextvar."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            cid_bytes = headers.get(b"x-correlation-id")
            if cid_bytes is not None and CORRELATION_ID_PATTERN.fullmatch(cid_bytes):
                cid = cid_bytes.decode("ascii")
            else:
                cid = uuid.uuid4().hex

            token = correlation_id_ctx.set(cid)

            async def send_wrapper(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    headers_list = list(message.get("headers", []))
                    headers_list.append((b"x-correlation-id", cid.encode("utf-8")))
                    message["headers"] = headers_list
                await send(message)

            try:
                await self.app(scope, receive, send_wrapper)
            finally:
                correlation_id_ctx.reset(token)
            return

        await self.app(scope, receive, send)


class LocalClientOnlyMiddleware:
    """Enforce local loopback client execution.

    TrustedHostMiddleware validates only the HTTP Host header, which can be
    spoofed if the server listens on a non-loopback network interface.
    This middleware verifies the ASGI client socket IP and any cross-origin
    headers to ensure only local loopback callers can access the service.
    """

    def __init__(self, app: ASGIApp, allowed_hosts: set[str] | None = None) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts or ALLOWED_CLIENT_HOSTS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            client = scope.get("client")
            client_host = client[0] if client else None
            if not client_host or client_host not in self.allowed_hosts:
                response = JSONResponse(
                    status_code=403,
                    content={"detail": "LOCAL_LOOPBACK_REQUIRED"},
                )
                await response(scope, receive, send)
                return

            # Reject untrusted cross-origin requests
            headers = dict(scope.get("headers", []))
            origin_raw = headers.get(b"origin")
            if origin_raw is not None:
                origin_str = origin_raw.decode("latin1", errors="ignore").strip()
                if origin_str and origin_str != "null":
                    try:
                        parsed = urlsplit(origin_str)
                        origin_host = parsed.hostname
                    except Exception:
                        origin_host = None
                    if not origin_host or origin_host.lower() not in ALLOWED_ORIGIN_HOSTS:
                        response = JSONResponse(
                            status_code=403,
                            content={"detail": "LOCAL_LOOPBACK_REQUIRED"},
                        )
                        await response(scope, receive, send)
                        return
                elif origin_str == "null":
                    response = JSONResponse(
                        status_code=403,
                        content={"detail": "LOCAL_LOOPBACK_REQUIRED"},
                    )
                    await response(scope, receive, send)
                    return

        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    """Inject response isolation and security hardening headers into all HTTP responses.

    Enforces:
    - Cross-Origin-Resource-Policy: same-origin
    - Cross-Origin-Opener-Policy: same-origin
    - X-Content-Type-Options: nosniff
    - X-Frame-Options: DENY
    """

    HEADERS: tuple[tuple[bytes, bytes], ...] = (
        (b"cross-origin-resource-policy", b"same-origin"),
        (b"cross-origin-opener-policy", b"same-origin"),
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
    )
    WORKBENCH_CSP = (
        b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        b"img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; "
        b"base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            async def send_wrapper(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    headers_list = list(message.get("headers", []))
                    existing_names = {k.lower() for k, _ in headers_list}
                    for header_name, header_value in self.HEADERS:
                        if header_name not in existing_names:
                            headers_list.append((header_name, header_value))
                    if scope["path"] in {"/", "/workbench", "/index.html"}:
                        if b"content-security-policy" not in existing_names:
                            headers_list.append((b"content-security-policy", self.WORKBENCH_CSP))
                    message["headers"] = headers_list
                await send(message)

            await self.app(scope, receive, send_wrapper)
            return

        await self.app(scope, receive, send)


logger = logging.getLogger("hire_steward.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI application lifespan managing background worker and scheduler services."""
    session_factory = getattr(app.state, "session_factory", None)
    enable_background = getattr(app.state, "enable_background_services", None)
    env_background = os.getenv("ENABLE_BACKGROUND_SERVICES")
    explicit_background = enable_background is True or (
        env_background is not None and env_background.lower() in ("true", "1", "yes")
    )
    if enable_background is None:
        enable_background = env_background is None or explicit_background

    bind = session_factory.kw.get("bind") if session_factory is not None else None
    database_url = getattr(bind, "url", None)
    if (
        database_url is not None
        and database_url.database == "jobpilot_workspace"
        and not explicit_background
    ):
        enable_background = False
        logger.info("Background services disabled for protected database jobpilot_workspace.")

    app.state.background_services_required = enable_background
    redis_runtime = None
    if session_factory is not None and enable_background:
        try:
            from backend.app.services.background_worker import BackgroundWorker
            from backend.app.services.redis_queue import RedisQueue
            from backend.app.services.scheduler import LocalScheduler

            if database_url is not None:
                try:
                    redis_runtime = redis_runtime_from_environment(database_url)
                except ValueError:
                    app.state.redis_configuration_error = "INVALID_REDIS_CONFIGURATION"
                    logger.warning("Redis configuration is invalid. Using PostgreSQL task polling.")
            app.state.redis_runtime = redis_runtime
            queue = (
                RedisQueue(redis_runtime.client, namespace=redis_runtime.namespace)
                if redis_runtime is not None
                else None
            )
            invalidate_queue_counts = (
                redis_runtime.invalidate_queue_counts if redis_runtime is not None else None
            )
            worker = BackgroundWorker(
                session_factory=session_factory,
                dispatch_queue=queue,
                on_queue_changed=invalidate_queue_counts,
            )
            from backend.app.services.evidence_source_sync import SYNC_TASK, sync_source

            storage, settings = app.state.evidence_storage, app.state.evidence_settings
            if storage is not None and settings is not None:
                worker.register_handler(SYNC_TASK, lambda payload, session: sync_source(payload, session, storage, settings))
            app.state.background_worker = worker
            worker.start()

            scheduler = LocalScheduler(
                session_factory=session_factory,
                on_queue_changed=invalidate_queue_counts,
            )
            app.state.local_scheduler = scheduler
            scheduler.start()
            logger.info("BackgroundWorker and LocalScheduler initialized.")
        except Exception:
            logger.warning("Could not initialize background services on startup.")

    try:
        yield
    finally:
        scheduler = getattr(app.state, "local_scheduler", None)
        if scheduler is not None:
            try:
                scheduler.stop()
            except Exception:
                logger.warning("Error stopping LocalScheduler.")

        worker = getattr(app.state, "background_worker", None)
        if worker is not None:
            try:
                worker.stop(drain_timeout_seconds=5.0)
            except Exception:
                logger.warning("Error stopping BackgroundWorker.")
        if redis_runtime is not None:
            redis_runtime.client.close()
        from backend.app.services.job_search import job_vector_store
        from backend.app.services.vector_store import vector_store

        job_vector_store.close()
        vector_store.close()


def create_app(
    *,
    database_url: str | None = None,
    session_factory: sessionmaker[Session] | None = None,
    evidence_settings: EvidenceSettings | None = None,
    enable_background_services: bool | None = None,
) -> FastAPI:
    resolved_database_url = database_url or os.getenv("DATABASE_URL")
    app = FastAPI(
        title="Hire-steward API",
        description=(
            "Hire-steward is a local-first, user-controlled job discovery and "
            "application-management platform. Public compensation assessments "
            "remain review-required and cannot authorize application submission."
        ),
        version="0.1.0",
        lifespan=lifespan,
        responses={403: error_response(
            "LOCAL_LOOPBACK_REQUIRED, or LOCAL_SAME_ORIGIN_REQUIRED on routes with a same-origin check."
        )},
    )
    if enable_background_services is not None:
        app.state.enable_background_services = enable_background_services
    app.state.session_factory = (
        session_factory
        if session_factory is not None
        else make_session_factory(resolved_database_url)
        if resolved_database_url
        else None
    )
    app.state.evidence_settings = evidence_settings or evidence_settings_from_environment()
    app.state.evidence_storage = (
        EvidenceStorage(app.state.evidence_settings)
        if app.state.evidence_settings is not None
        else None
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"],
    )
    app.add_middleware(LocalClientOnlyMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)

    app.include_router(health_router)
    app.include_router(system_router)
    app.include_router(compensation_router)
    app.include_router(candidate_evidence_router)
    app.include_router(evidence_sources_router)
    app.include_router(candidate_profile_router)
    app.include_router(answer_bank_router)
    app.include_router(job_discovery_router)
    app.include_router(job_intake_router)
    app.include_router(application_tracking_router)
    app.include_router(settings_router)
    app.include_router(source_registry_router)
    app.include_router(greenhouse_questions_router)
    app.include_router(ai_router)
    app.include_router(preparation_router)
    app.include_router(data_portability_router)
    app.include_router(interview_router)
    app.include_router(local_campaign_router)
    from backend.app.api.routes.gmail_drafts import router as gmail_drafts_router

    app.include_router(gmail_connection_router)
    app.include_router(gmail_drafts_router)
    app.include_router(integration_connections_router)
    app.include_router(lever_dispatch_router)
    app.include_router(browser_dispatch_router)

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        @app.get("/workbench", response_class=HTMLResponse)
        def serve_workbench():
            return FileResponse(
                index_file,
                headers={"Cache-Control": "no-cache, must-revalidate, max-age=0"},
            )

        class NoCacheStaticFiles(StaticFiles):
            def file_response(self, *args, **kwargs) -> Response:
                resp = super().file_response(*args, **kwargs)
                resp.headers["Cache-Control"] = "no-cache, must-revalidate, max-age=0"
                return resp

        app.mount("/", NoCacheStaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    else:
        @app.get("/", include_in_schema=False)
        @app.get("/workbench", include_in_schema=False)
        def frontend_build_missing():
            return JSONResponse(status_code=503, content={"detail": "FRONTEND_BUILD_REQUIRED"})

    @app.exception_handler(RequestValidationError)
    async def invalid_request_handler(
        _request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "INVALID_REQUEST"})

    generate_openapi = app.openapi

    def openapi_with_redacted_validation_errors() -> dict:
        schema = generate_openapi()
        models = schema.get("components", {}).get("schemas", {})
        if "HTTPValidationError" in models:
            models["HTTPValidationError"] = {
                "title": "HTTPValidationError",
                "type": "object",
                "required": ["detail"],
                "properties": {"detail": {"type": "string"}},
            }
        return schema

    app.openapi = openapi_with_redacted_validation_errors
    return app


app = create_app()
