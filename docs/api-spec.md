# Hire-steward — Internal API Specification (Proposed)

**Status:** Partial implementation. Foundation 1 implements liveness, compensation policy settings, and compensation-only assessment endpoints. Foundation 2 adds database readiness. Foundation 3 implements the narrow local candidate-evidence routes below; other routes remain proposals.

## 1. API conventions

- Prefix all endpoints with `/api/v1`.
- Use JSON for structured data. Foundation 3 document versions use a bounded raw `text/plain` body; multipart remains a future proposal, not an implemented contract.
- Use Pydantic request/response schemas and stable error codes.
- All state-changing requests should accept an idempotency key where repeated client requests could duplicate work.
- Long-running tasks return a run/task ID and `202 Accepted`; UI polls status or consumes a future push channel. Do not keep a request open while crawling sources or waiting for an LLM/human.
- Provide pagination, stable sorting and bounded page size.
- Use UTC ISO 8601 for timestamps; include configured timezone when displaying schedule-local times.
- Include `request_id` / `correlation_id` in responses and logs.
- The current API is loopback-only by default and requires matching local `Host`/`Origin` on state-changing requests. This is not authentication and is not a remote-deployment security boundary.

## 2. Error response

Proposed shape:

```json
{
  "error": {
    "code": "POLICY_BLOCKED",
    "message": "This application needs review before submission.",
    "retryable": false,
    "field_errors": [],
    "correlation_id": "..."
  }
}
```

Do not return stack traces, secret values, full provider requests, raw resumes or unredacted source payloads. `message` is safe and user-facing; diagnostics live in restricted logs.

## 3. Proposed routes

### Implemented in Foundation 1

- `GET /health` — process liveness; does not check PostgreSQL.
- `GET /api/v1/settings/policies` — returns the persisted `minimum_compensation` as an exact two-decimal string, currency, annual period, and version. Returns `503` when the database setting or migration is unavailable.
- `PATCH /api/v1/settings/policies` — accepts `{ "minimum_compensation": { "amount": "100000.00", "currency": "INR", "period": "YEAR" } }`. `amount` must be a plain decimal string with at most two fractional digits and fit `NUMERIC(18,2)`; JSON numbers, negatives, exponent notation, NaN, infinity, and unknown fields are rejected. Zero is valid. The change and audit row commit together; unchanged values do not create a change event. State-changing local requests require matching loopback `Host` and `Origin` headers.
- `POST /api/v1/compensation/assessments` — synchronously stores one deterministic compensation-only assessment. Required `job_reference` is an opaque ID; `reported_status` is `PAID`, `UNPAID`, or `UNKNOWN`. For a paid report, send either `amount` or paired `minimum_amount`/`maximum_amount`, each as a decimal string, and source `currency`/`period`. `evidence_reference`, when present, is an opaque identifier limited to letters, digits, `.`, `_`, `:`, and `-`; URL-shaped values are rejected with the safe HTTP `422` response `{"detail":"INVALID_REQUEST"}`. Monthly input is annualized only after evidence is trusted and only with `period: "MONTH"` and `recurring: true`. The server loads the persisted preference in a transaction and snapshots its amount, currency, period, and version. **Every observation received through this public endpoint is `UNVERIFIED`**, returns `REVIEW_REQUIRED`/`EVIDENCE_UNVERIFIED`, and has `eligible_to_submit: false`, regardless of amount or reported status. A caller cannot set a verification state, trusted status, outcome, reason code, or threshold; unknown fields are rejected with safe HTTP `422` response `{"detail":"INVALID_REQUEST"}`. The endpoint returns reported fields (`reported_status`, `reported_amount`, `reported_currency`, `reported_period`, `reported_evidence_reference`) and an explicit evidence verification state. An arbitrary accepted opaque reference is metadata only; it is not proof of retrieval, authenticity, or support for an amount. A reported unpaid status is not presented as a confirmed unpaid fact; a trusted, confirmed unpaid classification will remain independently blocked once an authorized verifier exists.
- `GET /api/v1/compensation/assessments/{assessment_id}` — returns the threshold snapshot and reported observation. Legacy rows without verification provenance are treated as unverified by the effective API result; original stored assessment fields are preserved but are not authoritative for eligibility.

Public compensation assessments record unverified observations. Application approval uses a separate, guarded Ashby discovery path that binds structured salary to the exact board, posting and observation. It rejects stale, missing or conflicting evidence. The backend supports simulation and recording an external submission that the candidate already completed. See [ADR-0031](decisions/ADR-0031-compensation-provenance-and-packet-review.md).

### Implemented in Foundation 2

