# Candidate-first application channels — continuation acceptance

**Date:** 2026-12-13
**Verdict:** **NOT READY — SPECIFIC FUNCTIONAL GAPS** for daily real-world automatic application. Candidate-controlled official-site handoff remains available.
**Branch / HEAD:** `codex/real-world-primary` / `7130dfeefe08f8cb8ebe35eb227a492ca8ee1e19`
**Latest source fingerprint:** `2d77e981571b918d35dba7938933a193fb757858971d423dcac45193ef13920b` (725 runtime, test and build paths; excludes documentation). Manifest: `test-results/autonomy-source.sha256`.
**Git state:** the reviewed 119-path candidate is committed and pushed to `origin/codex/real-world-primary`. Remaining untracked owner files and the private architecture plan were excluded. No external application or email action occurred.

## Preservation

The pre-change working-tree snapshot is `test-results/candidate-execution-checkpoint-20261213-182300/`. Its recorded status, HEAD, worktree inventory, and SHA-256 file manifest remain present. The 116 copied source/document files were hash-checked during this continuation. No database migration was added; the inspected Alembic head is `0035_greenhouse_question_reviews`. No owner database, evidence store, Fieldwork installation, private credential, or personal browser profile was intentionally changed. Candidate Chrome experiments used uniquely named ignored test profiles; the exact test Chrome process was closed and its CDP port was observed closed. No external job page, mailbox, or application destination was accessed.

## What changed in this continuation

1. Candidate extension review now requires an explicit disclosure confirmation in the backend request. Missing or false confirmation is rejected; the audit event records only released field names and non-PII scope metadata.
2. Candidate extension pairing and its UI now use the Manual workspace's actual default origin, `http://127.0.0.1:8797/` (the Controlled test workspace remains on 8796).
3. Rebuilt the unpacked extension package after the origin update. A command-line Chrome extension-load attempt did not register an extension worker, so actual installation through `chrome://extensions` remains unverified.

These changes do not authorize a submission, provide a general ATS adapter, or add a standing authorization UI.

## December 14 recovery delta — dynamic workbench origin

The earlier pairing path hardcoded the default Manual and Controlled ports, so a valid launcher configured with `-Port 18797` could not pair. Pairing now derives the origin from the active tab when the user opens the extension popup, accepts only HTTP `127.0.0.1` workbench URLs on configured nonprivileged ports, and binds the one-time nonce to that exact origin. The worker rejects another local port, a remote destination, a subframe, invalid path/query, expired nonce, or origin mismatch. The workbench accepts loopback origins using the same port range and still relies on the backend same-origin guard. This fixes custom-port pairing without broadening destination permissions or adding external host access.

Changed since `test-results/candidate-origin-checkpoint-20261214/`:

```text
extension/worker.js
extension/popup.js
frontend/src/components/ControlledExtensionHandoff.tsx
frontend/tests/chrome-contact.node.mjs
docs/codex-execution/OWNER_MANUAL_E2E_PLAYBOOK.md
docs/codex-execution/CANDIDATE_FIRST_CHANNEL_ACCEPTANCE.md
docs/memory.md
```

Focused Node/Playwright extension contracts: **4 passed**, including custom port `18797`, rejection of the old `8797` origin when not paired, non-loopback rejection, one-use pairing, form drift, and no network POST. TypeScript passed. Frontend production build passed (71 modules). The unpacked extension rebuilt and its six files matched the source. No actual Chrome extension UI installation was completed; no external site was visited.

## Channel acceptance

| Channel | Status | Observed behavior and limit |
|---|---|---|
| Managed browser | `IMPLEMENTED_BUT_NOT_LIVE_VERIFIED` | The actual Playwright executor and local synthetic employer path remain tested. Candidate external execution is constrained to an operator-configured, exact, expiring `hosted-static-v1` form contract; it is a fixed HTML contract, not general Greenhouse/Lever/Ashby support. Campaign inspection is read-only. No live employer form was authorized or exercised. |
| Chrome extension | `IMPLEMENTED_BUT_NOT_LIVE_VERIFIED` | The candidate-assisted contract is limited to an exact permitted Lever application URL and name/email fields. It checks the form identity/fingerprint, binds pairing to the current exact loopback workbench origin (including configured ports), previews before filling, and does not attach documents or submit. Attachments and final submission remain user actions. JS contract tests pass; package installation in Chrome's extension UI was not verified. |
| Gmail drafts | `IMPLEMENTED_BUT_NOT_LIVE_VERIFIED` | Existing draft logic and UI/contract regressions passed. No Gmail OAuth session or mailbox was accessed, no hosted draft was created, and live attachment integrity/provider ID recovery was not exercised. Candidate Manual mode keeps credentialed sends disabled. |
| Campaign | `IMPLEMENTED_BUT_NOT_LIVE_VERIFIED` | Durable campaign work can queue read-only form inspection after exact packet review. It does not autonomously submit through managed browser or Chrome and has no unified standing grant across these channels. |

