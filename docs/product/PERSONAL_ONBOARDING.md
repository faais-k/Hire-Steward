# Personal onboarding and workbench verification

## Baseline

The released source is `5b44854` on `main`. The Windows checkout was on the first-use release branch at that same commit with three pre-existing untracked files. [Released verification](../codex-execution/STATUS.md).

| Check | Observed before changes |
| --- | --- |
| Local API | `/health` and `/ready` returned HTTP 200. These checks establish service health. |
| Database | Direct PostgreSQL query used `BEGIN READ ONLY`. The database identified itself as `jobpilot_workspace`, schema `public`, migration `0020_profile_revisions`. |
| Personal data inventory | One profile, two documents, two document versions, no candidate facts, no jobs, no tracked applications, and one audit event. Only aggregate counts were recorded. |
| Evidence integrity | Both referenced evidence blobs matched recorded size and SHA-256. |
| Recovery artifact | The encrypted dump, manifest and authentication file are present. The supplied recovery report states that the backup was authenticated and recovered. This check independently confirms artifact presence. |
| PostgreSQL and Redis | Both named Compose containers reported `running` and `healthy`. |
| Browser baseline | All 14 routes loaded at 1366×900 and 390×844 using a released build and a fresh synthetic SQLite workspace. Capture evidence is under `test-results/onboarding-visual-hffsuul3/`. |

The personal database and evidence directory were read locally. Browser artifacts use synthetic records and stay outside Git. Health and direct database checks are recorded separately because `/ready` does not identify the database serving the request.

## Execution and traceability

| Stage | Risk or observed gap | Change and required evidence |
| --- | --- | --- |
| Personal startup | High. The owner URL can differ from `.env`. The old launcher can run migrations on startup. | Verify the literal loopback host, exact database and migration head before launch. Verify mismatch rejection with no owner write. |
| Profile | High. The score is field presence and the form crowds employment/project descriptions. | Label the metric and distinguish it from candidate verification. Verify typed input, save/reload, legacy fields and responsive sizing. |
| Evidence | High. The personal library contains saved documents with no candidate facts. | Show saved documents and versions independently of facts. Reopen the persisted extraction and map a source passage before review. Verify integrity and retrieval using synthetic files. |
| Matching and preparation | High. Profile declarations and verified facts have different authority. | Keep declared signals separate. Use real candidate facts in grounded preparation. Exercise review, trusted compensation, consent, approval, replay and handoff in an isolated workspace. |
| Settings, AI and discovery | High. Existing defaults and actual runtime availability can diverge. | Verify persisted settings and refresh behavior independently of optional providers. Prevent local checks from triggering discovery, paid inference or submissions. |
| Activity | Medium. The UI reads obsolete keys and formats an absent timestamp. | Use the API event shape, show explicit time and loading/error states, and verify filtering. |
| Workbench design | Medium. The global title and status do not reflect the active view. | Apply the shared design system and verify all views at matched widths. Review focus, contrast, overflow, and status feedback. |
| Operational readiness | High. The owner deployment must remain recoverable. | Use read-only personal validation following isolated regression. Retain the verified recovery path and Windows runbook. |

The [product completion matrix](../PRODUCT_COMPLETION_MATRIX.md) remains the inventory of approved product functionality. The [operator guide](../operations-deployment.md) covers startup, backup, recovery, provider authorization and daily use.

## Factual review queue

The profile stays as entered until a source or the candidate establishes the correct value. Review whether the recorded current role is still active, verify the earlier employment start month, decide how to record the training and internship without duplication, confirm the portfolio destination, and substantiate any metrics before including them in a draft. These are review items supplied for onboarding, with no inferred replacement values.

## Implementation and independent review

