# Execution constraints and blockers

## Multi-channel release gates — December 12

- Exact-candidate hosted verification is NOT RUN. Stage 1 and later remain local pending publication authority.
- Exact Compose lifecycle is NOT RUN for the new candidate. The Docker engine is unavailable in Windows and the isolated WSL fixture. Redis 7.4.12 and native PostgreSQL passed in separate isolated runs.
- A hosted browser adapter requires an exact approved form and destination contract. The candidate extension also requires packaging and native-host review. Partner connectors and extractor trials require a named source and operation approval.
- No live Gmail or ATS submission, additional hosted inference, owner migration or deployment was attempted. [Capability gates and authorizations](MULTICHANNEL_FINAL_ACCEPTANCE.md).

## Stage 0 current verification — December 12

- **No outstanding mandatory Stage 0 gates.** The amended Windows functional gate passed on `fc60fc2` in 181.253 s, with 1,708 passes and exit 0. The fast gate, full hosted CI and actual Compose gates pass on the same source. [Current acceptance matrix](STAGE_0_FINAL_ACCEPTANCE.md#final-gate-matrix).
- **Nonblocking performance work.** The full Windows target remains 240 seconds. A repeatable current baseline and numerical regression trigger are pending calibration. [Performance backlog](PERFORMANCE_BACKLOG.md).

## Historical Stage 0 verification before the FR-46 amendment — December 11

- **Windows FR-46 full — FAIL on the latest accepted measurements.** The frozen final candidate's two acceptance runs are **NOT RUN**. Both reference-laptop preflights failed the existing resource checks. Use a sufficiently quiet Windows reference window and the unchanged full-suite command twice. The newest spot sample continued to show 2,674 MiB available memory below the 3,072 MiB preflight threshold. The fast gate passed in 3.827 s. [Final performance evidence](STAGE_0_FINAL_ACCEPTANCE.md#performance-evidence).
- **Windows Docker Desktop — unavailable.** Its engine socket could not be opened. The mandatory Compose configuration and recovery were independently verified on the isolated GitHub-hosted Linux runner with Redis 7.4.12 and PostgreSQL 17.11. [Actual Compose result](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174/job/150187338913).

## Stage 4A stabilization — December 11

- **FR-46 full release timing — FAIL.** The latest fast result passed in 6.310 seconds. The complete suite ran to exit 0 twice but missed 240 seconds at 347.327 and 346.747 seconds. The prior pass at 238.236 seconds and the 309.116- and 300.767-second misses remain recorded. The next benchmark needs a quiet Windows reference window with comparable host counters. [Timing assessment](STAGE_4_READINESS.md#fr-46-assessment).
- **Compose Redis 7 runtime — NOT RUN.** The `desktop-linux` and `default` Docker contexts could not open their Windows named pipes. The Compose image is `redis:7-alpine`. Run the new authenticated, AOF-enabled Redis fixture bound to loopback and isolated storage once a daemon is available. Redis 8 evidence remains distinct.
- **Publication and owner operations — NOT AUTHORIZED.** Staging, commit, push and exact-commit hosted CI remain pending. The synthetic `0020` restore passed and verified the original application's compatibility. An owner recovery plan requires an approved restore method for the protected archive in addition to its own authorization and verified target. The existing Fieldwork installation stays at its last verified state.
- **External delivery — NOT AUTHORIZED.** No bounded hosted ATS contract, controlled Gmail destination or new inference grant is active. The prior Groq grant is consumed. [Authorization forms](LIVE_TEST_AUTHORIZATIONS.md).

## Stage 4 external readiness — December 11

- No authorized hosted ATS tenant, posting and form contract are available for external submission. Browser automation stays loopback-only. Greenhouse, Lever and Ashby provision sandboxes through qualifying customer access or approved partner workflows. [Provider matrix](STAGE_4_READINESS.md#hosted-ats-access).
- Gmail live OAuth needs an exact dedicated account and project, then separate permission for one recipient and message. GitHub live import needs explicit repository and file approval. Hosted AI needs a new, independently approved synthetic request. The previous Groq approval is spent. [Approval forms](LIVE_TEST_AUTHORIZATIONS.md#requests-to-activate-after-prerequisites-are-confirmed).
- Docker's local Windows engines were unavailable. Exact Compose Redis 7 tests and hosted CI remain unrun. The current fingerprint is an unpublished working tree. [Release gate](STAGE_4_READINESS.md#release-and-owner-gate).
- Current Windows FR-46 full timings exceed 240 seconds. Confirm repeatable headroom on the reference Windows environment before production approval. Owner password rotation, migration and deployment still need a separate owner maintenance window and fresh backup verification. [Performance evidence](STAGE_4_READINESS.md#fr-46-assessment) · [Owner procedure](../operations-deployment.md#upgrade-an-existing-fieldwork-installation-to-the-automation-candidate).

## Stage 3B — December 11

- Production browser execution remains isolated and loopback-only. Greenhouse, Lever and Ashby hosted browser form verification is **NOT RUN**. Public discovery and candidate-operated handoff retain their existing boundaries. The employer-authorized Lever API remains a separate integration.
- Cookie-bound authenticated continuation, third-party OAuth browser sessions, OTP collection, CAPTCHA automation, custom JavaScript controls, cross-origin frames and arbitrary ATS forms remain manual-only. The supported candidate-assisted route resumes an employer-owned draft after a human action, using a fresh browser inspection and explicit approval.
- Platform-wide disk exhaustion, hard orphan fencing on non-Windows systems and production stress recovery remain outside the local Windows fixture evidence. Windows scratch failure and process-tree cleanup use isolated fixtures. [Failure-mode register](STAGE_3_FAILURE_MODES.md).
- Both local FR-46 gates passed on `a557d94ab542`. The offline measurement retained 1.764 seconds of margin. Historical timing misses remain recorded. Compose Docker Redis, hosted CI, publication, owner rollout, Gmail delivery, further Groq inference and employer delivery require separate prerequisites or authorization. [Stage 4 prerequisites](LIVE_TEST_AUTHORIZATIONS.md#stage-4-prerequisites).

## Stage 3 — December 10

- The implemented native HTML contract is limited to isolated loopback execution. Greenhouse, Lever and Ashby hosted browser forms still require candidate handoff. An exact published form contract and written provider/employer permission are required for an external browser adapter. The existing credentialed Lever channel remains available under its separate conditions.
- Dynamic questionnaires, multistep and browser-authenticated flows, and resuming an authenticated challenge require further implementation and acceptance. The current contract stops unsupported forms before sending materials.
- GitHub file collection covers an explicit set of regular, commit-pinned public files. Live use, release and contribution API ingestion and confidential source permission remain outside executed verification. PDF extraction covers born-digital page text. Complex table reconstruction and bounded OCR are open.
- Broader browser fault injection remains in the [failure-mode register](STAGE_3_FAILURE_MODES.md). The Groq grant is consumed. Employer/Gmail live writes, owner changes and Git publication are outside Stage 3 authorization.
- Compose Redis 7 remains unrun because the Docker Linux engine was unavailable. The installed Redis 8.0.5 run covered queue, cache, restart and joint PostgreSQL/Chroma startup. Exact-candidate hosted CI remains unrun while the working tree is unpublished.
- Both FR-46 limits passed on `ee16f78b685d`. Keep the first full Stage 3 timing miss in the ledger. The final timing began only after the disposable fixtures stopped. [Final verification](EVIDENCE.md#december-11-final-frozen-acceptance).

## December 10 interrupted-candidate recovery

### Implementation limits

- Background Autopilot stops after preparing a locally frozen packet. FR-37 still requires exact candidate review and approval. Existing controlled Gmail and Lever services retain durable claims, replay protections and reconciliation. Employer-specific browser submission has no production entry point. Candidate-operated handoff and the offline browser fixture are the supported form paths.
- The evidence adapter imports public README files for explicitly permitted repositories. Private repository access, other repository files, and confidential project material remain outside this capability. Bulk facts still require individual verification.

### External authorization and release

- The Groq inference grant was consumed on December 5. No additional inference is authorized.
- Employer and Gmail live verification each require a specific permitted destination, approved data, and a separate one-use grant. [Authorization requests](LIVE_TEST_AUTHORIZATIONS.md).
- Only a synthetic PostgreSQL role was rotated. Owner credential maintenance, deployment, migrations and changes to Docker volumes remain outside authorization. Exact-candidate hosted CI requires a published commit.
- Docker Desktop's Linux engine was unavailable. All seven Redis queue checks, the AOF restart and the joint PostgreSQL/Redis/Chroma smoke passed on installed Ubuntu Redis 8.0.5. Compose Redis 7 verification on this exact candidate remains unrun. [Service evidence](EVIDENCE.md#december-10-interrupted-candidate-verification).
- The final FR-46 repeat passed both approved timing limits. The first full run on the same source exceeded the limit at 267.335 seconds, so retain both measurements. [Timing evidence](EVIDENCE.md#december-10-interrupted-candidate-verification).
- The owner configuration still matches the published example PostgreSQL password. The isolated Windows rotation and recovery procedure passed. Applying it requires separate owner authorization. [Rotation procedure](../operations-deployment.md#rotate-the-installed-fieldwork-postgresql-password).

## December 5 continuation

- The limited Groq inference authorization is consumed. One synthetic request returned a valid structured response and settled its isolated spend. Further hosted inference needs a new approval. [Groq evidence](EVIDENCE.md#december-5-authorized-groq-inference).
- Employer API dispatch, employer browser submission and Gmail sending still require separate destination-specific permission. The existing candidate-assisted paths remain under exact packet review and authorization. No production browser egress has been enabled. [Test proposals](LIVE_TEST_AUTHORIZATIONS.md).
- Owner configuration, deployment and schema are outside this continuation. Verify credential rotation and recovery on isolated targets before proposing owner maintenance.

## December 4 delivery and evidence closure

- Groq's prior key check proved authenticated model listing. Hosted inference still awaits one synthetic-only authorization with a USD 0.01 ceiling. Employer and Gmail live checks require exact approved test destinations. [Individual test authorizations](LIVE_TEST_AUTHORIZATIONS.md).
- FR-37 exact-packet review and confirmation remain required. Ashby and global Lever direct forms are candidate-operated. Unattended browser filling and submission remain unimplemented. Greenhouse uses the existing candidate-operated posting handoff.
- Candidate evidence intake accepts user-selected files from authorized repositories. Remote GitHub import and automatic claim extraction across the batch remain outside the verified feature. Restricted project contents remain quarantined.
- PyMuPDF needs approved AGPL-compatible distribution or an Artifex commercial grant. The existing bounded parser remains in use. The MIT alternative's geometry and fidelity work is still open. [License decision](../decisions/ADR-0038-pdf-extractor-licensing.md).
- The current candidate has no hosted CI result or owner deployment. An owner rollout from `0020` to `0025` requires an independently recoverable pre-upgrade owner backup and explicit authorization. [Windows runbook](../operations-deployment.md).
- The private Windows configuration still references the published PostgreSQL example password. A controlled owner rollout should replace it with a private value and validate the database credential and launcher together. The authorizations for isolation and release review leave owner credentials and the existing database unchanged.

## December 4 integration continuation

- The local campaign can report whether the exact linked packet passes its current checks. Unattended dispatch remains held under FR-37. The [scoped proposal](AUTOMATION_ACCEPTANCE.md#proposal-for-campaign-authorization) needs separate approval before any code can revise that boundary.
- The live Groq key authentication is recorded. A synthetic-only live inference test still needs an authorized budget. A controlled Lever test and live Gmail OAuth and delivery need their own credentials, exact destinations and authorization.
- PyMuPDF cannot enter the distribution until its licensing approach is confirmed. The current upload path rejects metadata fallback for new PDFs. Reader order, positional provenance, OCR, complex form objects and broader Unicode/font handling still need a vetted extractor. Existing v1 output remains replayable.
- The owner archive remains `6bd6781` with `0020_profile_revisions` last verified. Both owner containers were stopped, and port 8000 had no listener. The new candidate is unpublished, so exact-commit hosted CI and an owner migration and deployment remain open.
- Company report access remains blocked until local employment disclosure permission is established. Personal-project manifests support explicit review and individual uploads. Bulk ingestion and claim review still need implementation.

## December 4 controlled submission

- The new Lever adapter requires a controlled global Lever posting, employer-issued site credential and explicit authorization for the exact destination and transmitted fields. Real submissions are NOT AUTHORIZED. Automatic processing stops at exact-packet review and approval under FR-37. Browser submission, CAPTCHA handoff and unattended external dispatch remain open.
- The public project needs a confirmed AGPL compliance decision or a commercial license covering the intended PyMuPDF use. A new parser also needs versioned extraction to preserve historical evidence hashes.
- Company report ingestion awaits company policy permission for a personal local evidence store. Public project inventory and bounded personal-file preview have no owner data writes. Candidate assertions require user verification.
- Groq is verified for read-only model metadata using the owner-supplied key. Hosted inference still requires an authorized test input and spend limit. Installed Ollama, Google OAuth and Gmail delivery need the relevant local runtime or credentials and separate authorizations.
- The final isolated regression for `0025_lever_dispatches` passed. Hosted CI for a new commit and the backed-up personal migration remain open. The Fieldwork owner database was last verified at `0020_profile_revisions`. Both owner services were stopped at the December 4 inspection. A redacted configuration check matched the existing service credentials. [Current evidence](EVIDENCE.md#december-4-final-frozen-verification-and-groq-reconnection).

## December 3 automation extension

- Hosted Groq inference remains NOT AUTHORIZED for live verification. No configured key or per-call spend approval was present. Configuration, consent, supported output, request minimization and spend settlement have synthetic transport evidence.
- The latest Ollama check found no executable in PATH or the standard user install path and no listener on 11434. Installed local inference remains NOT RUN.
- Previous approved public job reads establish only those recorded reads. Recurring polling requires an explicit employer-board allowlist and current provider terms review. No owner live polling was started.
- Employer ATS write adapters and unattended submission remain unimplemented. The project needs a supported channel and employer authorization or an explicitly permitted sandbox to implement and verify end-to-end submission. Candidate-confirmed Gmail has synthetic verification and stays disabled pending local Google OAuth registration, account consent and authorization for the exact destination and send limits. No real message or application was sent.
- Greenhouse question previews have local transport coverage. Workday, LinkedIn and arbitrary employer sites use manual handoff. The Gmail send-only grant cannot read or search Sent. An operator reconciles an uncertain dispatch using Gmail directly and records employer confirmation separately.
- PDF exports preserve supported glyphs and explicitly stop on unsupported characters. Use the reviewed Word export for documents containing characters outside the bundled PDF font. Live follow-up emails and background notification delivery remain outside the implemented in-app reminder workflow.
- The production owner install uses `0020_profile_revisions`. Automation changes use separate source and disposable environments. An upgrade requires a verified personal backup and its own rollout decision.

## December 2 personal onboarding candidate

- The initial Docker Desktop blocker was resolved. A new isolated Redis service passed two standalone and five PostgreSQL-backed cases. The candidate has its own results in the onboarding ledger.
- The personal workspace passed read-only preflight before candidate testing. The onboarding candidate has no owner deployment evidence. Automatic review blocked an additional read-only locale probe against the protected owner database. Isolated PostgreSQL used its own confirmed UTF-8 locale.
- The candidate's current employment, training classification, portfolio link and measurable achievements require factual confirmation before profile changes. Live discovery, external submission and paid inference have no verification results for this candidate.

## Previous release work

The December 1 release instruction authorizes a normal fast-forward after first-use acceptance. The whole-database recovery drill passed on new disposable clusters with synthetic fixtures. Owner deployment is unverified. Hosted drafting remains disabled pending provider privacy, credentials and spend approval. The T480s has no installed Ollama runtime or model and had 0.56–0.60 GiB available physical memory at preflight. The optional `llama3.2:1b` was left uninstalled. No live inference measurement is available on this machine. Use deterministic drafting on this host.

On Nov 30 the owner explicitly kept whole-database restore out of scope. No additional recovery database was created. The supported recovery check restores into an isolated schema and verifies the encrypted archive, files and canonical data. The operator's full-database restore entry point remains disabled.

**Nov 30.** Both FR-46 gates now pass. RC3 is local at `50652a0`; publication and hosted CI remain open. Independent review accepted RC3's portability and Chromium fixture repairs. The owner deployment, installed Ollama, paid services and whole-database recovery have separate verification boundaries.

RC1 is local. Automatic approval review rejected its push while regression, privacy and acceptance work remained open. The hosted CI and remote commit gates remain open until a normal push and a matching successful CI run are observed. The c4163aff5d82 offline failures and legacy profile form defect received focused repairs documented in the [evidence ledger](EVIDENCE.md).

## 2026-11-29 — Current release candidate

- FR-46 is approved at under 15 seconds for fast feedback and under 240 seconds for full offline regression. Measure both on the final snapshot. The former approval request below is historical.
- The owner authorized individual public source checks. Greenhouse, Lever and Ashby each returned HTTP 200. The sampled Ashby salary was in EUR and remained ineligible for INR-based approval. [Live evidence](EVIDENCE.md).
- Independent reviewers found defects in storage, readiness and workbench flows. Final regression, fresh installation, staged privacy review, hosted CI and independent acceptance are outstanding. Local Ollama has no installed runtime/model. Paid AI, owner deployment and destructive full-database recovery remain outside this verification.

## 2026-11-28 — Release disposition after incident recovery

- FR-46 remains failed under its original full-offline timing criterion. The restored exact release fingerprint passed functionally again in 153.004 s wall with phase instrumentation. The [proposed amendment](FR-46-PROPOSAL.md) requires explicit approval. Keep the release unstaged while the current gate fails.
- Live Ashby compensation remains NOT RUN. Local source definitions and fixtures provided no legitimate approved board. The owner registry was outside verification. A specific approved board entry and confirmation of the official `includeCompensation=true` endpoint are required before the live read. Local synthetic compensation evidence is recorded separately.
- No usable local Ollama executable or populated model directory was found in the inspected standard locations. Installed inference, owner deployment, full-database recovery and hosted CI remain NOT RUN. The [Windows operating guide](../operations-deployment.md) records single-process Chroma operation and orphaned blob handling.

## 2026-11-22 — Current release decisions

- FR-37's separate workflow and backend prerequisites are implemented and passed the final SQLite, PostgreSQL and Chromium regressions. Official live Ashby compensation verification is NOT RUN while an approved registry board identity and board-specific confirmation are missing. Current trusted evidence supports unambiguous INR annual and recurring monthly salaries from the controlled Ashby path.
- FR-46 continues to require the complete `pytest -m "not postgres"` command under 15 seconds. On the final fingerprint `f4f05fef77ab`, all 1,282 offline tests passed with two Redis-only skips in **172.673 s wall**. The separate 44-test feedback selection took 4.202 s wall. Migration setup was reduced with fresh database clones and the original selection and timing threshold were preserved.
- The conditional release remains open and Git stays unstaged. No release push or hosted CI ran. Existing provider, owner workspace and full-database recovery restrictions still apply.
- Automatic approval review temporarily blocked the PostgreSQL rehearsal rerun when its usage limit was hit. Review and isolated service access resumed and the affected run passed. See [verification evidence](EVIDENCE.md).

## 2026-11-19 — Initial state

- The default Windows sandbox denied the uv user cache, esbuild child process and Docker Desktop engine pipe. Retry with workspace-local cache or narrow tool escalation as appropriate. Escalated actions still require safe targets.
- The process has no `JOBPILOT_TEST_DATABASE_URL` or `JOBPILOT_E2E_DATABASE_URL`. PostgreSQL suites and browser server startup are gated on a validated loopback target and its positively verified database identity. Current recovery code and Tier 4 shell-outs remain unsafe to execute.
- Redis runtime testing requires a disposable local Redis instance. Docker availability and installed images have yet to be confirmed through an authorized path.
- External provider and job-site connectivity, paid calls, application submission, and full-database recovery requiring a third database are outside the current authorized verification scope.

## 2026-11-19 — Updated execution state

- Targeted escalation resolved tool execution, Docker access and frontend subprocess creation. Dedicated test services are accessible. Their ports and isolation are recorded in [STATUS.md](STATUS.md).
- Chroma is absent from the root dependency graph and no cached Chroma package was found. A package source or approved dependency fetch is required to integrate and verify real Chroma.
- User workspace database, historical restore databases, existing archives and unrelated containers remain outside the verification scope. Full browser regression and independent release review are pending.

## 2026-11-19 — After resumption

- Independent review ran against the earlier Redis and recovery changes. Its concrete backup and launcher findings have corresponding repairs and focused verification. End-to-end release audit remains open.
- `uv pip install --offline --dry-run chromadb` found no cached Chroma package. Package access was requested separately. Keep SQLite index results labeled as SQLite until the required replacement is implemented and verified.
- Hosted ATS and AI verification, paid requests, application submissions and full database restoration remain outside the approved scope. Local HTTP contract tests use synthetic data.

## 2026-11-20 — Remaining release boundaries

- Chroma has no locally resolvable package. Authorization was requested for downloading Chroma and its dependencies from PyPI and files.pythonhosted.org. The existing SQLite vector index remains the recorded runtime.
- Provider contracts and the local AI gateway can be tested here. Migration `0015` provides durable spend authorization and accounting. The paid draft path stays fenced pending verified external-share provenance, provider configuration and permission for actual hosted calls.
- Host CI has not been run. The workflow port is loopback-only and no longer contains a password. Local test fixtures use dedicated PostgreSQL and Redis services and avoid the personal workspace.
- The latest full offline regression exceeded the FR-46 timing ceiling (522.66 s against 15 s, concurrent local regressions). Measurements attribute repeated fixture migrations, client initialization and intentionally expensive backup derivation. Targeted performance work and a timed isolated rerun are still required.
- The consolidated OpenAPI inventory lists 90 operations and records their request guard coverage. A separate contract check of request and response behavior for every operation remains open.
- User-workspace launcher and hosted CI have no current run evidence. Production launch, provider requests and full-database recovery require the access and target boundaries recorded above. Chromium and PostgreSQL run only against dedicated disposable databases.
- Scheduled discovery has three daily slots. A sufficiently low per-minute cap can require manual retries to finish a large mutable-offset board within its 24-hour resume window. A durable scheduled continuation outside those slots remains open.

### Current continuation

- The stable full offline regression took 516.81 s and failed the 15 s FR-46 requirement. The 44-case feedback selection ran in under 9 s on each of three measurements. The [testing guide](../testing-evaluation.md#local-feedback-and-the-fr-46-timing-gate) records both commands.
- Chroma remains absent from the offline package cache. Chroma integration and PostgreSQL-backed Chroma rebuild are NOT RUN. Live provider, live ATS and paid tests are still NOT AUTHORIZED.
- The 90-operation local contract suite passed. It uses representative values for 68 generic JSON success schemas. Exhaustive field-level typing, declared business-error codes and equivalent per-route PostgreSQL persistence coverage remain open. See [API contract evidence](API-CONTRACTS.md).
- Local scheduled-work gaps above were resolved with persisted ownership, retry scheduling and replay-safe board outcomes. Live ATS behavior and paid provider dispatch remain NOT AUTHORIZED.

### 2026-11-21

- The official Chroma package and its dependencies remain unavailable from the local uv cache. Requested approval for PyPI and files.pythonhosted.org. Real Chroma persistence and PostgreSQL-to-Chroma rebuild remain NOT RUN. No substitute was counted.
- The manual workbench Ollama path passed mocked transport and UI tests. Installed daemon/model verification remains NOT RUN. Workbench hosted dispatch, live ATS verification and paid calls remain fenced.
- FR-46 timing failed on the final application snapshot. The complete offline tier passed in 293.00 s (298.617 s wall), with two Redis-only cases passing separately. The earlier isolated full command took 168.356 s wall. The current 44-case feedback run passed in 3.322 s wall. The 15 s requirement still applies to the full offline tier.
- All 90 mounted operations have typed JSON success envelopes or explicit binary/HTML media declarations. The full operation workflow and shared negative probes passed against PostgreSQL as well as SQLite. Exhaustive field and business-error permutations remain unverified.
- The accepted application lifecycle has nine states. FR-41's summary says 12 and lists ten. The workbench preserves the accepted lifecycle, in-app reminders and explicit submission recording. Additional external submission states require a reconciled product decision.
- The logical restore verifies checksums and rolls back database state on failure. Application overlaps are version-fenced before restoring evidence files. A full transaction guarantee across PostgreSQL and filesystem writes remains unverified for later failures.

### Current Chroma delivery pass

- Chroma package access and integration are no longer blocked. The official dependency is locked, and real persistence, native recovery and canonical PostgreSQL rebuild now have focused evidence. Use the current regression checkpoint for final verification.
- FR-46 still names the entire `pytest -m "not postgres"` selection and requires it to finish under 15 s. The faster feedback suite is a separate measurement. Do not promote the Git release unless the original gates are met or the user separately accepts a change.
- No compatible Ollama runtime/model was observed on this host. Hosted ATS, model inference, paid usage, employer contact and real application submissions remain outside executed verification. Hosted CI requires a gated push. The legacy owner launcher and an unrestricted database restore remain unverified.
- Restore checks immutable content, import size and canonical quota. Signed previews bind overlapping row contents and expire when the API restarts. Local rejected facts and withdrawn consent survive older restores. A failure after new file publication and before database commit can leave an unreferenced valid blob for reconciliation. PostgreSQL may also skip sequence values after a rolled-back restore.
- The legacy owner launcher assumes a fixed Docker container, loads only the PostgreSQL credential from the environment file it reads, and can reuse a loopback listener before confirming its database identity. The Windows runbook describes the Compose and foreground uv path with separate verification. Legacy owner execution remains outside the test boundary.
- Git preflight confirmed an empty index and configured origin. Runtime data, environment files, logs, browser reports and agent artifacts are ignored. User-chosen export filenames and custom archive destinations can still be visible to Git. A future release requires an explicit staging allowlist and exact staged-diff review. Keep stale local handoffs `TEST_INFRA.md` and `TEST_READY.md` out of staging unless their examples and scope are reconciled. Local test reports are ignored and should be shared separately after sanitization.
- FR-37 still requires a separate review and authorization with all five prerequisites. The current approval service validates frozen bytes and application version, then records review and approval together. It does not enforce current compensation, cooldown and fact eligibility at that transition. The subsequent handoff and rehearsal recheck their applicable policies and current answer facts and consent. [Application safety policy](../application-safety-policy.md#compensation-and-contract-type) leaves trusted compensation ingestion for a controlled verifier with permitted source access and retained provenance. Reconcile the plan-review action and trusted compensation path before claiming this gate. Public data, models and client-supplied flags remain unverified.
- FR-40's workbench uses explicit reviewed-packet and timestamped history-only requests. The compatibility path for older API clients that omit both modes still fills omitted submitted materials from reviewed drafts. Exact-material attribution remains open for that legacy path. Changing it requires an explicit compatibility decision for callers that relied on implicit draft snapshots.

### 2026-11-22 release disposition

- Final snapshot `4948fa7099e6` passed the local functional regression. FR-46 failed the standalone measurement of 179.544 s against the original 15 s ceiling. The 2.425 s standalone fast feedback measurement is separate. [Timing record](EVIDENCE.md#final-stable-matrix-on-4948fa7099e6).
- FR-37 requires its own authorization transition with current verified compensation, cooldown and fact eligibility. A provenance-backed compensation verifier needs a permitted authoritative source. The logical import repair prohibits using portable archives as trust authority.
- The hardened logical restore passed recorded-history preservation and older-archive browser regression. Legacy plan exports may contain historical metadata without replay-ready frozen material. The remaining filesystem/database boundary can retain an unreferenced valid blob after a later failure.
- Live ATS and hosted inference remain unverified and unauthorized in this exercise. Installed Ollama inference, owner deployment, complete database recovery and hosted CI were not run. Git release and hosted verification remain gated. [Engineering handover](../FINAL_ENGINEERING_REPORT.md).