The channel router displays a reasoned candidate route and will use manual handoff when the exact channel contract is unavailable. A matching score or model tool request does not grant external permission. Exact packet review, source identity, consent and current policy checks remain in the route. The consent API correction specifically prevents a same-origin caller from retrieving reviewed contact fields through the Chrome path without the explicit confirmation.

## Verification recorded for this candidate

All checks below ran locally against the uncommitted candidate. They are focused checks, not a full regression or hosted CI claim.

| Command / check | Result |
|---|---|
| `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q backend/tests/integration/test_lever_dispatch_workflow.py` | 41 passed, 47 deselected; run preceded the final consent delta. |
| Focused `test_candidate_first_routes_require_witness` | 1 passed; verifies missing/false consent denial and true confirmation acceptance. |
| Focused `test_campaign_form_inspection_is_durable_and_cannot_submit` | 1 passed; read-only durable inspection contract. |
| Backend Gmail, campaign, preparation and API contract modules | 166 passed, 1 deselected. |
| `node --test --test-concurrency=1 tests/browser-executor.node.mjs tests/chrome-contact.node.mjs` | 4 passed. This includes the isolated local synthetic receiver and extension script contract; not live employer compatibility. |
| `npm run typecheck` | Passed. |
| `npm test` | 24 test files, 125 tests passed. |
| `npm run build` | Passed; Vite built 71 modules. |
| Python `compileall` for `backend/app backend/migrations` | Passed. |
| `uv lock --check` | Passed. |
| Alembic head inspection | `0035_greenhouse_question_reviews`. No migration was applied. |
| `node scripts/build-extension.mjs` | Passed; unpacked package rebuilt. |
| `git diff --check` | Passed; line-ending warnings only. |

The hidden Chrome command-line load did not produce an extension target or service worker. Its exact disposable process was closed. This does not establish successful manual extension installation. Full Python regression, PostgreSQL, Redis, hosted CI, Gmail OAuth and external form tests were not run on this candidate.

## Exact continuation file delta

The following 37 application, test, guide and build files were changed since the continuation checkpoint; this report and the appended memory entry bring the continuation delta to 39 paths. Earlier uncommitted candidate work remains preserved and is not represented as newly changed here.

```text
backend/app/adapters/candidate_handoff.py
backend/app/api/routes/application_tracking.py
backend/app/api/routes/browser_dispatch.py
backend/app/api/routes/local_campaign.py
backend/app/services/application_form_permissions.py
backend/app/services/application_router.py
backend/app/services/background_worker.py
backend/app/services/browser_dispatch.py
backend/app/services/gmail_dispatch.py
backend/app/services/job_discovery.py
backend/app/services/local_campaign.py
backend/app/services/simulation_service.py
backend/app/services/standing_lever.py
backend/manual_e2e/__main__.py
backend/tests/integration/test_lever_dispatch_workflow.py
docs/codex-execution/CANDIDATE_INTELLIGENCE_ACCEPTANCE.md
docs/codex-execution/LIVE_AUTONOMY_ACCEPTANCE.md
docs/codex-execution/LIVE_PRODUCT_ACCEPTANCE.md
docs/codex-execution/OWNER_MANUAL_E2E_PLAYBOOK.md
docs/codex-execution/STANDING_AUTONOMY_ACCEPTANCE.md
extension/lever-contact.js
extension/manifest.json
extension/popup.html
extension/popup.js
extension/worker.js
frontend/server/browser-executor.mjs
frontend/src/api/client.ts
frontend/src/components/ApplicationChannel.tsx
frontend/src/components/BrowserApplicationPanel.tsx
frontend/src/components/ControlledExtensionHandoff.tsx
frontend/src/components/GmailDraftPanel.tsx
frontend/src/components/ManualHandoffModal.tsx
frontend/src/types/index.ts
frontend/src/views/AutopilotView.tsx
frontend/tests/chrome-contact.node.mjs
scripts/build-extension.mjs
start-manual-e2e.ps1
```

Additionally created this acceptance report and appended the corresponding milestone note to `docs/memory.md`. `extension/dist/` is an ignored generated build output, not a tracked publication candidate. No files were staged or committed.

## Blockers and next use

Daily autonomous real applications are not ready because (1) there is no authorized, live employer form contract tested here; (2) managed browser is limited to a fixed static form; (3) the extension only fills two contact fields and cannot attach or submit; (4) browser form permission is operator-supplied short-lived environment configuration, not a user-facing durable grant; (5) campaign browser work is read-only; and (6) Gmail OAuth and a real draft remain unverified. These are functional and external-authorization gaps, not passing gates.

Normal isolated candidate workspace launch (from the primary checkout; not executed during this acceptance):