- Overview now puts the profile, evidence, and opportunity actions in a single queue. The active screen gets its own heading. Screens load on first visit and stay mounted to preserve forms while navigating.
- Profile reports filled-field coverage. Interactive edits validate newly entered dates, date ranges, and links. Unchanged legacy fields and profile revisions are preserved. The responsive description fields occupy the available record width. Save feedback distinguishes validation failure, unsaved changes and persistence.
- Saved documents and candidate facts have separate inventory and review sections. A read-only preview verifies the stored bytes and recreates passage coordinates. Verification requires an active linked source and checks its bytes. Approval and handoff reject cited facts without active sources. Existing recorded facts and packets stay in the database. A source link in a legacy import still requires separate review when its original passage was unavailable at import time.
- The activity views use the server event envelope and explicit UTC timestamps. Empty and unavailable results are distinct. Handoff opens an existing record and creates no application. Profile declarations are unreviewed matching context, and generated application drafts cite persisted facts.
- Settings keeps saved empty scopes visible, reports load failures, and aligns cooldown validation with the server. Personal launcher preflight verifies the named PostgreSQL cluster, workspace identity and schema head before starting. Migration is a separate operator action. [Windows runbook](../operations-deployment.md).
- The supplied UI/UX Design Atlas guided the Fieldwork palette, local Lato typography, the responsive rail, and the Overview decision queue. Show the actual worker and scheduler state. Queue diagnostics distinguish a successful zero count from unavailable counts. Revisiting Overview refreshes its status. Isolated screenshot review also tightened mobile metrics and made job actions easier to tap. [Design system](../design.md).
- Preserve empty targeting lists during unrelated policy edits. New manually entered jobs retain the employer's display name with their existing normalized identity. Successful logical imports tell the user to save open drafts and reload to refresh all views.

## Browser evidence

The matched synthetic Chromium runs captured 56 baseline and 60 updated screenshots across all 14 routes at 320, 390, 768 and 1366 pixels. The updated run adds four reopened evidence previews. None of the measured views exceeded its viewport or reported a page error. Overview and Activity displayed `Invalid Date` in all eight populated baseline frames. The updated frames displayed dates. The employment description grew from 157 pixels at every width to 228, 298, 652 and 1030 pixels respectively. An independent reviewer opened representative before and after captures. This is responsive and visual evidence. Formal WCAG conformance requires additional checks.

See `test-results/onboarding-visual-jarioh9e/` and `test-results/onboarding-visual-0f9lwg_2/` for the measurements and PNGs. These captures preceded the final sidebar and handoff copy improvements. The test harness uses disposable SQLite, evidence and vector roots and blocks other browser origins. The released frontend index and its assets were restored after an initial checkout build, and the onboarding build was preserved separately for test serving.

The final Fieldwork capture is in `test-results/onboarding-visual-q7f3uf6p/`. It includes 56 route frames and four evidence previews. Lato loaded locally in all route frames. The keyboard skip link took focus on the first Tab and moved focus to Overview on Enter at all four widths. The checks found zero page or content overflow, zero invalid dates and zero console or page errors. Local page load took 132–862 ms. Across 56 view transitions, the median time to visible content was 62 ms and the maximum was 225 ms. These measurements describe the synthetic local test workspace and its sample data.

## Skills and references

| Loaded skill | Application |
| --- | --- |
| `using-superpowers`, `brainstorming`, `writing-plans`, `dispatching-parallel-agents` | Work decomposition, independent backend/design/security review and selected implementation stages. |
| `design-taste-frontend` v2, `frontend-design` and `ui-design` | Compared three design directions and implemented the Evidence Ledger layout and semantic colors. [Design decisions](../design.md). |
| `accessibility` v2, `ui-verification`, `playwright-cli` | Visible labeling and focus, reduced motion, matched captures and measured sizing. |
| `pdf:pdf` | Extracted the supplied atlas, opened its rendered visual-system, mobile and Overview examples, and used them to guide the workbench. |