- `GET /ready` — checks database connectivity, the tables and columns required by the current SQLAlchemy model metadata plus `alembic_version`, the applied Alembic revision against local migration heads, and the valid singleton INR/year compensation-preference setting. It performs no migration, repair, or write. Returns `200 {"status":"ready"}` only when all checks pass; otherwise returns safe `503` error codes. `/health` remains a process-liveness check and does not require a database.

### Health and system

- `GET /health` — process liveness only.
- `GET /ready` checks the database, schema, policy state and, when background services are enabled, the local worker's persisted heartbeat and threads. Worker unavailability returns HTTP 503 with `BACKGROUND_WORKER_NOT_READY`.
- `GET /api/v1/system/status` — application version, scheduler state, worker heartbeat, next run time, enabled source count. Must not reveal secrets.
- `POST /api/v1/system/worker/pause` and `POST /api/v1/system/worker/resume` control the current process's worker. An unavailable worker returns HTTP 503.

### Settings and profile

Read settings with `GET /api/v1/settings`. Submit partial updates with `PATCH` or the compatible `PUT` on the same path. The service validates merged values, persists them in `user_settings`, and audits the updated field names.

| Field | API type | Default | Validation |
| --- | --- | --- | --- |
| `target_roles` | Array of strings | AI Engineer, AI Developer, AI/backend, Forward Deployed Engineer | Excluded role categories require `allow_broadened_roles`. |
| `target_locations` | Array of strings | Remote, Bengaluru, India | Values are location strings. |
| `workplace_arrangements` | Array of strings | `remote`, `hybrid` | Items use `remote`, `hybrid`, or `onsite`. |
| `sponsorship_requirement` | String | `not_required` | `not_required`, `required`, or `will_sponsor_only`. |
| `same_company_cooldown_days` | Integer | 30 | 0 through 730 inclusive. |
| `daily_application_cap` | Integer | 5 | 1 through 100 inclusive. |
| `auto_tailor_resume` | Boolean | `true` | Controls automatic draft generation during readiness, planning and handoff. Explicit draft requests stay available. |
| `dry_run_simulation_mode` | Boolean | `true` | `false` returns HTTP 422 with `SIMULATION_DISABLED` from both simulation routes before dispatch or replay. Scenario values belong to simulation requests. |

The same API persists `allow_broadened_roles`, `ai_provider_mode` and `ai_budget_limit_usd`. Credentials use runtime configuration. The settings round trip is covered by `test_settings_roundtrip.py` and the dedicated PostgreSQL test in `test_m2_postgres_integration.py`.

`minimum_compensation` uses `{ "minimum_compensation": { "amount": "100000.00", "currency": "INR", "period": "YEAR" } }`. The amount is a finite, nonnegative decimal string. The default is INR 100,000 per year. A successful change records values, timestamp, actor and version in the compensation audit. The server owns validation and persistence.

### Compensation evidence trust boundary

`reported_status` and `evidence_verification_state` describe different things. Caller-supplied status, amounts/ranges, units and reference are observations only; public callers cannot assign `VERIFIED` or another trusted state. Model-extracted status, amount, confidence, explanation, or decision is also unverified and cannot make an observation authoritative. A stored reference is metadata only. Before an assessment may use compensation as trusted evidence, a future controlled source-ingestion/verifier component must establish source identity and permitted access, retrieve and retain a content/version hash or immutable source snapshot, preserve the exact supporting text/span, validate amount/currency/period and paid status against that source, and record verifier method/version and timestamp. No such component exists today, so the current API has no route or code path that marks public evidence verified.

The assessment endpoint and read endpoint do not establish eligibility to submit. Any unverified evidence is review-required and not submission-eligible. Once trusted ingestion exists, only an internal service may construct the trusted domain evidence object; the HTTP schema remains unable to manufacture that authority. Safe request validation errors do not echo submitted values.

### Candidate evidence

Foundation 3 implements only the following local routes. Every write requires matching local `Host`/`Origin`; this guard is not authentication.

