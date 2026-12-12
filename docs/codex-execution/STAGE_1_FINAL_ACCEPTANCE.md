# Stage 1 final acceptance

## Verdict and tested source

**STAGE 1 — GO / COMPLETE for local acceptance.** Stage 1 CI publication remains pending owner approval. The local scope adds source capabilities, operation permission enforcement and posting identity evidence. Stage 2 and owner deployment require separate approval.

| Item | Value |
| --- | --- |
| Local implementation branch | `codex/stage1-multichannel-implementation-2026-12-12` |
| Tested source commit | `3bf0db73794c36f015a835567f5be15890296207` |
| Tested Git tree | `130c3f5c2b1b9612bbc94db1473e0888bd15f5b6` |
| Windows source fingerprint | `d845f38eb34601cb7b3f4bcb0cebba47276f22b31600fadc48836ffb98749490` |
| Base | Documentation closeout `e9bb4102882003e51c83c5388e3d13f93dd75db5` from accepted source `fc60fc2bc0d5a336f4f06569b5f125dca11e9aad` |

The isolated Stage 0 documentation branch `codex/stage0-acceptance-docs-2026-12-12` was pushed normally. Its remote SHA matched the local closeout commit. Its 11-file patch is documentation only and all application bytes match `fc60fc2`. The patch retains the original FR-46 policy and historical timing failures. The amended gate requires functional full-suite success with a measured wall time and preserves 240 seconds as an optimization target. Owner-specific evidence paths in the reviewed patch were converted into archive labels for publication. The original Windows acceptance was 1,708 passed, three justified skips, 125 expected PostgreSQL deselections and 181.253 seconds wall, exit 0. Both hosted jobs for the documentation commit passed, including the Compose recovery step. [Stage 0 final acceptance](STAGE_0_FINAL_ACCEPTANCE.md) · [Closeout CI run](https://github.com/faais-k/Hire-Steward/actions/runs/48851585788) · [Original accepted CI run](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174).

## Scope and traceability

The owner’s private December 11 plan governs Stage 1. Roadmap §1 defines the deliverable as source capabilities, identity and permission contracts. Migration A adds durable identity projections and independent operation permissions. Target architecture and workflow documents require Sources and Preparation explanations. The plan stays in the primary checkout. Older source discovery rules and FR-37 approval remain authoritative wherever they apply. [Stage 1 execution ledger](STAGE_1_EXECUTION.md) · [ADR-0047](../decisions/ADR-0047-source-scope-and-identity.md).

| ID | Implementation and reuse | Acceptance and boundary |
| --- | --- | --- |
| S1-CAP | `domain/provider_capabilities.py`, `adapters/source_registry.py` and `services/source_permissions.py` define capability keys, explicit principals and evidence tiers. Existing provider factory, DNS pins and endpoint/method checks remain in effect. | `test_source_registry_workflow`, `test_source_dns_boundary` and legacy provider contract tests cover current public reads, unknown operations, board scope, redirects and invitation to use an employer credential. No new send capability. |
| S1-PER | `SourceRequestBudget.claim` materializes a scoped read grant within committed quota accounting. `verify_discovery_read_permission` checks the captured revision at page/absence settlement and Greenhouse preview return. | Same-origin denial, revoked and expired grants, wrong source and board, scope changes during a response, last committed cursor and no absence inference on aborted runs. PostgreSQL exercises the shared rate budget under contention. |
| S1-ID | `services/job_identity.py` derives scoped stable IDs from authoritative provider observations. Exact unverified native references can propose an alias. Contradictions yield `REJECTED`. | `test_stage1_job_identity` exercises region, case, tenant, recognized links and conflict. Original snapshots, histories and trackers remain associated with original observation IDs. An ambiguous short ID requires the immutable local ID. |
| S1-UX | `SourcesView` and `PreparationView` consume the additive source, board and job-detail fields. Read-only status communicates approved public read, missing authority, disabled operations and manual handoff. | Vitest exercises typed actual consumer behavior. The Chromium journey posts a manual intake to the local FastAPI server, navigates to Sources, opens Preparation and reads identity plus channel evidence. It sends no applicant record to a provider. |
| S1-MIG | `0027_source_identity` adds `workspace_identity`, `canonical_jobs`, `job_identity_aliases` and `capability_permissions`. The projection flag and rehearsed encrypted recovery preserve a rollback path. | PostgreSQL tests upgrade from `0026` with existing postings and application hashes and repeat `upgrade head`. Fresh SQLite, PostgreSQL and browser fixture databases apply all revisions. Full native PostgreSQL coverage includes historical migration, shutdown and encrypted recovery. |
| S1-REG | Existing source transports, FR-37, campaign, tracker, queue, browser and backup code. | See the final verification matrix. Stage 1 hosted CI requires publication authorization. |
| S1-FUTURE | Shared cross-channel dispatch ledger, additional credentials, campaign routing, extension, real-site browser execution and extraction providers. | Outside Stage 1. Keep their existing permission boundaries. |

## Data, API and UI integration

The singleton workspace UUID and composite workspace key guard canonical ownership. Unique scoped native IDs and witness keys prevent conflicting persisted assignments. Migration A creates one unresolved identity per legacy observation. Existing tables and immutable packet/receipt storage are kept. Until cutover in a separately approved stage, old tracker and dispatch records remain authoritative. A possible alias never redirects a submission or confers posting freshness. A revoked read grant remains revoked across source review changes.

`GET /sources`, board listing and job detail add typed metadata. The existing board `PATCH` can name one exact read operation. Scope mismatch or revocation cannot open a connector. There are zero new mounted operations. Source and board listing display effective permission and expiry. Preparation requests identity/channel details on demand and offers loading, retry, verified, possible, conflict and unavailable states. It does not create an application. [API spec](../api-spec.md) · [Route inventory](../ROUTE_INVENTORY.md).

| Channel or provider | Supported Stage 1 authority |
| --- | --- |
| Greenhouse | Exact approved board public GET plus independently scoped fresh-posting questionnaire read. Candidate manual handoff. |
| Lever | Exact approved board public GET. The existing separate employer API path requires employer authority and approved packet. The catalogue projects external authority as required. |
| Ashby | Exact case-sensitive board public GET. Candidate manual handoff. |
| Candidate browser, extension and platform automation | No Stage 1 execution contract. The existing loopback browser continues to exercise its synthetic contract. |
| Gmail and partner APIs | The existing separate consented email workflow remains outside the new source registry’s grant model. No new partner scope or credential exchange. |
| Manual intake | Offline. An exact recognized link can identify a possible duplicate. Candidate controls the final application action. |

No provider sandbox, live employer, account operation or paid service is used for Stage 1 acceptance. The supported tier numbering remains 1 verified API, 2 permitted browser, 3 assisted, 4 public read/manual and 5 unavailable. The Stage 1 catalogue exposes tier 4 for established read/manual operations and tier 5 for unsupported or externally blocked operations.

## Executed verification

| Check | Executed evidence and result |
| --- | --- |
| Dependency lock, compilation and migration graph | Offline lock check and Python compilation passed. Alembic reports one head, `0027_source_identity`. No dependency files changed. |
| Focused policy and identity | 64 passed in the focused identity, permission, DNS and compensation run. The subsequent 20-case fixture and permission rerun passed on the final fixture. |
| Windows fast feedback | 50 passed, one POSIX-only skip, exit 0. Command wall 9.235 seconds. Clean candidate fingerprints and zero retained test processes. The POSIX-only recovery permissions case passed separately in WSL. |
| Windows complete offline | 1,717 passed, three expected skips and 126 PostgreSQL deselections, exit 0. Pytest 312.38 seconds, command wall 323.614 seconds. Full functionality passed. Observed wall time exceeded the nonblocking 240-second target. |
| Native PostgreSQL 18.4 and encrypted recovery | 121 passed and five Redis-dependent skips, exit 0, 217.828 seconds wall. Retained this run after confirming the only later backend change affected an unselected SQLite unit fixture. On the frozen final commit, all 12 migration/discovery cases passed in 21.15 seconds. Runtime and all PostgreSQL-selected files match the earlier run. |
| Redis 7.4.12 and PostgreSQL 16.2 in WSL | Five PostgreSQL/Redis and two standalone Redis cases passed, exit 0. Correct and incorrect credentials, AOF restart, retained pending Stream delivery, reconnection and task idempotency were exercised with the image binary and settings in a private network namespace. |
| Chroma and API contracts | The full Windows selection exercised native Chroma persistence across processes, corrupted-index rebuild, and the real wire contract and loopback checks for 117 mounted operations. Same-origin rejection was exercised for the 70 modifying operations and seven sensitive reads. |
| Projection-only rollback | A fresh migrated SQLite fixture showed that disabling the read projections hides their metadata while honoring an explicit revocation. The request was rejected before the transport could run. |
| TypeScript, Vite, Vitest | Typecheck and production build passed. Vitest 120 passed in 21 files, exit 0. Frontend application and Vitest bytes match the frozen candidate. |
| Chromium against FastAPI and PostgreSQL | Six focused cases passed in 15.7 seconds. All 575 Chromium cases passed in 5.7 minutes, exit 0. The Stage 1 synthetic intake and channel review passed across Sources and Preparation. Disposable databases retained zero test schemas, and the PostgreSQL cluster stopped. |
| Node rehearsal and real synthetic loopback | 14 browser rehearsals and two real loopback delivery tests passed, exit 0. Node reported 6.776 seconds and 10.351 seconds respectively. The loopback service received each reviewed synthetic packet exactly once and returned its receipt. |
| Stage 1 exact-commit hosted CI and Compose job | Pending separately authorized publication. The Windows Docker engine socket was unavailable. Stage 0 Compose passed on the unchanged workflow and Compose files. |

The performance comparison uses the amended FR-46 contract. The pinned command remains the three accepted fast modules. The full Windows command retains `-m 'not postgres' -q -rs --durations=20`. Record actual timing and expected skips, with no assertion or selection removed to pass a gate. [FR-46 amendment](FR-46-PROPOSAL.md).

Primary commands from the frozen checkout:

```powershell
uv lock --offline --check
uv run --offline --locked --no-env-file python -m compileall -q backend/app backend/migrations
uv run --offline --locked --no-env-file alembic -c backend/alembic.ini heads
uv run --offline --locked --no-env-file pytest -q backend/tests/unit/test_compensation_policy.py backend/tests/unit/test_hybrid_matching.py backend/tests/unit/test_recovery_target_isolation.py
uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20
uv run --offline --locked --no-env-file pytest -m postgres -q -rs --tb=short
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test -- --maxWorkers=2 --minWorkers=1
node --test frontend/tests/browser-rehearsal/run.node.mjs
node --test frontend/tests/browser-executor.node.mjs
npm.cmd --prefix frontend run test:e2e -- --workers=1 --project=chromium
```

The first complete Windows run on `6fdd696` failed once, with 1,716 passing. A SQLite fixture created only the older source table, so updating a source review returned 503 when the new permission table was unavailable. The isolated reproduction failed for the same reason. The fix uses the existing full migration fixture and keeps every assertion. The focused rerun passed 20 cases. The first focused Chromium run also found an ambiguous assertion whose locator matched hidden views. The corrected locator identifies the active Preparation region and still requires the expected manual handoff state.

The final full Windows run started with 2,747 MiB available RAM, 100% sampled CPU and 1,071 pages read per second. The earlier failed run took 194.520 seconds wall and started with 8,552 MiB available RAM, 26% sampled CPU and zero pages read per second. The measurements describe different host conditions and different fixture states. They do not establish a causal performance regression. Internal logs, durations and process checks are available in the local archive.

## Security, recovery and adversarial review

- **Contrarian:** The strongest risk is interpreting an evidence tier or possible alias as executable authority. Projection code and dispatch code stay separate. A conflict never merges records. Scoped grant changes stop commits for in-flight revoked responses. The privacy boundary is the absence of applicant payloads in these public requests, together with the existing egress pinning.
- **First principles:** A trusted identity needs exact provider, region, tenant and native identifier plus an authoritative witness. An expiring public read needs its own policy record and a current scoped check. The existing quota remains shared at provider scope. Both are durable. Replaying a disabled read or submitting an external write through public discovery fails against the contract.
- **Expansionist:** The stable workspace and composite verified identity are sound inputs for a later shared ledger. That ledger would still require its own claims, reconciler, historical migration and authorization. Stage 1 proofs do not establish cross-channel exactly-once behavior.
- **Outsider:** A public board and an employer-issued API credential are different capabilities. An ordinary applicant receives manual handoff unless a separately authorized route exists. Site terms, credentials and receipts for future providers require their own verification.
- **Executor:** The next release-control action is exact-candidate hosted CI after owner approval of the local review package. It must run with the configured service images and synthetic fixtures. Stage 2 needs separate authorization.

The largest blind spot is a provider reusing the same authorized native identifier for different live roles. Stage 1 preserves snapshots and flags conflicting scope. A future dispatch decision still needs a fresh posting, exact materials and current review. A related residual risk is ambiguous human submissions performed outside the workspace. Stable identity evidence cannot prove an employer outcome. Roll back a projection with the flag documented in ADR-0047. Use compatible forward repair or already approved encrypted recovery for schema changes. The `0020` deployed application remains outside the Stage 1 runtime and protected from migration.

## Local publication review

The original checkpoints `6d496af`, `c8e5aad`, `0f2ee75` and `fc60fc2` remain intact. Stage 1 work used a separate checkout, test database/schema pair, storage roots and synthetic browser session. The owner database, credentials, Docker volumes, workspace evidence, architecture plan and Fieldwork deployment were outside all test and publication targets. No Stage 1 push, merge, release or deployment was performed.

The local publication review includes the paths below. The implementation checkpoint and follow-up offline fixture fix contain 32 paths. `git diff --check` and an added-line secret/privacy scan passed. The audit records staged blob SHA-256 hashes for all paths and the tested tree. The final evidence commit updates this report, the route inventory, the execution ledger and `docs/memory.md`. It changes documentation only. Run `git diff --name-status e9bb410..HEAD` in the Stage 1 checkout to verify the complete candidate. The review JSON and sanitized run logs remain in the ignored local evidence archive.

```text
backend/app/adapters/source_registry.py
backend/app/api/job_schemas.py
backend/app/api/routes/greenhouse_questions.py
backend/app/api/routes/job_discovery.py
backend/app/api/routes/source_registry.py
backend/app/db/models.py
backend/app/domain/provider_capabilities.py
backend/app/services/job_discovery.py
backend/app/services/job_identity.py
backend/app/services/source_permissions.py
backend/app/services/source_request_budget.py
backend/migrations/versions/0027_source_identity.py
backend/tests/integration/test_postgres_job_discovery.py
backend/tests/integration/test_stage1_identity_migration.py
backend/tests/unit/test_lever_compensation_provenance.py
backend/tests/unit/test_settings_and_sources.py
backend/tests/unit/test_source_dns_boundary.py
backend/tests/unit/test_source_registry_workflow.py
backend/tests/unit/test_stage1_job_identity.py
docs/api-spec.md
docs/codex-execution/STAGE_1_EXECUTION.md
docs/codex-execution/STAGE_1_FINAL_ACCEPTANCE.md
docs/decisions/ADR-0047-source-scope-and-identity.md
docs/memory.md
docs/ROUTE_INVENTORY.md
frontend/src/__tests__/PreparationView.test.tsx
frontend/src/__tests__/SourcesView.test.tsx
frontend/src/api/client.ts
frontend/src/components/PostingChannelDetails.tsx
frontend/src/components/SourceCapabilityList.tsx
frontend/src/types/index.ts
frontend/src/views/PreparationView.tsx
frontend/src/views/SourcesView.tsx
frontend/tests/e2e/tier2_boundaries/19_source_registry_bounds.spec.ts
```