```powershell
./start-manual-e2e.ps1 -Mode Manual -Workspace owner-candidate-primary
```

For first use, open `http://127.0.0.1:8797/`, verify candidate profile facts and resume evidence, set accurate job preferences, enable only reviewed public job boards, find a real posting, inspect its provenance and match blockers, prepare and review the exact packet, then use the official employer page for candidate-controlled completion. The extension can assist only on an exactly permitted Lever form and only with name/email; select documents and submit yourself. Record the actual outcome in Applications as candidate attestation when appropriate. Gmail drafting requires the separately configured OAuth client and owner approval before mailbox access. Do not interpret a draft, filled field, click, or local synthetic receipt as employer confirmation.

**No full live acceptance claim:** no real employer application, Gmail operation, paid inference, or hosted CI run occurred. No commit or push occurred.

## Final recovery verification — December 14, 2026

This addendum supersedes the earlier verification summary where the tree has since changed. The candidate remains uncommitted on `codex/real-world-primary` at `ec21563a334e4c6d949f5361045a55a3ca61c52b`. The latest runtime/test source fingerprint is `bda5b63efd5cfc212b7ef8063298c9d8dbb2274d546c465c226d03fca928d231` over 726 included files; the hash is recorded at `test-results/candidate-first-channel-source.sha256`. The actual Alembic head is `0036_unicode_job_lexemes`.

### Defect found and corrected

The disposable PostgreSQL 18 integration run exposed one real defect under a `C` locale: the job-lexeme function stripped the Unicode `ß` in `Straße`, causing a case-insensitive employer search to miss the stored employer. The forward-only `0036_unicode_job_lexemes` migration now delegates tokenization to PostgreSQL's `simple` text-search configuration after lowercasing, and rebuilds both function-backed indexes. Downgrade restores the prior function and rebuilds those indexes. The exact `STRAßE` regression case passed after upgrade; the full PostgreSQL suite then passed. No historical migration was rewritten, and no owner database was migrated.

### Final local checks

| Check | Result |
|---|---|
| Full offline Windows Python selection: `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` | **1,792 passed, 3 skipped, 151 PostgreSQL tests deselected, 0 failures; 239.68 seconds.** Skips are the two real-Redis cases without `JOBPILOT_TEST_REDIS_URL` and one POSIX permission-bit test. |
| Full PostgreSQL selection: `uv run --offline --locked --no-env-file pytest -m postgres -q -rs --durations=20` | **143 passed, 8 skipped, 1,795 non-PostgreSQL tests deselected, 0 failures; 888.15 seconds.** The skips require Redis or independent native PostgreSQL connection/schema support unavailable to this run. |
| PostgreSQL Unicode search regression | **Passed** on the isolated PostgreSQL 18 cluster after migration 0036. |
| Full Chromium run before correcting a stale UI assertion | **576 passed, 1 failed.** The failure expected internal enum `OFFLINE_MOCK`, while the UI intentionally displays “Deterministic local drafting.” |
| Affected Chromium spec after aligning the assertion with the candidate-facing label | **6 passed.** This verifies the corrected dashboard assertion and its five surrounding AI/budget cases. The entire Chromium suite was not rerun after this test-only correction, so the full Chromium gate is not represented as a post-correction pass. |
| Vitest | **24 files, 125 tests passed.** |
| TypeScript check and production build | **Passed; Vite built 71 modules.** |
| Browser-executor and Chrome-assistance Node contracts | **6 passed**, including local synthetic receipt, multi-step synthetic flow, custom-port pairing, origin rejection, and disclosure/form-drift checks. |
| Unpacked extension build | **Passed; all six generated files hash-match their inputs.** |
| Python compilation, `uv lock --check`, Alembic graph | **Passed; head is `0036_unicode_job_lexemes`.** |

One unprivileged attempt to repeat the offline suite failed because Windows denied access to an isolated `%TEMP%` test directory (`WinError 5`); the suite passed when rerun with permission to use its disposable temp area. A similarly sandbox-restricted frontend invocation failed to spawn esbuild; the authorized local Vitest and production build completed successfully after allowing the local subprocess. These were execution-environment restrictions, not test failures in the accepted run.

### Remaining gates and verdict

The acceptance candidate is **not ready for daily autonomous real-world applications**. Managed browser support remains an operator-configured static form contract, not a live employer adapter. The extension remains limited to the explicitly supported contact-field form contract; document attachment and final submission are manual, and installation through Chrome's extension UI is unverified. Browser permission is not yet a candidate-facing durable grant UI. Campaign browser inspection is read-only and does not autonomously submit. Gmail code/contracts are locally tested, but no OAuth mailbox was accessed and no hosted draft was created. No permitted real employer form was inspected or submitted. Redis recovery remains unverified because Docker Desktop's Linux engine was unavailable and WSL enumeration returned access denied; Redis-dependent tests remain honestly skipped. No hosted CI run, paid inference, mailbox action, external page access, or employer-facing action occurred.