- `POST /api/v1/documents` accepts strict JSON `{ "display_name": "..." }` and returns active logical-document metadata (`201`). `GET /api/v1/documents`, `GET /api/v1/documents/{document_id}`, and `GET /api/v1/documents/{document_id}/versions` return metadata only. `POST /api/v1/documents/{document_id}/retire` retires a document idempotently; it does not delete versions or blobs.
- `POST /api/v1/documents/{document_id}/versions` accepts a non-empty, incrementally consumed `text/plain` or `text/plain; charset=utf-8` raw body and required safe `X-Original-Filename`. Actual bytes, not `Content-Length`, are capped at 10 MiB; invalid UTF-8, NUL, empty input, unsafe names, unsupported media, retired documents, or unavailable quota fail safely. Responses return no raw text, absolute path, temporary key, or storage key.
- `POST /api/v1/facts` accepts strict closed fact values for `SKILL`, `EDUCATION`, `EMPLOYMENT`, `PROJECT`, and `CERTIFICATION`; the server computes its value hash and returns only `UNREVIEWED` facts. Caller/model state, confidence, hash, extraction, verifier, or storage-key claims are rejected.
- `GET /api/v1/facts`, `GET /api/v1/facts/{fact_id}`, `POST /api/v1/facts/{fact_id}/provenance`, and `GET /api/v1/facts/{fact_id}/provenance` provide metadata. Provenance validates a stored-version byte span, rehashes immutable content, derives the span hash server-side, and discards any matching client excerpt. It never promotes the fact from `UNREVIEWED` or proves semantic support/truth.

There is no multipart route, raw-file download, reprocess/extraction task, verification endpoint, fact-edit/verification workflow, or source/document parser in this implementation.

### Sources and discovery

- `GET /api/v1/sources`
- `GET /api/v1/sources/{source_id}`
- `PATCH /api/v1/sources/{source_id}/settings` — enable/disable, allowed operations and rate cap; requires current terms/capability metadata for activation.
- `POST /api/v1/runs/discovery` — start a permitted discovery run.
- `GET /api/v1/runs`
- `GET /api/v1/runs/{run_id}`
- `GET /api/v1/sources/{source_id}/health`

### Installed Stage 1 capability projections

`GET /api/v1/sources` adds `capabilities[]`. `GET /api/v1/sources/{source_name}/subscriptions` also returns the array with the exact board and bound endpoint. Each entry identifies `operation`, `principal`, `channel`, `tier`, `state`, and `reason`. Installed public reads include `region`, `tenant`, `contract_version`, `endpoint`, `method: GET`, and the review dates when known. A catalogue entry grants no outbound authority. The existing source, subscription and operator configuration must all permit an operation when it runs.

`PATCH /api/v1/sources/{source_name}/subscriptions/{subscription_id}` accepts the existing `{ "is_enabled": false }` board control. With an `operation` of `DISCOVER_LIST` or `READ_QUESTIONS`, it changes the named read only. Greenhouse is the sole installed `READ_QUESTIONS` contract. The route requires the existing same-origin guard and returns 409 for an unsupported or unapproved scope. Submission operations are rejected by the request schema. Discovery and Greenhouse previews can return 409 with `SOURCE_OPERATION_NOT_ALLOWED`, `SOURCE_OPERATION_REVOKED` or `SOURCE_OPERATION_EXPIRED` and never treat a denied response as a completed page.

Job detail's `job_identity` carries `canonical_job_id`, `state` and `reason`, plus the exact provider identity when verified. For a possible alias it may report a related local posting ID whose exact provider identity matches the link. States are `UNRESOLVED`, `POSSIBLE`, `VERIFIED` and `REJECTED`. `VERIFIED` describes identity provenance. Posting liveness and the freshness required for a question preview are checked separately. Every candidate-supplied reference remains review evidence.

### Jobs and assessment

- `GET /api/v1/jobs` — filters for status, score band, confidence, location, salary, sponsorship, source and recency.
- `GET /api/v1/jobs/{job_id}` — normalized job plus current snapshot, source links, `job_identity` and `capabilities`. Use the local posting UUID. A native identifier shared by multiple observations returns `409 POSTING_ID_AMBIGUOUS`.
- `GET /api/v1/jobs/{job_id}/snapshots`
- `POST /api/v1/jobs/{job_id}/assess` — async assessment task.
- `GET /api/v1/jobs/{job_id}/assessment`
- `POST /api/v1/jobs/{job_id}/decision` — user decision such as pursue, skip, snooze; decision must not override truthfulness, source permission or external policy gates.

Each future job assessment response must include the threshold amount/currency/annualized period used and any recorded conversion basis. Reassessment after a preference change creates a new assessment; it must not rewrite prior assessment or application history. Dashboard and scheduled evaluations must use the same persisted setting. Unknown, unverified, not defensibly annualizable, or threshold-straddling compensation requires review; a verified unpaid classification is ineligible at every setting. Publicly reported unpaid status remains unverified and cannot proceed.

### Application preparation and workflow

