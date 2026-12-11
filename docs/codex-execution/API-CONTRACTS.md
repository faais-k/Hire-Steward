# API contract verification

### Stage 3B interactive browser delivery

The route inventory remains 117 mounted operations. The existing form-review response can expose the pinned assistance URL for a supported interruption. The delivery response adds `phase` and `review_available`; the underlying durable result and receipt contract remain in place. A browser task can be cancelled through the existing task route while it is filling and before the browser dispatch claim crosses into durable submission intent. Other running task types keep their current cancellation rule. [Interactive acceptance](AUTOMATION_ACCEPTANCE.md#stage-3b-interactive-contract).

### Stage 3 mounted contract

The Stage 3 inventory covers 117 mounted operations. The browser integration adds same-origin form review, dispatch and delivery endpoints. The default contract test checks that review and send deny execution when the isolated destination is absent. The mounted acceptance in `test_lever_dispatch_workflow.py` exercises actual loopback requests through the production Playwright module, including upload hashes, persisted receipts, claim replay and cancellation. The SQLite and native PostgreSQL suites passed on `ee16f78b685d` or byte-identical backend and contract inputs. [Stage 3 evidence](EVIDENCE.md#december-11-final-frozen-acceptance).

### December 10 frozen candidate and 114 mounted operations

The `39cd8743f795` candidate exposes 114 mounted operations. The four additions are the approved public GitHub repository inventory, README preview, README import and bulk evidence fact review. The shared API probe passed on SQLite and native PostgreSQL. It asserts that the exercised route set exactly equals the OpenAPI inventory, with applicable loopback and origin guards, request validation, declared response formats and operation outcomes. GitHub used a synthetic transport with allowlist and consent failures as well as successful import. The shared default-safe application returns expected errors for operations that require separate dispatch configuration. [Frozen verification](EVIDENCE.md#december-10-interrupted-candidate-verification).

### December 4 continuation

`GET /api/v1/sources` adds `supported_actions`. Its values describe available paths, independent of current provider, employer or candidate authorization. `GET /api/v1/campaign` can validate a single exact linked packet through the optional `validate_candidate_id` parameter. The validation requires same-origin loopback, returns `Cache-Control: no-store` and rechecks the existing FR-37 prerequisites. It writes no dispatch claim. There is no new mounted operation.

### December 4 snapshot and 110 mounted operations

The post-repair `18e3af655992` offline and PostgreSQL suites both passed. A separate live Groq check verified credential acceptance on the official model-list API. Inference and employer dispatch have no live result for this snapshot. [Final evidence](EVIDENCE.md#december-4-final-frozen-verification-and-groq-reconnection).

The offline `f8c0a8ed4f23` run verified all 110 registered operations against the mounted app. The contract covers loopback and applicable origin guards, 44 JSON-body operations, 13 typed query parameters, and local workflow outcomes. The new routes add explicit provider metadata checks and controlled Lever preview, send and delivery. Synthetic dispatch tests exercise the exact posting fingerprint, contact drift after preview, a durable claim before transport, one-shot replay and transition only on a confirmed receipt. Live credential checks and employer submission were outside the execution boundary. [Evidence](EVIDENCE.md#december-4-controlled-lever-and-policy-verification).

### Frozen automation snapshot and 106 mounted operations

The offline run at `bd9846704b61` verified the registered operation inventory, loopback and guarded-origin behavior, malformed JSON bodies and typed query inputs, and documented responses from the mounted app. It exercised the opt-in Gmail review and send gates, durable delivery reads, the Greenhouse default-off form gate and reviewed PDF download. Current-provider success, malformed output and authorization changes use explicit synthetic transport fixtures. Live sends and all candidate data remain outside the tests. [Evidence](EVIDENCE.md#december-3-owner-fieldwork-and-automation-development).

### Automation development and 101 mounted operations

The isolated SQLite selection covering hosted drafting, Autopilot, frozen DOCX and Gmail connection passed 106 tests with one PostgreSQL deselection. The shared contract probe exercised all 101 mounted operations with loopback and applicable same-origin checks, plus malformed body and typed query coverage. The workflow exercised denied default-off hosted drafting and unconfigured Gmail separately from the mocked successful provider contracts. Campaign scans deduplicate on retry, and the reviewed resume returned the documented Word MIME and ZIP container. No Google, Groq or employer request was sent by these checks.

### Saved evidence preview and 92 mounted operations

The offline parser and mounted API verification exited 0 with 76 passes in 11.33 seconds and one PostgreSQL-only deselection. The mounted workflow checked all 92 operations, including a persisted saved-document preview, rejection of mismatched document and version IDs, and local-only access. Separate parser cases verified the extracted UTF-8 coordinates, preserved document and fact counts, and rejection when regenerated text differs from the saved artifact. This run used SQLite and disposable evidence storage.

### Frozen packet review and 91 mounted operations

The offline journey and contract selection passed 70 tests in 32.14 seconds with exit 0. One PostgreSQL case was deselected. The mounted API used a migrated in-memory SQLite database, disposable evidence storage and the local Chroma index. Source observations used synthetic salary provenance with a dedicated posting and snapshot. No hosted endpoints were called. [Transcript](../../test-results/codex-fr37-journeys-fixture.log)

| Check | Executed result |
| --- | --- |
| Inventory and access | All 91 operations matched their registered routes and rejected a synthetic non-loopback caller. All 54 modifying operations and GET data export rejected absent and wrong-port Origin headers. |
| Requests and responses | All 38 JSON-body operations rejected malformed JSON and incorrect value types. The 10 typed query parameters rejected invalid values. The mounted workflow checked documented responses for 88 successful operations and checked three expected offline service errors. |
| Review and authorization | The workflow reviewed an exact frozen hash through `/api/v1/preparation/plan/{plan_id}/review`, observed `REVIEW_REQUIRED`, then used the two separate approval routes. The compensation journey rejected approval for a reviewed packet backed only by a public assessment. |
| Restore and replay | The restore journey retained historical records and required a new trusted compensation observation for the handoff. Separate replay cases rejected current source drift, missing salary proof, newly ineligible compensation, and changed or revoked answers and facts after an earlier success. [Replay transcript](../../test-results/codex-fr37-replay-final-fixtures.log) |

The dedicated PostgreSQL suite on final fingerprint `f4f05fef77ab` passed 96 cases including the same 91-operation workflow, shared guards, current handoff gates, and concurrent approval and rehearsal tests. [PostgreSQL transcript](../../test-results/codex-f4f05fef77ab-postgres.log).

### Earlier PostgreSQL and Chroma probe

On `14144bd46dbd`, the mounted probe ran the 90-operation workflow and shared boundary and request probes against a dedicated PostgreSQL schema and Chroma 1.5.9. It passed in 32.51 seconds with one upstream test-client deprecation warning. A separate lifespan probe enabled the worker and Redis and verified the successful pause and resume paths. Hosted transactions and exhaustive business-error permutations are outside this evidence. [Mounted probe](../../test-results/codex-chroma-postgres-mounted-contracts.log), [lifespan probe](../../test-results/codex-chroma-local-service-lifespan-rerun.log).

The executable PostgreSQL probe now lives alongside the offline contracts. Set `JOBPILOT_TEST_DATABASE_URL` privately to the dedicated loopback `jobpilot_test` database before running it.

```powershell
uv run --offline --locked --no-env-file pytest backend/tests/integration/test_api_operation_contracts.py -m postgres -q
```

Manual handoff returns `handoff_plan_id` only when the packet clears its current gates. Bound confirmation includes that ID and `expected_version` and rechecks the displayed packet before recording. A separate `record_without_materials` request with an explicit `applied_at` records historical status without assigning current draft content. The existing explicit-artifact confirmation remains available to API callers. [Concurrency evidence](EVIDENCE.md#fr-40-manual-handoff).

### Earlier offline baseline

On 2026-11-20, the offline locked API suite returned **5 passed in 4.80 seconds**. Starlette emitted one upstream AnyIO deprecation warning. The test application used its actual mounted routers, an Alembic-head SQLite database in memory, a temporary document store and vector index, and an isolated HTML file for the workbench route. There were no outbound provider requests or PostgreSQL connections. The vector check used SQLite.

```powershell
$env:VECTOR_STORAGE_ROOT = Join-Path ([System.IO.Path]::GetTempPath()) ('hire-steward-contract-vectors-' + [guid]::NewGuid().ToString('N'))
$env:EVIDENCE_STORAGE_ROOT = Join-Path ([System.IO.Path]::GetTempPath()) ('hire-steward-contract-evidence-' + [guid]::NewGuid().ToString('N'))
Remove-Item Env:DATABASE_URL,Env:LIVE_DISCOVERY_ENABLED -ErrorAction SilentlyContinue
$testScratch = Join-Path ([System.IO.Path]::GetTempPath()) ('hire-steward-api-pytest-' + [guid]::NewGuid().ToString('N'))
uv run --offline --locked --no-env-file pytest backend/tests/integration/test_api_operation_contracts.py --basetemp "$testScratch" -q --tb=short --show-capture=no
```

| Check | Executed result |
| --- | --- |
| Mounted OpenAPI inventory | 90 unique operation IDs and matching registered routes. There were 37 GET, 43 POST, seven PATCH, two PUT, and one DELETE operations. Workbench registration required the fixture HTML file. |
| Loopback boundary | All 90 rejected the synthetic non-loopback client with `403 LOCAL_LOOPBACK_REQUIRED` and included the same-origin resource and no-sniff headers. |
| Same-origin boundary | All 53 modifying operations and GET data export rejected absent and wrong-port Origin headers with `403 LOCAL_SAME_ORIGIN_REQUIRED`. This exercised the local single-user access policy. |
| Request validation | All 37 JSON-body operations rejected invalid JSON syntax and a valid JSON scalar with `422 INVALID_REQUEST`. All 10 declared integer and boolean query inputs rejected invalid values. Both streamed uploads exercised valid input and a relevant rejection. |
| Response validation | The same-origin workflow called all 90 operations and verified the observed status and media type. The 87 successful operations matched their documented status and content type, with declared response fields validated where present. The three offline-unavailable operations returned the confirmed errors below. |
| OpenAPI repairs | Automatic 422 responses now describe the redacted detail string. Document version upload documents 201 for creation and 200 for identical content. Both streamed uploads describe input media, and the workbench and both profile artifact downloads describe their actual output media. |

| Area | Behavior demonstrated by same-origin requests |
| --- | --- |
| Health and system | Liveness, migration-level readiness, synthetic workbench bytes, database and storage diagnostics, activity list, failed task retry resetting attempts, and durable task cancellation. Worker pause and resume returned `503 WORKER_UNAVAILABLE` with the worker intentionally disabled. |
| Preferences and compensation | PATCH and PUT settings read-back, independent compensation floor read-back, and a persisted assessment of public compensation remaining review-required. |
| Source registry | Source review and enablement read-back, employer subscription creation and disablement, duplicate rejection, wrong-source update rejection, and `409 LIVE_DISCOVERY_DISABLED` on sync. |
| Profile and evidence | Profile update and completeness output, new document/version read-back, identical upload replay, retirement, fact creation and verification lifecycle, provenance read-back, streamed resume parsing, original and extracted bytes, section-to-fact mapping, unsupported or missing upload body, and rejection of artifact reads under the wrong document. |
| Job discovery and applications | Synthetic seeding, both manual posting routes, lookup and deterministic match/draft responses, both tracking routes, notes and status transitions, stale update rejection with state preservation, review, both plan and approval routes, both offline simulation routes, persisted attempts and replay, manual handoff, synthetic local confirmation and duplicate prevention, and archive read-back. |
| Answers, AI, and interview | Answer create/read/update/revoke, consent filtering and exact-answer reuse, offline provider/status reporting, issuance of a zero-cost approval token, candidate fact index rebuild and count, question generation, evaluation and persisted attempt history. |
| Export and restore | Both export routes, manifest format, checksum-verified preview, import commit, and post-commit profile read-back. |

This suite leaves operation-specific PostgreSQL, Redis, browser and hosted-provider certification to their respective suites. It exercises representative fields and business errors. Separate mounted tests verify successful worker pause/resume with stored state and source sync with synthetic HTTP and checkpoint persistence. The SQLite vector rebuild and synthetic source sync leave Chroma and hosted integrations unverified.

### 2026-11-21 contract expansion

All 87 JSON operations now declare named success responses. The three binary or HTML operations declare their media types. Shared 403 and 422 responses match the wire, and exercised business failures document their error contracts. The mounted suite covers every operation and adds checks for atomic profile mapping, invalid combined compensation changes and answer consent. Portability still uses versioned dataset validation for individual records. Arbitrary fact values and audit metadata remain dynamic JSON by design.

Application status changes document HTTP 409 for illegal transitions and stale versions, HTTP 400 for direct attempts to set `APPLIED`, and HTTP 404 for missing applications. The mounted tracking and API contract selection passed with those distinct behavior cases.

The handoff response includes `application_version` and the workbench sends it back on manual confirmation. Both plan approval operations return HTTP 409 for closed or concurrently changed applications. The 88-case API and workflow selection includes the substantive persistence and error checks. [Transcript](../../test-results/codex-fr41-handoff-gate-green.log).

### PostgreSQL repetition

The same 90-operation mounted workflow, shared loopback and Origin guards, malformed JSON and query checks, and success-schema inventory ran against a migrated disposable schema in `jobpilot_test`. The probe passed in 7.11 s with exit 0. The evidence store and SQLite vector index were both private to this run. Business-error permutations, live services, and Chroma verification remain separately scoped. Run the probe with the same private `JOBPILOT_TEST_DATABASE_URL` and offline setup as the PostgreSQL suite.

```powershell
uv run --offline --locked --no-env-file pytest test-results/codex-postgres-mounted-contract-probe.py -q
```

[Probe source](../../test-results/codex-postgres-mounted-contract-probe.py) · [Transcript](../../test-results/codex-postgres-mounted-contract-probe.log).

Executable source is in [test_api_operation_contracts.py](../../backend/tests/integration/test_api_operation_contracts.py).
