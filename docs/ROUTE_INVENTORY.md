# Hire-Steward — Definitive FastAPI & Starlette Route Inventory

## Current mounted API inventory

The application exposes 148 mounted OpenAPI operations, comprising 59 GET, 71 POST, eight PATCH, eight PUT and two DELETE. The 89 modifying operations declare `require_local_same_origin`. Sensitive reads such as application site permission and saved form answers use the same guard.

The checked-in workbench is compiled before serving. A missing build returns HTTP 503 at the workbench entry, leaving health probes available. Worker lifecycle controls return HTTP 503 when the current process has no running worker. The detailed 2026-11-16 listing below is historical.

Mounted contract tests cover the operation inventory and same-origin boundary. Separate tests verify that pause and resume update the live worker and its stored status. The lists below retain the historical inventory. [Standing delivery evidence](codex-execution/STANDING_AUTONOMY_ACCEPTANCE.md) · [Stage 1 verification](codex-execution/STAGE_1_FINAL_ACCEPTANCE.md) · [Earlier API contract evidence](codex-execution/API-CONTRACTS.md).

| Method | Route | Current contract |
| --- | --- | --- |
| GET | `/api/v1/sources`, `/api/v1/sources/{source_name}/subscriptions` | Project installed capabilities, effective read permissions and the reason an operation is unavailable. |
| PATCH | `/api/v1/sources/{source_name}/subscriptions/{subscription_id}` | Existing same-origin board update. Optionally accepts `operation` plus `is_enabled` to manage one exact public read. |
| GET | `/api/v1/jobs/{posting_id}` | Adds canonical identity evidence and channel explanations. A native ID that matches multiple observations returns `409 POSTING_ID_AMBIGUOUS`. |
| GET | `/api/v1/applications/{application_id}` and `/handoff` | Include recent typed delivery and proof history, and indicate when an exact related posting already has a submission hold. |
| POST | `/api/v1/applications/{application_id}/delivery/reconcile` | Records candidate attestation for an exact application attempt with an uncertain or transport-accepted outcome. Requires the current tracker version and observed submission date. |
| POST | `/api/v1/preparation/plan/{plan_id}/review` | Records review of the supplied frozen `packet_sha256`. A stale hash returns 409 `PLAN_CHANGED`. Review leaves application authorization at `REVIEW_REQUIRED`. |
| POST | `/api/v1/preparation/plan/{plan_id}/approve` and `/api/v1/applications/{application_id}/plans/{plan_id}/approve` | Authorizes a separately reviewed packet subject to current proof and policy. Missing packet review returns 422 `USER_REVIEW_REQUIRED`. |
| GET, PUT | `/api/v1/integrations/lever/standing` | Reports local grant scope and counters. Enrollment requires the current revision, a configured exact Lever site and explicit disclosure confirmation. |
| POST | `/api/v1/integrations/lever/standing/{authority_id}/state` | Pauses, resumes or revokes the referenced grant revision. A revoked grant requires fresh enrollment. |
| GET, PUT | `/api/v1/sources/greenhouse/postings/{posting_id}/question-review` | Reopens a saved read-only form checkpoint and stores a local answer for its exact revision. Unsupported and sensitive questions remain for candidate handoff. |
| GET | `/api/v1/integrations/browser/plans/{plan_id}/delivery` | Returns browser delivery state and saved unanswered questions for the specified plan. Uses the same-origin guard and `Cache-Control: no-store`. |
| PUT | `/api/v1/integrations/browser/plans/{plan_id}/question-review` | Saves a local answer only for the exact permission, packet, form fingerprint, channel and review revision. Sensitive questions stay on the employer site. |
| GET | `/api/v1/profile/documents/{document_id}/versions/{version_id}/preview` | Reopens a saved extraction with provenance coordinates. Returns 404 for a mismatched document or missing version. Unavailable extraction or regenerated text differing from the saved artifact returns 409. The preview uses verified blobs and `Cache-Control: no-store`. |

**Generated:** 2026-11-16
**Audit Scope:** Complete Starlette / FastAPI application routing tree (`backend.app.main:app`).

## 1. Architectural Summary & Route Categorization

