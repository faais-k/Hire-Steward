# Stage 0 final acceptance

**STAGE 0 — GO.** On December 12, the complete Windows functional suite passed on the same commit as hosted CI and Compose recovery. The owner-approved December 11 FR-46 amendment applies to this decision. This documentation branch records the accepted Stage 0 source. Deployment has a separate approval boundary. [Execution ledger](STAGE_0_STABILIZATION.md#owner-approved-fr-46-amendment--december-11).

## Source and scope

| Item | Verified value |
| --- | --- |
| Verification branch | `codex/stage0-final-verification-2026-12-11` |
| Commit | `fc60fc2bc0d5a336f4f06569b5f125dca11e9aad` |
| Git tree | `1116aa17fbe7f60af228a5ef4a9e88eea33c75d2` |
| Native Windows source fingerprint | `ee1dd6138c68b4ef2a1367819d9eeb97bc0f96d21d01ee74176c8157abd4ac76` |
| Remote | `faais-k/Hire-Steward`, verified with `git ls-remote` |

The protected checkpoint (`6d496af923a8790109c2112a4acf1d4a1700cace`), Stage 0C (`c8e5aad17bc93e0efcea7af980380122e7adbb85`) and Stage 0D (`0f2ee755e388a4e4532cffcf3713ea96432be188`) still resolve at their recorded remote refs. The verification commits were made in an isolated worktree. The primary index stayed empty. Owner databases, credentials, volumes, browser profiles and deployed Fieldwork were outside all test and publication targets. The architecture plan remains in the primary checkout. Initial review (local archive) · Compose follow-up review (local archive).

## Browser failure and remedy

Diagnostic CI reproduced the first SQLite preview failure. Chrome reached the eight-second Playwright deadline at 8.007 s and the Node executor exited 1 before a usable reply. The parent reported the failure after 14.098 s. Subsequent preview launches on the same runner took 0.103–0.118 s. Installed browser and package versions, successful module startup and subsequent launches rule out a generally unavailable binary or dependency. The underlying reason Chrome was slower on that runner was not measured. [Diagnostic CI job](https://github.com/faais-k/Hire-Steward/actions/runs/48840167906/job/150177658960).

The fix grants an 18-second launch window to preview only. Dispatch launch remains eight seconds. The parent protocol deadline, fixed destination, packet hashes, authorization at the POST boundary, process cleanup, receipt verification and no-retry behavior remain intact. In private Ubuntu 24.04, the same integration case failed at 8.030 s on the diagnostic source and passed at 9.451 s Chrome readiness on the repair, using a single 9.25 s delay before the real Chrome process. The green run exercised real loopback delivery and the original receipt and duplicate checks. Red replay (local archive) · Green replay (local archive).

## Performance evidence

| Windows check | Cases | Wall time | Gate |
| --- | --- | --- | --- |
| Prior full measurement 1, source `b8c2089bb71d` | 1,698 passed, 3 expected skips, exit 0 | 310.874 s | Historical timing FAIL |
| Prior full measurement 2, same source | 1,698 passed, 3 expected skips, exit 0 | 283.111 s | Historical timing FAIL |
| Pinned fast selection on `fc60fc2` | 50 passed, 1 expected POSIX-only skip, exit 0 | 3.827 s | PASS |
| Two controlled full timing attempts on `fc60fc2`, under the old policy | Both documented preflight windows rejected before starting pytest | — | NOT RUN |
| Full functional acceptance on `fc60fc2`, under the amended policy | 1,708 passed, 3 expected skips, 125 PostgreSQL deselections, exit 0 | 181.253 s | PASS for functionality. Recorded under the 240 s target in this observation. |

The owner-approved December 11 amendment keeps `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` mandatory for functional verification and retains 240 s as a nonblocking measured target. The pinned fast selection still has a hard 15 s limit. Under the historical timing policy, a preflight on the reference T480s found minimum available memory of 2,253 MiB, peak CPU of 90%, paging up to 32,882 pages/s and disk transfer up to 55,587,231 bytes/s. There was no competing test runner. During the earlier instrumented run, setup took 48.830 s, test calls 254.961 s and collection 2.647 s. Nested spans included 42.731 s for 17 real browser processes, 11.390 s for 18 PDF extraction calls, 11.651 s for 55 key derivations and 5.455 s for 20 Alembic upgrades. These spans overlap pytest phases. The remaining timings do not isolate antivirus or any other user process as the cause. The pre-existing launcher batching and independent SQLite schema copies remain in the candidate. [Approved FR-46 contract](FR-46-PROPOSAL.md) · Profile (local archive) · Reference counters (local archive).

The follow-up preflight reached 2,179 MiB available memory, 40% median CPU, 59% peak CPU and 355 pages/s, and detected another runner at the end. An earlier fast invocation was invalidated by a concurrent update to the Compose probe. Pytest passed those cases, but the wrapper rejected the changing fingerprint, so its 15.130 s time is retained as a diagnostic sample. The frozen fast run had matching fingerprints before and after. Follow-up preflight (local archive) · Invalid sample (local archive) · Frozen fast result (local archive).

## Full Windows functional verification

The first complete invocation accounted for all 1,836 cases, with 1,703 passed, five setup errors, three documented skips and 125 PostgreSQL deselections. It exited 1 after 279.130 s wall. The evidence-portability fixture hit `WinError 3` when the disposable TMP prefix pushed the native rename destination to 261 characters. The harness was shortened and kept the same private storage boundary. The test command, application source and assertions were unchanged. First invocation (local archive) · Run identity (local archive).

All five affected portability cases passed in 6.280 s command wall, exit 0, after shortening the harness path. The full rerun uses the same shorter disposable path strategy. Focused verification (local archive).

The complete rerun ended on December 12 at approximately 00:02 IST. The command was `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` from the isolated Windows candidate worktree. It accounted for 1,836 cases: 1,708 passed, three skipped, 125 deselected by the approved PostgreSQL marker, and zero failures or errors. Pytest reported 175.37 s. Command wall was 181.253 s with exit 0. The two Redis skips were exercised in the exact-commit authenticated Compose job. The remaining skip checks POSIX permissions, which are outside the Windows runner and covered by the hosted Linux suite. The full run used Python 3.12.13, uv 0.11.28, Node 24.14.1, Playwright 1.65.0 and Chrome 159.0.8154.59. Both commit and source fingerprint matched at start and finish. The worktree was clean and the scoped process check found no retained test processes. Complete Windows log (local archive) · Identity, wall time and process inventory (local archive).

The final run started with 9,123 MiB available RAM, 26% sampled CPU and zero pages read per second. The original invocation started with 2,318 MiB, 92% sampled CPU and 143 pages read per second, and also encountered the path-length setup errors. The 181.253 s result is an under-target observation. The runs do not provide a controlled comparison or establish the historical two-run timing gate. The Windows log includes the slowest test and setup phases for later calibration. [Performance backlog](PERFORMANCE_BACKLOG.md).

Cleanup removed the three identified disposable scratch directories after validating that their fixture symlinks stayed inside the corresponding directory. The logs and JSON reports remain in `test-results/`. Scratch cleanup (local archive).

## Hosted verification

| Commit | Run | Observed outcome |
| --- | --- | --- |
| `c8e5aad` | [48811345778](https://github.com/faais-k/Hire-Steward/actions/runs/48811345778) | 1,805 passed, 1 failed, 20 skipped. Inventory portability fixed. Browser preview failure persisted. |
| `0f2ee75` | [48840167906](https://github.com/faais-k/Hire-Steward/actions/runs/48840167906) | 1,815 passed, 1 failed, 20 skipped. Chrome launch timeout captured. Dependent browser/frontend steps skipped. |
| `0bf8cb2` | [48842251059](https://github.com/faais-k/Hire-Steward/actions/runs/48842251059) | Backend, frontend, rehearsal, loopback and all 574 Chromium cases passed. Compose startup passed but Compose 2.38.2 rejected `start --wait`, so the overall run failed. |
| `fc60fc2` | [48842890174](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174) | Both required jobs and every recorded step passed. |

The final remote ref, workflow head and both runner checkouts all reported `fc60fc2bc0d5a336f4f06569b5f125dca11e9aad`. The Ubuntu 24.04.5 backend job used Chrome 158.0.8127.88, Playwright 1.65.0, Node 22.23.5 and PostgreSQL 17.11 with matching `pg_dump` and `pg_restore`. Its first SQLite preview launched Chrome in 5.639 s and returned successfully in 8.745 s. Four recorded later launches took 0.139–0.160 s. This is the second full hosted backend run in which the first preview succeeded after the change. [Final backend job](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174/job/150187339647) · Final run metadata and every step (local archive).

| Required hosted check | Command or execution | Counts, exit and duration |
| --- | --- | --- |
| Setup and input integrity | Checkout identity, pinned setup, `uv lock --check`, `uv sync --locked`, compile, matching PostgreSQL tools, `npm ci --prefix frontend`, safe browser prerequisites | All ten preparation steps and job setup succeeded |
| Backend, PostgreSQL and Chroma | `uv run --locked pytest -q` on disposable PostgreSQL and Redis services | 1,836 collected, 1,816 passed, 20 skipped, 0 failed, exit 0. Pytest 234.65 s, hosted step 243 s. |
| Frontend, types and build | `npm test` and `npm run build` from `frontend` | 21 files, 118 passed, exit 0. Vitest 12.70 s, frontend step 19 s. Build ran TypeScript and Vite, with Vite reporting 1.23 s. |
| Browser rehearsal | `node --test frontend/tests/browser-rehearsal/run.node.mjs` | 14 passed, 0 skipped, exit 0 in 5.031 s |
| Real synthetic loopback | `node --test frontend/tests/browser-executor.node.mjs` | 2 passed, 0 skipped, exit 0 in 7.315 s |
| Chromium | `npm run test:e2e --prefix frontend -- --project=chromium`, separate `jobpilot_e2e` database | 574 passed, 0 failures or skips, exit 0. Playwright 2.4 min, hosted step 147 s. |
| Authenticated Compose recovery | `uv run --locked --no-env-file python -m backend.tests.compose_recovery_probe` | Real restart with retained database and queue effects, all 7 required cases passed, exit 0. Pytest 3.95 s, hosted step 45 s. |
| Shutdown and cleanup | Hosted runner post steps and isolated Compose shutdown | All succeeded. No service, job or critical journey skipped at the workflow level. |

The backend suite includes the real PostgreSQL encrypted-backup recovery, historical migration and schema checks, Chroma rebuild, mounted API contracts, authorization, replay and worker cases. The aggregate log reports individual pytest skips as a count because the locked workflow uses `-q`. The dedicated Compose suite verifies all seven Redis cases executed and its JUnit guard rejects any missing or skipped case. [Backend log](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174/job/150187339647) · [Compose log](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174/job/150187338913).

The follow-up restarts each exact existing container with `compose up -d --no-deps --no-recreate --pull never --wait --wait-timeout 60` and checks its ID. The independent job uses the checked-in Compose configuration on a GitHub-hosted VM with generated synthetic credentials, a randomized project, validated loopback ports and project-labeled volumes. The probes exercise AOF recovery of the same pending Redis delivery, canonical worker fallback and reconnection, cache invalidation, PostgreSQL restart and exactly two durable task effects. It runs all seven existing real Redis cases, including the five PostgreSQL cases. The Windows engine socket was unavailable and Ubuntu WSL had no Docker daemon, so this path is the Compose runtime target. [Compose job with the observed CLI mismatch](https://github.com/faais-k/Hire-Steward/actions/runs/48842251059/job/150185113471).

The exact-candidate Compose job passed on Docker Compose 2.38.2, including invalid PostgreSQL and Redis credential rejection, AOF recovery with the original client's pending Stream entry, canonical fallback, authenticated task delivery after reconnect, PostgreSQL restart with both task results and their two audit effects, and 7 Redis tests in 3.95 s with exit 0. It removed the disposable containers and network. The project volumes belonged only to the hosted VM and were left to its disposal. PostgreSQL 17.11 came from registry digest `sha256:665dc7b37ac52a17e298511414c21d23ffa4e6a6ef6225b3e5d59c7afb35e994`. Redis 7.4.12 came from `sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe`. [Passing Compose job](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174/job/150187338913).

## Changes and preservation

- `.github/workflows/ci.yml` records runner checkout identity and adds the independent Compose job. The existing frontend, rehearsal, loopback and Chromium checks can report when their prerequisites pass even if the backend step fails. A backend failure still fails the workflow.
- `frontend/server/browser-executor.mjs` adjusts only read-only preview startup. The diagnostic collector passes allowlisted timing and error categories. Raw process output remains confined to the transient test process.
- `backend/tests/compose_recovery_probe.py` verifies authenticated Compose startup, persistence, restart, worker behavior and test-resource ownership. It refuses execution outside a disposable GitHub-hosted Linux runner, and takes no owner inputs.

The three reviewed candidate files contain no new sensitive pattern matches. The original required checks and established submission safeguards were preserved. CI publication did not include the architecture plan, test reports, `.env`, candidate files or generated runtime storage.

The cumulative 16-file diff from `6d496af` also includes the five Stage 0D diagnostics files and the previously reviewed inventory, SQLite setup and Windows launcher fixture tests. `.github/workflows/ci.yml`, `frontend/server/browser-executor.mjs` and the Lever workflow test appear in more than one phase. The remaining tests are listed below. [Stage 0B change ledger](STAGE_0_STABILIZATION.md#stage-0b-continuation) · [Stage 0D change ledger](STAGE_0_STABILIZATION.md#stage-0d-hosted-browser-diagnosis).

- `backend/app/services/browser_dispatch.py` and `backend/tests/unit/test_browser_executor_diagnostics.py`
- `backend/tests/integration/test_lever_dispatch_workflow.py`, `test_data_portability_complete.py` and `test_twelve_journeys_end_to_end.py`
- `backend/tests/unit/test_adversarial_m2.py`, `test_answer_bank_consent_remediation.py`, `test_application_preparation.py`, `test_data_portability.py`, `test_evidence_inventory.py`, `test_operational_hardening.py`, `test_preparation_and_simulation.py` and `test_submission_plan_and_dry_run.py`

The frozen Windows diagnostic run passed all 11 tests in `test_browser_executor_diagnostics.py` and `test_browser_process.py`, including the process-tree cleanup check, in 12.276 s command wall with exit 0. The locked Win64 environment was installed from the offline cache in the isolated worktree. Native diagnostic and cleanup run (local archive).

Local `uv lock --offline --check`, `uv run --offline --locked --no-env-file python -m compileall -q backend/app backend/migrations backend/tests/compose_recovery_probe.py` and `uv run --offline --locked --no-env-file alembic -c backend/alembic.ini heads` passed. Alembic reported the single `0026_browser_dispatches` head. These checks did not open a database. Dependency and migration checks (local archive).

## Adversarial acceptance review

| Perspective | Finding |
| --- | --- |
| Contrarian | The 18-second preview allowance addresses the proven startup deadline failure. A successful hosted run with a sub-eight-second first launch alone would leave the original condition untested. The controlled red/green run covers that gap using real Chrome and the employer fixture. |
| First principles | The acceptance case requires an employer POST with both approved PDFs, an authentic loopback receipt, a persisted dispatch and Pipeline transition, and a second attempt that cannot send again. The timeout change does not alter those assertions. |
| Expansionist | The change leaves the existing delivery claims, exact packet review and provider limits available for the planned architecture. Stage 1 remains outside the verification branch. |
| Outsider | Profile the complete suite on the approved laptop. Contention limits attribution. Treat wall time as a performance observation under the amended contract. |
| Executor | Require the unchanged full Windows selection to pass on the final commit. Use preflight-qualified repeats for the performance baseline. |

The strongest evidence is the direct hosted timeout diagnosis paired with the isolated failing and passing runs against the same real browser workflow. The main blind spot is what extended the original hosted Chrome cold start. Sustained startup stalls beyond the finite allowance can still fail closed. Hosted Compose success verifies the checked-in service configuration and recovery on Ubuntu. Docker Desktop on the Windows host remains unavailable. Neither a synthetic receipt nor this branch publication establishes live employer support or deployment readiness.

## Final gate matrix

| Gate | Result | Evidence |
| --- | --- | --- |
| Linux inventory | PASS | Final Linux backend suite passed after the portable fixture correction. Production exclusions, invalid selection and link protections remained covered. |
| Browser diagnostic and timeout remedy | PASS | Hosted launch-stage timeout, controlled red/green replay and two passing post-fix hosted backend jobs. The cause of the underlying Chrome slowdown is unverified. |
| Hosted browser execution | PASS | SQLite and PostgreSQL preview and worker cases passed on `fc60fc2`. |
| Complete backend CI | PASS | 1,816 passed, 20 skips, exit 0. |
| Frontend CI | PASS | 118 Vitest tests and the production build. |
| Browser rehearsal | PASS | 14 tests. |
| Real synthetic loopback | PASS | 2 Node cases plus the employer-side POST and receipt assertions in the backend suite. |
| Chromium E2E | PASS | 574 cases. |
| Windows FR-46 fast | PASS | 3.827 s, exit 0, frozen native fingerprint. |
| Windows FR-46 full functionality | PASS | 1,708 passed, 3 justified skips, 125 approved PostgreSQL deselections, exit 0, 181.253 s wall. |
| Windows FR-46 performance target | Nonblocking | The functional run took 181.253 s against the 240 s target. Historical timing failures are retained. A comparable baseline and regression trigger are pending calibration. |
| Redis 7 authentication | PASS | Actual Compose Redis 7.4.12 accepted authorized access and rejected missing and incorrect credentials. |
| Redis AOF recovery | PASS | The existing client recovered the original pending delivery after container restart. |
| PostgreSQL integration | PASS | PostgreSQL 17.11 integration, encrypted recovery tests and real Compose persistence verified. |
| Docker Compose lifecycle | PASS | The configured PostgreSQL and Redis images started, retained data through controlled restart, reconnected, and shut down on the isolated hosted Linux VM. |
| Git and source integrity | PASS | Verified inspected tree, clean candidate worktree, preserved remote refs and exact successful runner SHA. |
| Owner-data preservation | PASS | Positive isolation checks on disposable databases, Compose resources and worktrees. No owner database, secret or storage was targeted. |

**Remaining performance work.** Calibrate the repeatable baseline and investigate repeatable regressions using the documented reference protocol. [Performance backlog](PERFORMANCE_BACKLOG.md).

## Documentation manifest for owner review

- `docs/PRODUCT_REQUIREMENTS_MASTER.md`
- `docs/testing-evaluation.md`
- `docs/decisions/ADR-0046-fr-46-windows-release-and-performance.md`
- `docs/codex-execution/FR-46-PROPOSAL.md`
- `docs/codex-execution/PERFORMANCE_BACKLOG.md`
- `docs/codex-execution/STAGE_0_FINAL_ACCEPTANCE.md`
- `docs/codex-execution/STAGE_0_STABILIZATION.md`
- `docs/codex-execution/STATUS.md`
- `docs/codex-execution/EVIDENCE.md`
- `docs/codex-execution/BLOCKERS.md`
- `docs/memory.md`

The local verification harness and result files live under ignored `test-results/`. The published source candidate and its linked worktree are preserved. This amendment is a documentation-only review package.