Impeccable and UI/UX Pro Max were absent from the local skill locations. Their official install paths were reviewed. This implementation used the installed equivalents and no new design-tool dependencies. [Impeccable](https://impeccable.style/) · [UI/UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill).

## Verification ledger

| Check | Observed result |
| --- | --- |
| Locked dependencies and Python compilation | PASS. `uv lock --offline --check` and `uv run --offline --locked --no-env-file python -m compileall -q backend/app backend/migrations` exited 0. |
| Python isolated offline regression | PASS. `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` ran 1,360 passes, 3 skips and 96 deselections. Command wall time was 166.390 seconds. A same-snapshot fast selection passed 50 tests with one POSIX-only skip in 5.806 seconds. The only later code edit supplied the missing TypeScript handoff retry callback. |
| Frontend tests | PASS. `npm test --prefix frontend` passed 87 tests. TypeScript initially caught the handoff callback argument, then `npm run typecheck --prefix frontend` exited 0 after correction. |
| Final Fieldwork frontend | Locked offline install, `npm run build --prefix frontend`, type checking and all 88 Vitest cases passed. The browser runs use the resulting assets. |
| Security and replay fixtures | PASS. Isolated source, handoff and replay selection passed 59 tests, including denial after retirement of a cited source. The API contract list reflects 92 mounted operations. |
| Windows personal launcher preflight | PASS. `start-workspace.ps1 -CheckOnly` validated the expected live cluster, host database identity, and exact migration head. The loaded `.env` was not used as a database selector. |
| Personal source check | PASS for evidence integrity. A bounded local check reviewed the existing normalized text artifact without saving its contents. The stored earlier employment month matches the month named near that employer in the source. The current-employment label, training and portfolio classification require candidate confirmation. No updates were applied. The existing audit count remained one. |
| PostgreSQL and Chroma | PASS. The final native PostgreSQL 18 run passed all 96 integration cases, including canonical PostgreSQL-to-Chroma rebuild and corruption recovery. The fixture used fresh `jobpilot_test` and `jobpilot_e2e` databases on loopback and the built-in `C.UTF-8` locale. |
| Real Redis | PASS. Five PostgreSQL-backed Redis cases are included in the 96 above. Two standalone Redis cases also passed. The early Docker-engine blocker was resolved by starting the installed engine and confirming a new cached Redis container's loopback binding and authenticated health. [Execution evidence](../codex-execution/EVIDENCE.md#december-2-personal-onboarding-and-fieldwork). |
| Services lifecycle | PASS. A fresh local app using the isolated PostgreSQL and Redis services passed health and readiness, worker pause and resume, scheduler state, Chroma status, and stopped-worker and stopped-scheduler checks at shutdown. |
| Final review repairs | PASS. 113 focused tests covered queue telemetry, profile UTC serialization, manually entered employer names and the mounted API contracts. The backend contract inventory has 92 operations. |
| Full Chromium | PASS. All 571 tests passed in a fresh process, including the 26-step candidate journey and file-based portability recovery. The earlier runs had 565 and 570 passes. Repairs addressed sidebar expectations, evidence selectors, a missing scratch-copy workflow file, inconsistent UTC serialization and a Windows long-path fixture. The final process loaded the corrected fixture before execution. Final artifacts are under `test-results/onboarding-postgres-884ab6e7a3/`. |
| FR-46 fast feedback | PASS. 50 passes, one Windows skip for POSIX permission bits, and 5.981 seconds wall against the approved 15-second limit. |
| FR-46 full offline | PASS. All 1,361 applicable Python cases passed, with three skips and 96 PostgreSQL deselections. Wall time was 145.350 seconds on the idle test machine against the approved 240-second limit. The prior concurrent measurement passed functionally and took 242.244 seconds. Both logs are preserved. |

Verification source fingerprint `7dfbfcbd116d` identifies the Windows working-tree inputs. The independent copy used for fresh Chromium matched 593 files, including the final test fixtures and CI workflow, with digest `7b4f2cf6703103396914dc561f44821347fb75d41ae60ae19c91b5feedf9c9df`.

## Security and release boundaries

Independent reviewers checked provenance and packet guard wiring, launcher isolation, API and frontend integration, and desktop and mobile layouts. The added-text scan found no private-key headers or provider-token matches. Its two email-shaped entries were a synthetic fixture and the upstream font license. There are no staged changes. Test artifacts are ignored.

Personal records, settings, and evidence were preserved. The owner deployment still requires a controlled rollout of the candidate. Some legacy imported source links need further review when the original passage was unavailable during import. If the immediate job-list refresh fails after manual intake, the fallback card may display the employer handle until the next reload.

Live provider checks and external submissions have no results for this candidate. Hosted drafting remains subject to the existing privacy, credential and spend gates. A local Ollama executable or running process was unavailable during the Windows check. Deterministic local workflows were exercised with hosted providers and local inference unavailable.

The Fieldwork candidate passed the local verification programme. Synthetic schemas were cleared and identified test clusters and the test Redis container stopped. The changes are in the working tree based on `5b44854`. Owner rollout and hosted CI for these changes remain open. [Release evidence](../codex-execution/EVIDENCE.md) · [Windows operator guide](../operations-deployment.md).