The application registers **84 total Starlette routing items** across four strictly categorized domains:

| Category | Count | Classification & Security Baseline |
|---|:---:|---|
| **1. Business API Handlers (State-Mutating)** | **44** | 100% enforce `require_local_same_origin` (CSRF guard), loopback TCP binding, and `SecurityHeadersMiddleware`. |
| **2. Business API Handlers (Read-Only)** | **31** | Guarded by loopback TCP binding and `SecurityHeadersMiddleware` (CORP, COOP, XCTO, Frame-Options). `GET /api/v1/data/export` also enforces `require_local_same_origin`. |
| **3. UI & Health Handlers** | **4** | Unencumbered browser navigation (`GET /workbench`, `GET /favicon.ico`) and operational probes (`GET /health`, `GET /ready`). Protected by loopback binding and response security headers. |
| **4. Static Mounts** | **1** | `MOUNT /` -> `NoCacheStaticFiles` serving compiled SPA assets with no-cache and CORP/COOP response headers. |
| **Subtotal (Application Route Items)** | **80** | **79 application HTTP handlers + 1 static mount.** |
| **5. Framework Documentation Handlers** | **4** | OpenAPI schema and Swagger/Redoc UI documentation (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`). Excluded from business logic counts. |
| **GRAND TOTAL (Starlette Route Items)** | **84** | **All 84 routing tree items accounted for with zero ambiguity.** |

---

## 2. Business API Handlers — State-Mutating (44 Handlers)

Every state-mutating route strictly enforces `require_local_same_origin` via FastAPI dependency injection, rejecting any cross-origin, null, or untrusted browser request with `HTTP 403 Forbidden`.

| # | Method | Path | Endpoint Handler | Origin Guard (`require_local_same_origin`) |
|:---:|:---:|---|---|:---:|
| 2 | `POST` | `/api/v1/system/worker/pause` | `backend.app.api.routes.system.pause_worker` | **ENFORCED** |
| 3 | `POST` | `/api/v1/system/worker/resume` | `backend.app.api.routes.system.resume_worker` | **ENFORCED** |
| 6 | `POST` | `/api/v1/system/tasks/{task_id}/retry` | `backend.app.api.routes.system.retry_task` | **ENFORCED** |
| 7 | `POST` | `/api/v1/system/tasks/{task_id}/cancel` | `backend.app.api.routes.system.cancel_task` | **ENFORCED** |
| 10 | `PATCH` | `/api/v1/settings/policies` | `backend.app.api.routes.compensation.update_policy_settings` | **ENFORCED** |
| 11 | `POST` | `/api/v1/compensation/assessments` | `backend.app.api.routes.compensation.assess_job_compensation` | **ENFORCED** |
| 13 | `POST` | `/api/v1/documents` | `backend.app.api.routes.candidate_evidence.create_document` | **ENFORCED** |
| 16 | `POST` | `/api/v1/documents/{document_id}/retire` | `backend.app.api.routes.candidate_evidence.retire_document` | **ENFORCED** |
| 18 | `POST` | `/api/v1/documents/{document_id}/versions` | `backend.app.api.routes.candidate_evidence.create_document_version` | **ENFORCED** |
| 19 | `POST` | `/api/v1/facts` | `backend.app.api.routes.candidate_evidence.create_fact` | **ENFORCED** |
| 22 | `POST` | `/api/v1/facts/{fact_id}/provenance` | `backend.app.api.routes.candidate_evidence.create_provenance` | **ENFORCED** |
| 24 | `POST` | `/api/v1/facts/{fact_id}/verify` | `backend.app.api.routes.candidate_evidence.verify_fact_endpoint` | **ENFORCED** |
| 25 | `POST` | `/api/v1/facts/{fact_id}/reject` | `backend.app.api.routes.candidate_evidence.reject_fact_endpoint` | **ENFORCED** |
| 27 | `PUT` | `/api/v1/profile` | `backend.app.api.routes.candidate_profile.update_profile` | **ENFORCED** |
| 28 | `POST` | `/api/v1/profile/completeness` | `backend.app.api.routes.candidate_profile.assess_completeness` | **ENFORCED** |
| 29 | `POST` | `/api/v1/profile/parse-document` | `backend.app.api.routes.candidate_profile.parse_uploaded_resume` | **ENFORCED** |
| 30 | `POST` | `/api/v1/profile/map-fact` | `backend.app.api.routes.candidate_profile.map_fact` | **ENFORCED** |
| 34 | `POST` | `/api/v1/answers` | `backend.app.api.routes.answer_bank.create_answer` | **ENFORCED** |
| 36 | `PATCH` | `/api/v1/answers/{answer_id}` | `backend.app.api.routes.answer_bank.update_answer` | **ENFORCED** |
| 37 | `DELETE` | `/api/v1/answers/{answer_id}` | `backend.app.api.routes.answer_bank.revoke_answer` | **ENFORCED** |
| 41 | `POST` | `/api/v1/jobs/seed-fixtures` | `backend.app.api.routes.job_discovery.seed_synthetic_fixtures` | **ENFORCED** |
| 42 | `POST` | `/api/v1/jobs/intake` | `backend.app.api.routes.job_discovery.intake_user_job` | **ENFORCED** |
| 43 | `POST` | `/api/v1/applications` | `backend.app.api.routes.application_tracking.track_job` | **ENFORCED** |
| 44 | `POST` | `/api/v1/applications/track` | `backend.app.api.routes.application_tracking.track_job` | **ENFORCED** |
| 48 | `PATCH` | `/api/v1/applications/{application_id}/status` | `backend.app.api.routes.application_tracking.change_application_status` | **ENFORCED** |
| 49 | `POST` | `/api/v1/applications/{application_id}/confirm-submission` | `backend.app.api.routes.application_tracking.confirm_submission` | **ENFORCED** |
| 50 | `POST` | `/api/v1/applications/{application_id}/mark-reviewed` | `backend.app.api.routes.application_tracking.mark_reviewed` | **ENFORCED** |
| 51 | `PATCH` | `/api/v1/applications/{application_id}` | `backend.app.api.routes.application_tracking.update_details` | **ENFORCED** |
| 52 | `POST` | `/api/v1/applications/{application_id}/archive` | `backend.app.api.routes.application_tracking.archive_app` | **ENFORCED** |
| 53 | `POST` | `/api/v1/applications/{application_id}/submission-plan` | `backend.app.api.routes.application_tracking.create_submission_plan` | **ENFORCED** |
| 54 | `POST` | `/api/v1/applications/{application_id}/plans/{plan_id}/approve` | `backend.app.api.routes.application_tracking.approve_application_plan` | **ENFORCED** |
| 55 | `POST` | `/api/v1/applications/{application_id}/simulate-submission` | `backend.app.api.routes.application_tracking.simulate_submission` | **ENFORCED** |
| 59 | `PUT` | `/api/v1/settings` | `backend.app.api.routes.settings.update_settings` | **ENFORCED** |
| 61 | `PATCH` | `/api/v1/sources/{source_name}` | `backend.app.api.routes.source_registry.update_source` | **ENFORCED** |
| 64 | `POST` | `/api/v1/ai/generate-draft` | `backend.app.api.routes.ai_router.generate_application_draft` | **ENFORCED** |
| 65 | `POST` | `/api/v1/ai/answer-question` | `backend.app.api.routes.ai_router.answer_application_question` | **ENFORCED** |
| 66 | `POST` | `/api/v1/preparation/tailor` | `backend.app.api.routes.preparation.generate_tailored_materials` | **ENFORCED** |
| 67 | `POST` | `/api/v1/preparation/plan` | `backend.app.api.routes.preparation.create_application_submission_plan` | **ENFORCED** |
| 68 | `POST` | `/api/v1/preparation/plan/{plan_id}/approve` | `backend.app.api.routes.preparation.approve_submission_plan` | **ENFORCED** |
| 69 | `POST` | `/api/v1/preparation/simulate` | `backend.app.api.routes.preparation.simulate_ats_dispatch` | **ENFORCED** |
| 70 | `POST` | `/api/v1/preparation/recruiter-message` | `backend.app.api.routes.preparation.generate_recruiter_outreach` | **ENFORCED** |
| 72 | `POST` | `/api/v1/data/export` | `backend.app.api.routes.data_portability.export_data` | **ENFORCED** |
| 74 | `POST` | `/api/v1/data/import/preview` | `backend.app.api.routes.data_portability.preview_import` | **ENFORCED** |
| 75 | `POST` | `/api/v1/data/import/commit` | `backend.app.api.routes.data_portability.commit_import` | **ENFORCED** |

---

## 3. Business API Handlers — Read-Only (31 Handlers)

Read-only business API endpoints serve data, search catalogs, and query workflow state. They are guarded by local TCP loopback socket binding (`127.0.0.1`) and `SecurityHeadersMiddleware` (`Cross-Origin-Resource-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin`, `X-Content-Type-Options: nosniff`, and `X-Frame-Options: DENY`).

| # | Method | Path | Endpoint Handler | Security Controls |
|:---:|:---:|---|---|---|
| 1 | `GET` | `/api/v1/system/status` | `backend.app.api.routes.system.get_system_status` | Loopback + CORP/COOP/XCTO |
| 2 | `GET` | `/api/v1/system/tasks` | `backend.app.api.routes.system.list_tasks` | Loopback + CORP/COOP/XCTO |
| 3 | `GET` | `/api/v1/system/tasks/{task_id}` | `backend.app.api.routes.system.get_task_detail` | Loopback + CORP/COOP/XCTO |
| 4 | `GET` | `/api/v1/system/activity` | `backend.app.api.routes.system.get_activity_feed` | Loopback + CORP/COOP/XCTO |
| 5 | `GET` | `/api/v1/settings/policies` | `backend.app.api.routes.compensation.read_policy_settings` | Loopback + CORP/COOP/XCTO |
| 6 | `GET` | `/api/v1/compensation/assessments/{assessment_id}` | `backend.app.api.routes.compensation.read_compensation_assessment` | Loopback + CORP/COOP/XCTO |
| 7 | `GET` | `/api/v1/documents` | `backend.app.api.routes.candidate_evidence.get_documents` | Loopback + CORP/COOP/XCTO |
| 8 | `GET` | `/api/v1/documents/{document_id}` | `backend.app.api.routes.candidate_evidence.get_document` | Loopback + CORP/COOP/XCTO |
| 9 | `GET` | `/api/v1/documents/{document_id}/versions` | `backend.app.api.routes.candidate_evidence.get_document_versions` | Loopback + CORP/COOP/XCTO |
| 10 | `GET` | `/api/v1/facts` | `backend.app.api.routes.candidate_evidence.get_facts` | Loopback + CORP/COOP/XCTO |
| 11 | `GET` | `/api/v1/facts/{fact_id}` | `backend.app.api.routes.candidate_evidence.get_fact` | Loopback + CORP/COOP/XCTO |
| 12 | `GET` | `/api/v1/facts/{fact_id}/provenance` | `backend.app.api.routes.candidate_evidence.get_provenance` | Loopback + CORP/COOP/XCTO |
| 13 | `GET` | `/api/v1/profile` | `backend.app.api.routes.candidate_profile.get_profile` | Loopback + CORP/COOP/XCTO |
| 14 | `GET` | `/api/v1/profile/documents/{document_id}/versions/{version_id}/original` | `backend.app.api.routes.candidate_profile.get_original_binary_document` | Loopback + CORP/COOP/XCTO |
| 15 | `GET` | `/api/v1/profile/documents/{document_id}/versions/{version_id}/text-artifact` | `backend.app.api.routes.candidate_profile.get_extracted_text_artifact` | Loopback + CORP/COOP/XCTO |
| 16 | `GET` | `/api/v1/answers` | `backend.app.api.routes.answer_bank.list_answers` | Loopback + CORP/COOP/XCTO |
| 17 | `GET` | `/api/v1/answers/{answer_id}` | `backend.app.api.routes.answer_bank.get_answer` | Loopback + CORP/COOP/XCTO |
| 18 | `GET` | `/api/v1/jobs` | `backend.app.api.routes.job_discovery.list_job_postings` | Loopback + CORP/COOP/XCTO |
| 19 | `GET` | `/api/v1/jobs/{posting_id}` | `backend.app.api.routes.job_discovery.get_job_detail` | Loopback + CORP/COOP/XCTO |
| 20 | `GET` | `/api/v1/jobs/{posting_id}/application-draft` | `backend.app.api.routes.job_discovery.get_job_application_draft` | Loopback + CORP/COOP/XCTO |
| 21 | `GET` | `/api/v1/applications` | `backend.app.api.routes.application_tracking.get_applications` | Loopback + CORP/COOP/XCTO |
| 22 | `GET` | `/api/v1/applications/{application_id}` | `backend.app.api.routes.application_tracking.get_application` | Loopback + CORP/COOP/XCTO |
| 23 | `GET` | `/api/v1/jobs/{posting_id}/tracking` | `backend.app.api.routes.application_tracking.get_job_tracking_status` | Loopback + CORP/COOP/XCTO |
| 24 | `GET` | `/api/v1/applications/{application_id}/attempts` | `backend.app.api.routes.application_tracking.list_application_attempts` | Loopback + CORP/COOP/XCTO |
| 25 | `GET` | `/api/v1/applications/{application_id}/handoff` | `backend.app.api.routes.application_tracking.get_manual_handoff_packet` | Loopback + CORP/COOP/XCTO |
| 26 | `GET` | `/api/v1/settings` | `backend.app.api.routes.settings.read_settings` | Loopback + CORP/COOP/XCTO |
| 27 | `GET` | `/api/v1/sources` | `backend.app.api.routes.source_registry.list_sources` | Loopback + CORP/COOP/XCTO |
| 28 | `GET` | `/api/v1/ai/status` | `backend.app.api.routes.ai_router.get_ai_status` | Loopback + CORP/COOP/XCTO |
| 29 | `GET` | `/api/v1/ai/providers` | `backend.app.api.routes.ai_router.list_ai_providers` | Loopback + CORP/COOP/XCTO |
| 30 | `GET` | `/api/v1/preparation/readiness/{posting_id}` | `backend.app.api.routes.preparation.get_submission_readiness` | Loopback + CORP/COOP/XCTO |
| 31 | `GET` | `/api/v1/data/export` | `backend.app.api.routes.data_portability.export_data` | Loopback + CORP/COOP/XCTO + `require_local_same_origin` |

---

## 4. UI & Operational Health Handlers (4 Handlers)

| # | Method | Path | Handler | Purpose & Security Profile |
|:---:|:---:|---|---|---|
| 1 | `GET` | `/health` | `backend.app.api.routes.health.health` | Operational probe. Loopback-bound, returns `{'status': 'ok'}` without CSRF overhead. |
| 2 | `GET` | `/ready` | `backend.app.api.routes.health.ready` | Readiness probe. Fails closed (HTTP 503) if DB unconfigured; returns HTTP 200 `ready` when connected. |
| 3 | `GET` | `/favicon.ico` | `backend.app.main.favicon` | Static favicon icon delivery. |
| 4 | `GET` | `/workbench` | `backend.app.main.serve_workbench` | SPA UI direct navigation entrypoint. Serves HTML with CORP/COOP/XCTO/Frame-Options headers. |

---

## 5. Static Mounts (1 Mount)

| # | Path | Name | App Implementation | Purpose & Security Profile |
|:---:|:---:|---|---|---|
| 1 | `/` | `frontend` | `NoCacheStaticFiles` | Serves frontend SPA assets (HTML/JS/CSS) with `Cache-Control: no-cache` and CORP/COOP headers. |

---

## 6. Framework Documentation Handlers (4 Handlers)

Generated automatically by FastAPI for API documentation. Kept separate from business API metrics.

| # | Method | Path | Purpose |
|:---:|:---:|---|---|
| 1 | `GET, HEAD` | `/openapi.json` | OpenAPI / Swagger / Redoc Documentation handler |
| 2 | `GET, HEAD` | `/docs` | OpenAPI / Swagger / Redoc Documentation handler |
| 3 | `GET, HEAD` | `/docs/oauth2-redirect` | OpenAPI / Swagger / Redoc Documentation handler |
| 4 | `GET, HEAD` | `/redoc` | OpenAPI / Swagger / Redoc Documentation handler |