No commit, push, merge, release, or deployment occurred. The checkpoints and pre-change file hashes remain preserved. The most direct next work is to finish the candidate-facing permission and per-job intervention workflows, then verify Chrome installation and form assistance against an explicitly permitted employer test destination; Gmail live acceptance separately requires owner-approved OAuth and a test mailbox. Until then, use manual handoff and do not interpret the synthetic employer receipt as a real application.

## Candidate-first channel continuation — December 14, 2026

This continuation supersedes the earlier extension-installation and Chrome-assistance statements where they conflict. It records a local Chrome UI installation and the latest source/test results. It does not claim external employer compatibility.

### Chrome extension installation and behavior

The unpacked extension was installed and enabled through Chrome's `chrome://extensions` UI in the explicitly isolated profile `test-results/chrome-extension-ui-dc24e6a97aca429896d9c420c8cc8ab6` (Chrome 159.0.8154.59). The displayed extension was Hire-Steward Assistant 0.2.0, ID `pcpfoodbdliofifmjekaejalffmhmomo`. The owner profile was not used. This verifies local package loading only; no employer page was opened.

The exact Lever apply-page helper was corrected to derive labels without contaminating them with select option text and to distinguish an unselected control's default value from a user-entered value. It inspects the form, proposes approved exact-label answers, rejects sensitive disclosure, identifies unanswered required/file fields, and detects schema/value drift. It does not navigate, upload, submit, or persist unknown fields as Needs Action. Resume and cover-letter selection remains a candidate action.

### Latest focused and regression evidence

These checks ran against the current local source tree at `ec21563a334e4c6d949f5361045a55a3ca61c52b` plus candidate changes. The source fingerprint was computed over the sorted SHA-256 manifest for tracked and non-ignored files under `backend`, `frontend`, `extension`, plus `scripts/build-extension.mjs`, `pyproject.toml`, `uv.lock`, and `start-manual-e2e.ps1`; documentation is excluded. The manifest has 725 paths and SHA-256 `2d77e981571b918d35dba7938933a193fb757858971d423dcac45193ef13920b`. It is not a commit SHA; the subsequent commit tree is the final source identity.

| Check | Result |
|---|---|
| `node.exe --test --test-concurrency=1 tests/browser-executor.node.mjs tests/chrome-contact.node.mjs` from `frontend/` | **6 passed, 0 failed.** Includes synthetic browser protocol and extension DOM-contract cases; not a real employer test. |
| `uv run --offline --locked --no-env-file pytest backend/tests/integration/test_lever_dispatch_workflow.py -k 'chrome_assistance_releases or candidate_first_routes' -q` | **2 passed, 1 PostgreSQL parameter skipped** without the test database URL. |
| Focused PostgreSQL candidate route test with isolated `jobpilot_test` on loopback port 55768 | **1 passed, 88 deselected.** |
| `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` | **1,793 passed, 3 skipped, 151 PostgreSQL deselected, 0 failed; 229.92 seconds.** Skips: 2 Redis integration tests without `JOBPILOT_TEST_REDIS_URL`, 1 POSIX-only permission test. |
| `npm run typecheck` | Passed. |
| `npm test -- --run` | **24 test files, 125 tests passed.** |
| `npm run build` | Passed; Vite built 71 modules. |
| Full `npm run test:e2e` using the disposable PostgreSQL E2E database on loopback port 55768 | **577 passed, 0 failed.** Migrations through `0036_unicode_job_lexemes`. |
| `node.exe scripts/build-extension.mjs` | Passed; unpacked extension built. |
| Python compile, `uv lock --check`, `git diff --check` | Passed. `git diff --check` emitted line-ending normalization warnings only. |

The isolated PostgreSQL cluster was stopped cleanly after verification. No owner database was used or changed. Redis was not run because no safe Redis test endpoint was available. The full PostgreSQL pytest matrix was not rerun after the latest local extension changes; only the focused PostgreSQL case above was run.

### Channel acceptance matrix

| Journey | Implemented behavior | Automated evidence | External/live evidence | Status |
|---|---|---|---|---|
| Chrome assistance | Exact Lever apply URL inspection, current form preview, safe candidate-invoked text/control filling, approved-answer filtering, drift detection, manual attachment and final action | Node DOM-contract tests; extension build; Chrome UI install in isolated profile | No permitted employer form was opened; no external data disclosed | **IMPLEMENTED_BUT_NOT_LIVE_VERIFIED** |
| Managed browser | Existing `hosted-static-v1` synthetic browser flow; durable backend authorization and packet checks remain in place | Browser Node tests and full Chromium suite | No real employer adapter or authorized hosted form tested | **SIMULATED_ONLY** for form compatibility |
| Gmail | OAuth and Gmail-hosted draft implementation/contracts remain wired for reviewed packet and Needs Action | Gmail contract/unit/Vitest coverage in local regression results | No mailbox OAuth, hosted draft, or recipient was authorized/accessed | **BLOCKED_BY_CREDENTIALS_OR_EXTERNAL_POLICY** for live operation |
| Auto Apply | Existing durable campaign, matching, packet preparation and channel-selection code remains available; this continuation adds candidate Chrome preview/disclosure | Full offline Python, Vitest, and Chromium regressions above | Campaign did not perform external submission; browser action still requires operator environment permission and exact-packet gates | **IMPLEMENTED_BUT_NOT_LIVE_VERIFIED**; unattended external application is not ready |