- `POST /api/v1/preparation/tailor` returns generated documents and a signed `draft_evidence_token`. Include it when freezing generated documents and any edits. A stale token returns HTTP 409 `DRAFT_EVIDENCE_INVALID`.
- `POST /api/v1/preparation/plan` and `POST /api/v1/applications/{application_id}/submission-plan` create a frozen unreviewed packet. The approval flag on older preparation clients has no authority.
- `POST /api/v1/preparation/plan/{plan_id}/review` records candidate review of the displayed `packet_sha256`. A changed hash returns HTTP 409 `PLAN_CHANGED`.
- `POST /api/v1/preparation/plan/{plan_id}/approve` and `POST /api/v1/applications/{application_id}/plans/{plan_id}/approve` recheck the five authorization prerequisites. Missing review returns HTTP 422 `USER_REVIEW_REQUIRED`.
- `POST /api/v1/applications/{application_id}/simulate-submission` rehearses against the frozen packet. An explicitly supplied missing packet or posting returns HTTP 404. Reusing a key for a different packet or mode returns HTTP 422. Simulated failures without a receipt carry the stored outcome and error code.
- `GET /api/v1/applications/{application_id}/handoff` selects the employer destination from the current immutable observation used by the approval policy. It withholds a destination if its stored proof cannot be verified. Each frozen answer must match its specific consented Answer Bank entry.
- `POST /api/v1/applications/{application_id}/confirm-submission` records the candidate's explicit confirmation of an external submission in the local tracker.

See the [mounted route inventory](ROUTE_INVENTORY.md) for the remaining operations.

### Answer bank

- `GET /api/v1/answer-bank`
- `POST /api/v1/answer-bank`
- `PATCH /api/v1/answer-bank/{item_id}`
- `POST /api/v1/answer-bank/{item_id}/approve-reuse`
- `POST /api/v1/answer-bank/{item_id}/revoke-reuse`

### AI usage and evaluations

- `GET /api/v1/ai/usage`
- `GET /api/v1/ai/providers`
- `PATCH /api/v1/ai/provider-policy` — no secret values returned.
- `GET /api/v1/metrics/summary`
- `GET /api/v1/evaluations/runs`

### Export/import

- `POST /api/v1/exports` — create versioned export with explicit data selection.
- `GET /api/v1/exports/{export_id}`
- `POST /api/v1/imports/validate` — inspect manifest/integrity/schema without mutating live state.
- `POST /api/v1/imports` — stage import; commit only after report/confirmation.

## 4. Core request contracts

### Start discovery

```json
{
  "source_ids": ["source-id"],
  "mode": "incremental",
  "backfill_days": null,
  "dry_run": true
}
```

`mode` should be one of `initial_backfill`, `incremental`, `reconcile`. The server decides allowed backfill behavior based on source capability and stored checkpoint. User-supplied source IDs cannot bypass the source registry.

### Start submission

```json
{
  "approved_preview_hash": "sha256:...",
  "consent_record_id": "...",
  "idempotency_key": "client-generated-unique-value"
}
```

Do not accept arbitrary answer JSON, arbitrary destination URL, headers, browser scripts, or a field map from the client as authority. The server loads the frozen preview, reads the current persisted settings, rechecks all policy gates deterministically, including unpaid and minimum-compensation checks, and creates the trusted plan. A setting change after a prior assessment does not alter that saved history; preparation, scheduled work and final submission must apply the current persisted setting and preserve the setting snapshot used for each new evaluation. Never change records of already-submitted applications merely because a preference changes.

## 5. Concurrency and idempotency

- Use idempotency key table/record for task-creating POST operations.
- The same key and same request payload returns the original task/attempt response.
- Same key with a different payload returns a conflict.
- Database unique constraints and transactions enforce one active submission per vacancy and global concurrency limit.
- Long tasks use a durable task/run record; process memory is not the sole state store.
- A browser or HTTP submission attempt is not replayable after uncertainty without a reconciliation path.

## 6. Security and input validation

- Limit upload bytes and parsed content length; reject unsupported media safely.
- Sanitize and never trust original filenames as filesystem paths.
- Validate external URLs against source registry/domain allowlist to reduce SSRF risk.
- Prevent user-controlled callback URLs, arbitrary redirects and internal-network access from source adapters.
- Escape/render job descriptions safely; do not insert raw HTML unsanitized.
- Rate limit state-changing operations, exports and login/authentication if remote access is enabled.
- Validate IDs and authorization for every referenced resource; do not rely on opaque IDs as access control.

## 7. Versioning and API documentation

FastAPI-generated OpenAPI is useful but not a replacement for this behavior contract. Any breaking response/request change needs an explicit migration/deprecation decision. Record API schema version with exported data and important application snapshots.
