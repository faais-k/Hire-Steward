# Automation acceptance checkpoint

## Stage 4A production stabilization

| Gate | Scope and evidence |
| --- | --- |
| Browser runtime and worker | The release audit covers the two pinned loopback form contracts and the existing approval, queue, audit and Pipeline integration. The executor uses a fresh offline Chromium context and an explicit allowlisted relay. Exact POST bytes and current authorization precede the durable claim. A missing post-intent receipt stays unresolved. [Windows contract evidence](EVIDENCE.md#final-stage-3b-verification). |
| Windows FR-46 | Fast tier PASS at 6.310 seconds. Both full runs passed 1,696 tests and missed the 240-second gate at 347.327 and 346.747 seconds. The full selection and prior timing misses remain in the ledger. [Timing evidence](EVIDENCE.md#stage-4a-stabilization--december-11). |
| Supported Redis runtime | The isolated Compose fixture uses the configured Redis 7 image with authentication, AOF and dedicated storage. The Windows Docker daemon endpoints were unavailable. Redis 7 runtime remains NOT RUN. The Redis 8 lifecycle tests have their own Stage 3B evidence. |
| Migration and recovery | PASS on two new native PostgreSQL 18 fixture clusters. Candidate `0026` recovered the verified Chroma fact from PostgreSQL. The archived build restored a pre-upgrade `0020` encrypted backup, rejected a wrong passphrase and matched stored hashes after restart. This rehearses the compatible Fieldwork recovery path for synthetic data. [Rehearsal](../../test-results/recovery-lab-1130/351ceae64ebf42a3ba016632d5ce43ce/report.json). |
| Publication and owner rollout | Approval forms, staged-diff checks and owner recovery criteria are documented. Exact-candidate hosted CI, publication, owner rotation, migration and rollout await separate authorization and applicable gate passes. [Candidate checklist](STAGE_4_READINESS.md#candidate-publication-checklist). |
| Hosted ATS, Gmail and AI | The browser executor remains loopback-only. A candidate-operated ATS handoff or an employer-authorized API retains its existing scope. A sandbox and one exact submission grant, Gmail OAuth and one exact send grant, or any new hosted inference grant each require separate approval. [Authorization forms](LIVE_TEST_AUTHORIZATIONS.md). |

## Stage 3B interactive contract

| Scope | Implementation and current acceptance |
| --- | --- |
| Multistep native HTML | Version 2 verifies an exact posting and an isolated entry then documents step, with semantic choice controls, a bounded conditional attachment section and both reviewed PDFs. |
| Candidate assistance | The versioned test employer can report a challenge. The candidate completes the employer step separately, and a fresh inspection and approval fence continuation. Cookie-sharing and provider account automation remain manual. |
| Consent and delivery | The worker validates the exact browser request before releasing the POST, and distinguishes cancellable filling from durable submission intent. Credible confirmation and Pipeline advancement are atomic. |
| Recovery and isolation | A permanently interrupted queued attempt is stopped before intent. Unsettled durable claims require reconciliation. Windows process-tree fencing and private scratch protect the local browser. |
| Final acceptance | GO for the supported local Windows interactive contract on `a557d94ab542`. Stage 4 remains NO-GO. [Final tests and timings](EVIDENCE.md#final-stage-3b-verification). |

| Source | Public discovery | Form preview | Candidate-operated handoff | Employer-authorized API submission | Automated browser |
| --- | --- | --- | --- | --- | --- |
| Greenhouse | Approved public boards | Read-only question preview | Canonical posting handoff | No adapter | Manual-only |
| Lever | Approved public boards | Existing frozen packet and delivery preview | Exact observed global hosted form | Existing employer-credentialed adapter | Manual-only hosted form |
| Ashby | Approved public boards | Existing frozen packet preview | Exact observed hosted form | No adapter | Manual-only hosted form |
| Isolated test employer | Synthetic posting evidence | Native v1 and interactive v2 | Pinned candidate assistance link for v2 | Outside the test contract | Production executor, loopback only |

Live hosted provider form, application and email verification were outside the run. [Existing candidate handoff](../ashby-candidate-handoff.md) · [Stage 4 prerequisites](LIVE_TEST_AUTHORIZATIONS.md#stage-4-prerequisites).

## Stage 3 — December 10

| Requirement | Current implementation |
| --- | --- |
| Exact browser submission | Production service and queue wired to an isolated native HTML contract. The mounted worker test ran discovery with synthetic provider evidence, reviewed and approved the packet, delivered one multipart HTTP POST with two validated PDFs, and checked employer storage, receipt, audit events and Applied in the Pipeline API. |
| Durable consent and execution | FR-37 packet review, signed form binding, durable claim and leased worker passed. Two PostgreSQL workers produced one POST. Replay, cross-channel conflict, queued cancellation, revocation, changed material, lost receipt and failed settlement were exercised. |
| Supported ATS channels | Existing credentialed Lever API and candidate-operated ATS paths retained. No live browser route for Greenhouse, Lever or Ashby hosted forms. |
| Personal and public evidence | The actual folder chooser filtered a restricted child path and deduplicated selected bytes. Mounted GitHub acceptance used fixture transport and checked exact commit and content provenance, stale preview rejection, idempotency and explicit fact review. |
| PDF document evidence | MIT-licensed `pdfminer.six` `20260107` supplies bounded page extraction, geometry and historical V1/V2 replay. Fixtures exercised two-column Unicode text, malformed or oversized inputs, image-only pages and encrypted files. |
| Final stage verdict | GO for the isolated native HTML form contract on `ee16f78b685d`. NO-GO for the full interactive browser scope and Stage 4. Dynamic forms, authenticated human resume and provider-specific browser acceptance remain open. |

[Failure-mode register](STAGE_3_FAILURE_MODES.md) · [Evidence](EVIDENCE.md#stage-3--december-10).

## December 10 interrupted-candidate recovery

The release candidate combines unattended local packet preparation with explicit review, controlled delivery and durable tracking. The resumed preview rechecks exact packet integrity before it displays reviewed text. Public GitHub README imports retain commit and byte provenance, deduplicate unchanged bytes, create a new version for changes, and reject portable attempts to mint a witness. The bulk-review endpoint requires exact saved provenance on retry. [Evidence decision](../decisions/ADR-0040-approved-github-evidence.md) · [Local preparation decision](../decisions/ADR-0042-unattended-local-packet-preparation.md).

The offline Chromium adapter checks consent before sending to its synthetic recipient and retains an uncertain result if the synthetic receipt cannot be observed. Production browser submission remains unimplemented. The PostgreSQL credential rotation and recovery procedure passed on a unique native test cluster. The Fieldwork installation and owner database were preserved. [Browser adapter decision](../decisions/ADR-0041-offline-browser-submission-rehearsal.md) · [Windows rotation procedure](../operations-deployment.md#rotate-the-installed-fieldwork-postgresql-password).

| Capability | Status | Executed acceptance |
| --- | --- | --- |
| Local Autopilot and FR-37 | Implemented and locally verified | Staging followed by explicit packet review and approval. Reopening corrupt packet text fails closed. Full Chromium exercised failed portal launch, durable uncertain delivery, reload, history-only reconciliation and tracking. |
| Candidate-operated form handoff | Implemented and locally verified | Existing supported paths for approved Ashby and global Lever destinations recheck exact source and packet eligibility. The 14-case synthetic browser rehearsal covered changing forms, closed tabs, uncertain receipts and duplicate prevention. |
| Unattended external browser submission | Incomplete | The synthetic browser runner has no production employer dispatch entry point. A permitted site contract and a separately accepted authorization policy are required. |
| Controlled Lever and Gmail | Implemented with synthetic verification | Durable claims, duplicate prevention, uncertain outcomes and reconciliation passed with local fixtures. Live sending and receipt verification were outside this run. |
| GitHub README and bulk evidence review | Implemented with synthetic transport | Approved public repositories only. Commit and byte lineage, exact retries, new versions for changed content, rejection of forged imported witnesses, and deliberate per-fact review. Live use of the new adapter is unverified. |
| Whole-database recovery and upgrade | Locally verified | Isolated migration from the Fieldwork schema, exact encrypted restore, rejected unsafe targets and mismatched passphrases, and application reads after restart. Owner operations were outside this run. |
| Credential rotation | Procedure and local rehearsal verified | Synthetic PostgreSQL role and recovery credential tested. Owner password maintenance requires separate authorization. |
| Hosted inference | One bounded live test already verified | December 5 Groq HTTP 200. The one-use grant is consumed. Other hosted inference, employer deliveries and Gmail sends were outside this run. |

[Executed evidence](EVIDENCE.md#december-10-interrupted-candidate-verification) · [Remaining limits](BLOCKERS.md#december-10-interrupted-candidate-recovery).

## December 4 delivery and evidence closure

This candidate extends verified Fieldwork without changing the migration head. The table records implementation and local evidence. See the [frozen execution ledger](EVIDENCE.md#december-4-delivery-and-evidence-closure) for the current fingerprint and final counts.

| Capability | Implementation status | Tested behavior |
| --- | --- | --- |
| Autopilot packet to tracking | Implemented with explicit approval and channel confirmation | The campaign service reads durable claims and receipts under the dispatch policy lock. SQLite covers seven outcomes and duplicate history confirmation. Native PostgreSQL verifies a concurrent transition waits for the pending claim. The browser journey verifies navigation, unknown state after reload, and history-only reconciliation. [Campaign and browser evidence](EVIDENCE.md#december-4-delivery-and-evidence-closure). |
| Candidate-operated Ashby and global Lever forms | Implemented for approved boards and exact fresh public observations | Discovery witnesses exact canonical and form identities, and handoff rechecks packet eligibility. Local tests reject stale, revoked, imported, unrelated and already-claimed candidates for direct handoff. Opening the link sends no candidate data from Hire-Steward. [Form behavior](../ashby-candidate-handoff.md). |
| Controlled Lever and Gmail dispatch | Implemented, synthetic verification | Persisted intent and existing adapters remain in use. Lever's confirmed receipt advances the application. Gmail acceptance requires separate application reconciliation. Unknown outcomes prevent automatic replay. [Controlled Lever](../lever-postings-submission.md) · [Gmail](../gmail-connection.md). |
| Bulk evidence intake and review | Implemented for operator-selected local files | Preview shows digest, source, privacy and duplicates. Atomic classified import persists provenance and keeps individual source passage review and verification. Restricted files, including confidential SwarmLens reports, stay excluded. Remote GitHub import and automatic claim extraction across a batch remain open. [Evidence inventory](../operations/EVIDENCE_INVENTORY.md). |
| PDF compatibility | Existing bounded extractor and tested exports retained | PyMuPDF is deferred pending compatible distribution or commercial licensing. MIT-licensed `pdfminer.six` is an alternative subject to extraction and provenance acceptance. [Licensing ADR](../decisions/ADR-0038-pdf-extractor-licensing.md). |
| Unattended browser submission | Unimplemented | Candidate-operated forms, separately confirmed Lever/Gmail paths, and manual fallback are the supported choices. Expanding unattended dispatch requires an accepted FR-37 consent policy and a permitted site contract. |
| Owner upgrade and rollback | Runbook prepared, isolated migration and recovery evidence tracked | The owner archive at `6bd6781` and schema `0020_profile_revisions` are preserved. The automation candidate uses `0025_lever_dispatches`. A schema-changing owner rollout is separate. [Windows runbook](../operations-deployment.md). |

### External verification and authorization

| Check | Disposition |
| --- | --- |
| Groq authentication | Verified through the prior read-only model list. |
| Groq inference | Awaiting separate approval for one synthetic structured request and a USD 0.01 ceiling. |
| Employer application | Awaiting an exact approved sandbox or employer test posting and approved synthetic fields. |
| Gmail connection and delivery | Awaiting an approved Google test OAuth account and exact recipient for one message. |
| Hosted CI and owner rollout | Pending a gated release candidate and backed-up rollout. Existing Fieldwork CI applies to the published Fieldwork commit. |

[Exact live-test requests](LIVE_TEST_AUTHORIZATIONS.md) · [Release blockers](BLOCKERS.md#december-4-delivery-and-evidence-closure).

## December 4 continuation

The new local candidate keeps migration `0025_lever_dispatches`. Frozen source `da83ef13f555` passed the local regression, Windows service and browser harness, encrypted recovery and legacy upgrade rehearsal. The following outcomes are scoped to development and synthetic evidence unless a live check is named. [Exact verification](EVIDENCE.md#december-4-integration-continuation).

| Capability | Status | Implementation and verification | Remaining boundary |
| --- | --- | --- | --- |
| Hosted API key setup | SYNTHETIC_VERIFIED | `start-workspace.ps1` and `AiView.tsx` expose opt-in, allowlisted key loading and setup instructions. Verified by the launcher and AI component tests. | Keep the local file private. The owner archive predates the new switch. |
| Groq connection | LIVE_VERIFIED | The earlier model-list request authenticated with the owner's key using `provider_connection.py`. [Verified request](EVIDENCE.md#december-4-final-frozen-verification-and-groq-reconnection). | One sanitized inference test requires a separately approved spend limit. |
| Gemini, OpenAI, Anthropic and Ollama | SYNTHETIC_VERIFIED | Credential loader and adapter tests cover local contracts, validation and faults. | Live keys or local Ollama runtime and model remain unavailable. |
| Evidence inventory | SYNTHETIC_VERIFIED | `evidence_inventory.py` supports per-project manifest scope, changes, safe selection and verified-byte recheck. `test_evidence_inventory.py` exercises restart and stale-file cases. | Selected uploads and fact verification use Evidence Library. Bulk claim review and approved employer-source import remain open. [Inventory instructions](../operations/EVIDENCE_INVENTORY.md). |
| PDF ingestion | PARTIAL | `document_parser.py` versions extraction. New uploads reject metadata-only and unsupported PDFs. Saved previews replay the recorded version and check the stored hash. `test_candidate_profile_parser_api.py` exercises supported, compressed, blank and legacy PDFs. | Independent review rejected the experimental ASCII85 decoder after reproducing lost and unrendered text. The supported subset retains the existing streams. PyMuPDF licensing and positional, multicolumn and OCR extraction remain open. |
| Local Autopilot | SYNTHETIC_VERIFIED | `local_campaign.py`, `preparation.py` and `AutopilotView.tsx` link the exact packet to its originating draft. The local validation action reevaluates FR-37 and returns the current reason for action. Campaign and Approval tests cover revocation and evidence retirement. | Separately review and approve the packet. Preparation still lacks automatic editor recovery of an unfinished selection after a page reload. |
| Controlled Lever dispatch | SYNTHETIC_VERIFIED | `lever_dispatch.py` and `test_lever_dispatch_workflow.py` cover intent, receipt and replay with isolated transport. | Live dispatch requires an employer-controlled global posting, its credential, approved fields, and exact permission. |
| Gmail dispatch | SYNTHETIC_VERIFIED | `gmail_dispatch.py` and the native Gmail tests cover confirmation, late revocation, and duplicate handling on synthetic transport. | Live OAuth and delivery require an authorized OAuth client, account and explicit recipient. |
| General browser submit | MISSING | Unsupported websites use manual handoff. | Implement and verify an explicitly permitted form family using an authorized test destination. Autonomous dispatch remains held at the FR-37 boundary. |
| Owner rollout and hosted CI | BLOCKED | The stored Fieldwork archive identifies `6bd6781`. Owner PostgreSQL and Redis were stopped and port 8000 had no listener at the final inspection. | A migrated owner deployment needs a separately authorized, backed-up rollout and exact-commit CI. |

### ATS submission support

The mounted Source Registry reports supported actions separately from each board's live access status. The displayed capabilities confer no permission. Source terms and board authorization are checked before reading, and application consent is checked independently before dispatch.

| Provider | Hire-Steward reads and previews | Hire-Steward submission | Provider requirements |
| --- | --- | --- | --- |
| Greenhouse | `PUBLIC_READ`, `PUBLIC_FORM_PREVIEW` | `MANUAL_ONLY` | An API submission uses the employer's Job Board credential. The integrator must validate all required fields before sending. [Job Board contract](https://docs.greenhouse.io/job-board.html#submit-an-application). |
| Lever global | `PUBLIC_READ` | `AUTHORIZED_API_SUBMIT` for the supported basic form on a permitted exact posting. Manual fallback is available. | An employer Super Admin issues the submission key. Public postings do not expose custom questions. [Postings API](https://github.com/lever/postings-api#apply-to-a-job-posting). |
| Ashby | `PUBLIC_READ` | `MANUAL_ONLY` | The public postings API is separate from the application API, which requires the organization's `candidatesWrite` grant. [Public postings](https://developers.ashbyhq.com/docs/public-job-posting-api) · [Application contract](https://developers.ashbyhq.com/reference/applicationformsubmit). |
| Other boards | Manual intake | `MANUAL_ONLY` when the candidate can complete the form on its own site | Login, CAPTCHA and additional attestations stay with the operator. |
| Fixtures | Synthetic fixtures | `UNSUPPORTED` for external actions | Isolated verification only. |

### Proposal for campaign authorization

Keep exact-packet review as the default. A future change could allow the operator to authorize a narrowly scoped campaign against a single supported form and a fixed employer destination. The authorization would record the approved data fields and materials, initial disclosure preview, attempt caps, deadline, and a revocable revision. Every queued dispatch would persist and recheck the revision, exact destination, packet, eligibility and current evidence before egress. Form changes, uncertain legal or employment answers, new data fields, changed materials, stale evidence and unknown receipts would stop that item for review. Uncertain dispatches would keep their durable claim and would need reconciliation before any retry. Email would retain separate human confirmation. This proposal requires explicit FR-37 approval before any change to the current review requirement.

## Previous December 4 baseline

The published Fieldwork base is `6bd678159abcd9763de10fb74e54727fe6d85d84`. The previously verified development baseline was `bd9846704b61` at `0023_gmail_dispatches`. This pass retained the entire working tree and extends the development schema through `0025_lever_dispatches`. The installed owner archive is separate. Its last verified schema is `0020_profile_revisions`. On December 4, the owner PostgreSQL and Redis containers were stopped and port 8000 refused the readiness request.

| Workstream | Current capability and release boundary |
| --- | --- |
| Credential management | Configurable process or private file credentials with explicit metadata checks for five providers. The owner's Groq key passed the live metadata check. Groq inference requires separate authorization. Other hosted providers and installed Ollama have no new live verification. |
| Drafts and answers | Local verified-evidence drafting and reuse consent. The Groq workbench projection is an individually approved public ranking input. Free-form hosted candidate tailoring and private evidence transfer remain outside the implemented workflow. |
| Evidence | Bounded CLI inventory and private hash comparison, existing evidence upload and active-source review. This pass created no owner evidence records. Company permission and candidate attribution review are open. |
| PDF parsing | A legal octal escape regression was repaired and verified with a two-page PDF. Existing extraction remains in use. PyMuPDF needs a documented licensing path and extraction versioning before transition. |
| Candidate policy | Fresh settings have remote INR 25,000 and on-site/hybrid INR 30,000 monthly floors, a 14-day similar-posting cooldown and an optional cap. Migration preserves legacy explicit thresholds for operator review. Missing pay still requires review. Employer eligibility and notice-period declarations must be confirmed from user-owned facts. |
| Discovery and local orchestration | The local campaign can queue authorized discovery and automatically follow with the existing scan, matching, policy and grounded draft steps. A stopped campaign fences subsequent reads and queued continuations for that run. A delayed provider continuation can add postings after the bounded daily scan. Those postings can enter a later scan. |
| Application readiness | Immutable packet, evidence and compensation checks, user review and separate approval. FR-37 requires review of the exact packet before authorization. |
| Employer dispatch | Official global Lever Postings API through a controlled, explicitly confirmed form and employer-issued key. A durable claim precedes one send. A valid receipt updates the tracker. Uncertain outcomes require reconciliation. Live controlled dispatch is pending employer authorization, credentials and an approved destination. |
| Other ATS channels | Greenhouse preview and the public discovery paths remain available for approved boards. Greenhouse and Ashby submission, and site-specific Playwright submission and CAPTCHA flows, remain open. Unapproved sites use manual handoff. |
| Gmail | Local OAuth transport and individually confirmed sending. An authorized Google test client and controlled recipient are required for a real verification. A send-only scope supports manual reconciliation. |
| Deployment | The prior Fieldwork SHA has hosted CI. This development tree has no new published SHA or rollout. All newer migrations and external workflows use isolated test data only. |

The final isolated Windows regression passed on `18e3af655992`. The Groq metadata result is live provider evidence. No live application, email or inference was performed. [Final evidence and timings](EVIDENCE.md#december-4-final-frozen-verification-and-groq-reconnection).

## Evidence inventory

- **Company work reports.** The specified root exists. Company permission for this personal evidence store is unverified. The reports stay quarantined and their contents were not opened.
- **Public GitHub.** The GitHub connector located five public repositories and read their READMEs. The associated author account matched the supplied public account for each of the four selected commits below. Those commits provide bounded contribution evidence. Broader authorship, metrics and deployment claims still require candidate verification.
- **Personal projects.** The local CLI preview inspected 5,000 entries and found 43 candidate documents, 12 of them duplicate candidates. It hashed 533,187 bytes and counted one unavailable entry. The entry cap was reached. The counts-only output contained no filenames, document text or hashes. No inventory was copied into the owner evidence store. [Private inventory instructions](../operations/EVIDENCE_INVENTORY.md).

| Public artifact | README describes | Recent commit examined |
| --- | --- | --- |
| [Hire-Steward](https://github.com/faais-k/Hire-Steward) | FastAPI, PostgreSQL, Redis and a React/TypeScript workbench | [5b44854](https://github.com/faais-k/Hire-Steward/commit/5b44854a3df029601791dc42f1c585700fc69ad4) |
| [Profile README](https://github.com/faais-k/faais-k) | Public portfolio and technologies the account owner describes | User-declared profile evidence |
| [Enquiry Assistant](https://github.com/faais-k/Enquiry-Assistant) | React, n8n and Gemini course enquiry workflow | [157e70d](https://github.com/faais-k/Enquiry-Assistant/commit/157e70d75ec36cab425a4d11c4a818becec26470) |
| [Job Posting Classifier](https://github.com/faais-k/Fraudulent-Job-Posting-Classifier) | Python text classification using scikit-learn and TF-IDF | [d39a4ac](https://github.com/faais-k/Fraudulent-Job-Posting-Classifier/commit/d39a4ac95a16b49d924bc30c94b90f1dad0fdeaf) |
| [Interview Simulator](https://github.com/faais-k/Multimodal-AI-interview-sim) | FastAPI, React and multimodal interview evaluation | [c04fbaf](https://github.com/faais-k/Multimodal-AI-interview-sim/commit/c04fbafb53bd44e15ed60d9707697605b40f09f1) |

### Source-linked public contribution review

The GitHub API returned the following commits with the public author account `faais-k`. Use these as candidate claims to review before mapping them to active evidence. The records establish the contents of those changes. Metrics, production operation and wider project ownership need their own evidence.

| Public source | What the selected change supports |
| --- | --- |
| [Hire-Steward engineering report change](https://github.com/faais-k/Hire-Steward/blob/5b44854a3df029601791dc42f1c585700fc69ad4/docs/FINAL_ENGINEERING_REPORT.md#L13) | The account contributed release-verification documentation. The sampled commit changes documentation files. |
| [Enquiry Assistant architecture deck revision](https://github.com/faais-k/Enquiry-Assistant/commit/157e70d75ec36cab425a4d11c4a818becec26470) | The account committed a revision to the architecture deck. The binary patch provides no line-level development attribution. |
| [Classifier model changes](https://github.com/faais-k/Fraudulent-Job-Posting-Classifier/blob/d39a4ac95a16b49d924bc30c94b90f1dad0fdeaf/model.py#L54) | The account made changes to preprocessing and classifier configuration. The selected commit also changes the application, notebook and UI files. |
| [Interview Simulator fallback regression](https://github.com/faais-k/Multimodal-AI-interview-sim/blob/c04fbafb53bd44e15ed60d9707697605b40f09f1/backend/tests/test_ai_gateway.py#L221) | The account added a simulated Groq rate-limit fallback regression. The same commit changes the inference and interview modules. |

No files or facts from this review were written to the owner workspace.

## PDF license decision

PyMuPDF and MuPDF are offered under AGPL or an Artifex commercial license. The checkout has no project license file or an approved commercial grant. Confirm the licensing path for this public project before adding the dependency. The existing saved-document preview regenerates text and checks the original normalized hash. A successful parser change must introduce an extraction version for new uploads and preserve the old path for existing evidence. [PyMuPDF licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) · [Artifex licensing](https://artifex.com/licensing).

## Docker retention

The read-only inventory identified eight existing project containers, including the original owner PostgreSQL and Redis containers and six prior fixtures. They were stopped at inspection. The exact existing identities were preserved and no existing container, image or volume was removed. [Docker ownership and mount inventory](LIVE_AUTOMATION.md#docker-inventory-and-retention).