### Remaining user-flow gaps

1. The extension supports only the exact Lever apply URL contract, not a verified live employer family. No Greenhouse/Ashby or generic employer compatibility is claimed.
2. Unknown questions are displayed as unresolved by the extension but are not yet durably written into the shared Needs Action queue from that path.
3. Extension attachment is a manual file-selection handoff; the extension does not claim upload completion.
4. The managed Playwright executor remains limited to `hosted-static-v1`, a controlled static form. A reusable runtime employer adapter, multi-step upload flow, and hosted compatibility are not implemented.
5. Candidate-facing persistent browser permissions are not complete. The backend still requires exact operator environment permission configuration; extension disclosure requires candidate confirmation but does not grant submission authority.
6. The campaign does not automatically submit through managed browser or extension. It must continue to use safe handoff/Needs Action.
7. Gmail live acceptance needs an owner-approved OAuth client, a designated test mailbox and recipient, and explicit authorization to create one draft with the reviewed resume/cover letter. Sending remains disabled.
8. Redis recovery remains not run in this environment.

**Verdict: NOT READY — SPECIFIC FUNCTIONAL GAPS.** Chrome packaging and isolated-profile installation are verified. Genuine employer form compatibility, managed-browser external integration, Gmail-hosted draft, durable unresolved-question resume, and campaign-to-authorized-submission journeys are not demonstrated. Do not use this candidate for unattended applications; use official-site manual completion and record candidate attestation accurately.

No external job site was opened, no employer application was submitted, no email was drafted or sent, and no paid inference occurred.

## Publication and hosted CI — December 14, 2026

The reviewed implementation checkpoint was committed locally and pushed normally (no force push) to the feature branch:

| Identity | Value |
|---|---|
| Branch | `codex/real-world-primary` |
| Local and remote commit | `7130dfeefe08f8cb8ebe35eb227a492ca8ee1e19` |
| Git tree | `af7eecad3fe2ceb3a6aeb5a28bb29e733815afa1` |
| Runtime/test source fingerprint | `2d77e981571b918d35dba7938933a193fb757858971d423dcac45193ef13920b` (725-path SHA-256 manifest; documentation excluded) |
| Hosted Actions run | [49213650707](https://github.com/faais-k/Hire-Steward/actions/runs/49213650707) |
| Hosted run result | **SUCCESS**; both jobs checked out the exact commit above |

The `compose-recovery` job passed its authenticated Docker Compose recovery step. The `backend` job passed runner checkout identity, locked Python and frontend setup, compilation, unit/SQLite/PostgreSQL tests, offline browser rehearsal, real loopback receiver delivery, and separate-database browser journeys. Every reported workflow step completed successfully. The GitHub REST job-log download returned HTTP 403 (`Must have admin rights to Repository`), and the run published no downloadable artifacts; therefore hosted per-suite test counts could not be independently read from logs. The local counts in the preceding table remain the available count evidence and are not substituted for hosted counts.

The remote ref was read through the GitHub API and matched `7130dfeefe08f8cb8ebe35eb227a492ca8ee1e19`; the local branch tracks the remote with no ahead/behind commits. This successful hosted run verifies CI regression only. It does not change the real-employer, Gmail, durable browser-permission, or autonomous external-submission blockers above.

## December 17 managed screening checkpoint

The managed executor accepts the opt-in `hosted-screening-v1` contract on an exact operator-approved, witnessed application destination. The adapter supports the existing two-step HTML flow and exact-label screening fields named `question_*` for text, telephone, date, number, textarea and single-select controls. It accepts only bounded non-sensitive answers already frozen with current reusable consent in the reviewed packet. The preview shows the exact released answer alongside its field. Unknown, changed or invalid answers require candidate action. A successful reinspection clears the intervention for that approved packet. The existing submission ledger and final write permit still govern all sends.

The candidate can find the interruption in Applications under Needs Action. Reinspect through Handoff after obtaining the answer and approving a new packet, or complete the official form manually. This is a bounded HTML contract for a cooperating destination. A real hosted employer form and real submission remain unverified. Chrome assistance can now be recommended when a packet has approved screening answers and the exact Chrome permission applies.

Six Node browser and extension contracts, three focused native PostgreSQL cases, 125 Vitest tests, TypeScript and the frontend production build passed locally. The controlled loopback receiver verified both reviewed PDF byte streams and the screening values. The unknown answer, changed question and invalid required input cases produced zero POSTs. Lock validation and compilation passed. The Alembic head remains `0036_unicode_job_lexemes`. The full Windows selection was still running at this checkpoint.

## December 17 Chrome progress checkpoint

The managed browser checkpoint `53693cfaf1861840f75b6743706dc1975d8849dc` passed the full Windows offline selection with 1,794 passes, three documented skips and 152 PostgreSQL deselections. [Hosted run](https://github.com/faais-k/Hire-Steward/actions/runs/50107373388)

The candidate can inspect or fill the exact paired Lever form, return to the open Hire-Steward Handoff and select **Save form progress**. The report moves only a bounded reason code from the workbench-bound extension session. The backend checks the current packet, duplicate hold and Chrome permission again before recording Needs Action. Finish the required fields and attach the reviewed PDFs manually, then record the outcome only after submitting personally. A disconnected or expired extension session requires a fresh pairing.

The rebuilt package reloaded successfully in the existing isolated Chrome profile through the Extensions screen. Chrome rendered the extension page and its Disconnect control returned confirmation from the installed worker. Four Node contracts, the package build, TypeScript, and 14 handoff and tracker Vitest cases passed. A real employer tab and its contents remain outside this check.

## December 17 Gmail recovery checkpoint

Gmail draft creation now checks token freshness before reserving the attempt. An explicit Google `invalid_grant` on the draft refresh flow survives restart as a reconnect prompt. A fresh grant rotates the connection identity. Draft checks persist the last presence result against the exact attempt and keep the duplicate hold when the ID disappears. The candidate can reconcile from Gmail Sent and record their own confirmation. The draft integration does not send email.

Local verification passed 94 Gmail and mounted API tests, 12 frontend tests and TypeScript. The provider transport was synthetic and checked OAuth state, the refresh failure and reconnection, both attachment hashes, and a missing draft that kept its duplicate hold.

Live acceptance still needs one approved OAuth Desktop client, one named test mailbox, one verified application recipient, and authorization for one `users.drafts.create` call plus readback of that exact ID. The call discloses the reviewed recipient, subject, body, résumé and cover letter to Google and creates a saved draft in that mailbox. The expected evidence is the provider draft ID, matching attachments, a retained Needs Action state after restart and no outgoing message. No Gmail access occurred during this checkpoint.

## December 17 Auto Apply channel checkpoint

Auto Apply uses the authorized packet and channel decision when scheduling work after approval. Managed forms queue a read-only inspection. A preferred Chrome or Gmail handoff no longer falls through to an optional standing Lever send. Inspection interruptions surface as Needs Action for that application's approved packet, and the candidate can open Handoff directly to resolve them. The pipeline retains the existing worker leases, exact review, external write fence and duplicate hold. Pending draft outcomes retain their Gmail review link.

The 85-case local backend selection passed. The three-case follow-up verified the Chrome preference, a completed inspection and a screening interruption with no delivery intent. This checkpoint does not demonstrate autonomous hosted submission.

## December 17 Candidate permission for the hosted screening contract

In Handoff, the candidate can grant inspection only, allow release of the reviewed packet after exact form approval, or revoke access. The destination has to match the current operator-approved contract and an official source observation. The stored permission is tied to the packet, candidate profile revision and destination. Its lifetime is at most 60 minutes and cannot outlast the operator's permission. Inspection is read-only. Applying requires the separate form review, the shared write fence, and the configured workspace application cap, with a fallback of five per day for this contract when no limit is configured.

Permission updates invalidate previous form review tokens. Revocation still works while a job is queued. The worker checks the current permission before it opens the form and again before releasing a POST. A request already sent still requires outcome reconciliation. No database migration was added.

The final focused route and campaign selection passed five cases. The native PostgreSQL selection passed seven cases, including mounted origin guards and the migration check. Six controlled browser and extension contracts, 126 Vitest tests, the frontend build, TypeScript, Python compilation and the dependency lock passed. The Windows Manual launcher started an isolated empty workspace, migrated it through `0036_unicode_job_lexemes`, started the worker and scheduler, and returned 200 for readiness and the workbench. The test workspace had Auto Apply disabled and no candidates.

## December 18 hosted verification and extension coverage

Both hosted jobs verified checkout `521214f195db9135be91e7e4059ee61edfee4170` before testing. The backend job reported 1,931 passed and 23 skipped. Vitest passed 126 cases, the browser rehearsal passed 14, the controlled loopback browser delivered and verified two cases, and Chromium passed 577 cases. The authenticated Compose job passed all seven recovery cases. A subsequent `pg_ctl status` check confirmed the separate Windows launcher smoke cluster had stopped. [GitHub Actions run 50112901535](https://github.com/faais-k/Hire-Steward/actions/runs/50112901535)

The previously local Chrome extension contract now runs as a dedicated CI step. It covers custom-port pairing, one-use preview, progress replay and origin checks, disconnection, and form drift on a controlled fixture. Python also lists skip reasons in the hosted log. These workflow changes keep the same application source and test selections.

## December 18 runtime acceptance

Both hosted jobs checked out `c2f8de44425693878155a678a89dcc34b564ddf3` (tree `cf62b270da79f36f0ae540e1677b35a58487b3af`). The application and test files are identical to `521214f195db9135be91e7e4059ee61edfee4170`. The database head remains `0036_unicode_job_lexemes`. [GitHub Actions run 50200289538](https://github.com/faais-k/Hire-Steward/actions/runs/50200289538)

| Check | Result | Evidence |
|---|---|---|
| Windows offline Python | 1,797 passed, three skipped, 154 PostgreSQL selections omitted, exit 0 in 354.83 seconds | `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=10`. The local log records two Redis skips and one POSIX-only skip. |
| Native PostgreSQL 18 | 146 passed, eight skipped, 1,800 other cases deselected, exit 0 in 427.73 seconds | `uv run --offline --locked --no-env-file pytest -m postgres -q -rs --durations=10` against the dedicated `jobpilot_test` database. Three SQLite variants require PostgreSQL and five cases require Redis. The native variants ran. The test cluster stopped afterward. |
| Hosted backend and frontend | 1,931 Python passed, 23 skipped, 126 Vitest passed, typecheck and build passed | Hosted job includes PostgreSQL 17.11 and Redis 7.4. The 23 skips are 20 Windows-specific cases and three SQLite variants of PostgreSQL-only tests. |
| Hosted browser and extension | 14 browser rehearsals, two synthetic HTTP loopback cases, four Chrome contracts, 577 Chromium cases passed | The new extension step ran and returned exit 0. |
| Hosted Compose recovery | Seven passed | Authenticated PostgreSQL 17.11 and Redis 7.4, with persistence, AOF restart, worker recovery and reconciliation. |
| Actual installed Chrome extension | Controlled pairing, form opening, field fill and disconnect verified | Approved disposable Chrome profile against a new isolated Controlled workspace. The Auto Apply worker generated the packet. The workbench accepted the pairing code on its exact loopback origin. The extension filled the synthetic name and email, left both file inputs empty and disconnected. The receiver reported zero submissions. Stop was confirmed and the isolated Chrome window and database were stopped. |

The managed browser supports the approved two-step HTML contract. A scoped inspection or release grant is tied to the approved packet and current destination. Resolve an unknown question and approve the updated packet before reinspecting. A permitted hosted test of the exact employer form and its receipt remains outstanding.

Chrome screening-field behavior is contract-tested. The installed-extension smoke exercised the controlled contact form. Live Lever page compatibility needs read-only inspection of an exact permitted posting, followed by a separately approved field disclosure if needed. Attachment selection and final submission remain candidate actions.

Gmail OAuth and a Gmail-hosted draft still require the named approved mailbox, verified recipient and one draft creation plus exact-ID readback described above. Auto Apply can schedule safe work and route an approved packet into inspection or Needs Action. Genuine external submission and receipt recovery remain unverified. The results support candidate-reviewed preparation and handoff. Daily unattended real submissions remain unaccepted.

### Gmail mailbox and exact-content acceptance

The draft workbench now verifies the exact configured account through Google OpenID Connect and shows it alongside the recipient, subject, body and attachment hashes. The review binds that disclosure to the active OAuth grant. The exact-ID readback compares the message and attachment bytes by fingerprint. It saves only the result, distinguishes edited drafts from matches and keeps the hold if the ID disappears. Reconnect older grants to verify the mailbox. [Mailbox decision](../decisions/ADR-0058-verified-gmail-draft-mailbox.md) · [Owner configuration](../gmail-connection.md)

Hosted Gmail remains **BLOCKED_BY_CREDENTIALS_OR_EXTERNAL_POLICY** pending separate permission for the designated account, verified recipient, exact reviewed packet, one creation and one readback. Contract tests exercise the provider wire format against local fixtures. No mailbox or employer write was performed.

Local verification passed 95 targeted Python tests, the Gmail panel Vitest case, TypeScript, and the production build. The native PostgreSQL wire case was skipped in the targeted Windows run. Alembic remained at `0036_unicode_job_lexemes`.

### Greenhouse public form and local handoff acceptance

Greenhouse's documented public job-detail GET returned a real Senior Software Engineer form on requisition `8211828`. Its optional compliance and demographic groups were null. A multi-select provider name also ended in `[]`. Both forms of metadata had blocked the parser. The parser now accepts those precise shapes, while its review fingerprint also detects changes to option identifiers and consent metadata.

The application rendered 22 questions in an isolated Windows Manual workspace backed by PostgreSQL. Chrome displayed the consent warning, kept legal questions read-only, and restored a locally selected ordinary answer after reload. The response contained two upload fields, two textareas, eight single-select fields, one multi-select and hidden location coordinates. The product used the public metadata endpoint. The checklist leaves attachments, legal answers, consent and final submission to the candidate on the official site. External page DOM fills, submissions and employer receipts were outside this check. [Public Job Board API](https://docs.greenhouse.io/job-board#retrieve-a-job)

The targeted Greenhouse selection passed 26 Python cases. Twenty-one Preparation Vitest cases and the workbench production build passed. The live browser evidence is local under `test-results/acceptance-greenhouse-form-8211828.mjs`.

### Browser question checkpoints and campaign recovery

Managed inspection and Chrome progress save the unanswered question and current form fingerprint in the application workspace. The same-origin Handoff displays the saved review after reopening. It can retain a candidate answer for that form revision without adding it to the approved packet or Answer Bank. Changed forms clear old answers. Legal and sensitive questions remain candidate actions. The audit keeps just the reason and fingerprint. [Checkpoint decision](../decisions/ADR-0059-browser-question-review.md)

Campaign inspection retains its independent job boundary. A successful reinspection clears the previous question intervention. A queued or ambiguous write still follows the existing delivery ledger. Browser submissions still require the separate exact form review and the current write permission. Chrome still leaves attachments and final submission to the candidate. Live DOM acceptance for the bounded managed contract and the exact Lever form remains **BLOCKED_BY_CREDENTIALS_OR_EXTERNAL_POLICY** pending a permitted destination. The real Greenhouse metadata handoff is independently verified above.

Local verification passed 66 focused Python cases, 127 Vitest cases and six Node browser or extension contracts. The production build, unpacked extension build, compilation and lock check passed. Final regression and native migration results are verified separately against the published candidate.

### Gmail account changes

Changing the configured mailbox previously allowed a fresh consent flow to replace the stored grant for another verified account. Settings now identifies the original mailbox and requires explicit revocation. The old encrypted grant survives restart and is used only for that explicit revocation. Reconnection to the same mailbox still handles an expired grant. The isolated Gmail suite passed 35 cases. The Gmail panel test and TypeScript passed.

The launch environment had none of the five Gmail draft settings configured. No Google account was accessed. Hosted acceptance still requires the exact mailbox, approved Desktop client, published recipient, reviewed packet, and approval for one draft creation and exact-ID readback. [Google draft creation](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/create) · [Google draft readback](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/get)

### Public Greenhouse form comparison

One credential-free GET of requisition `8211828` returned an application form in the public HTML. Static parsing found ten custom comboboxes, a telephone input, two file inputs, a checkbox, a submit control, and `accept` and `maxlength` constraints. The bounded schema digest was `4258de2e7b2ddcaf31fcee93bfbae21ce9bba4a9fc0866c2ebd27999874bee0e`. The HTML has no Hire-Steward contract marker. The declared form alone cannot establish the hydrated submission behavior, validation, conditional stages, or confirmation. [Public job form](https://job-boards.greenhouse.io/greenhouse/jobs/8211828?gh_jid=8211828) · [Greenhouse API](https://docs.greenhouse.io/job-board)

Keep the working Greenhouse metadata and official handoff path. Managed execution still requires an expressly permitted cooperating HTML contract. Live Chrome inspection or filling on an exact Lever form requires separate site permission and field disclosure approval. The extension source is unchanged from the controlled acceptance checkpoint. No applicant data was sent to the public form.

### Three-job campaign and Gmail handoff

An approved packet with a verified application email now has an explicit Gmail action in Auto Apply. A usable grant leads to draft review. A missing connection leads to the published address and setup guidance, with no delivery attempt created. The exact approved Handoff stays available in both cases.

The controlled campaign discovered and prepared three separate jobs. A managed browser sent the two reviewed PDFs to the loopback receiver and recorded its receipt once. A Chrome-assisted job retained its exact question while the first job completed. Reopening the app preserved the interruption, accepted a local answer, and advanced to candidate review after the fixture reported the question resolved. The email job retained its published recipient and Needs Action with zero hosted draft attempts. Reopening the app recovered the receipt and both handoffs, and replay of the first approval did not create a second delivery. The Chrome progress signal and discovery source were controlled fixture inputs.

The new SQLite campaign case passed. The focused native PostgreSQL browser, campaign and upgrade selection passed 52 cases, with three SQLite variants skipped because those cases require native PostgreSQL connections. Nine focused frontend tests, the production build, and six browser and extension Node tests passed. The migration head remains `0037_browser_question_reviews`. The Gmail account-switch checkpoint passed both hosted jobs. [Gmail checkpoint CI](https://github.com/faais-k/Hire-Steward/actions/runs/50271856960)
