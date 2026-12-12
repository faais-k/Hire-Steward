# Final product build report

**PARTIALLY READY — SPECIFIC BLOCKERS**

The controlled local application is runnable and verified. Candidate-manual mode starts and runs without provider credentials. A new approved public board and separately authorized provider test are still needed for genuine external evidence. The local extension is bounded to one synthetic form contract. This phase used targeted tests and an actual Windows browser journey. Existing hosted acceptance belongs to the unchanged base `c29299be95d9aafea5b7547e44bf5799b0dbc619`.

## Candidate identity

- Branch `codex/hire-steward-final-product-build-2026-12-12`.
- Implementation `86875cde096e6ce7179ea9619eec7f75dde5ca57`, tree `42dcf2608a26f9df9a8c763c2bae616d365182c9`.
- Migration head `0029_integration_connections`. Both fresh manual profiles migrated on native PostgreSQL 18.4. No schema change was added.
- The final report and progress ledger are a documentation-only closeout. Source and implementation identity can be checked independently of that commit.
- [Owner manual E2E playbook](OWNER_MANUAL_E2E_PLAYBOOK.md) · [ADR-0051](../decisions/ADR-0051-controlled-manual-workspaces.md).

## Delivered behavior

| Scope | Implementation and result |
| --- | --- |
| Stage 4 · controlled managed browser | Reused strict loopback browser execution, exact posting and materials, form preview, durable claim and receipt settlement. Added a separately started synthetic employer with a real multipart receiver and persisted PDF hashes. The existing interactive session-resume case remains covered. Hosted employer form disclosure contracts and production browser egress remain unavailable. |
| Stage 5 · local extension | Added an unpacked MV3 build, one-use pairing and disconnect with browser session storage, exact workbench and target validation, and a bounded current-tab contact-field mapper. The extension provides a manual final-action path. Candidate selection of the reviewed PDFs remains manual. No native host registration or signed distribution was performed. |
| Stage 6 · workflow | Autopilot now links to source and policy settings, shows loading and allows a same-day scan in a new revision after Stop. Active-revision scan deduplication, FR-37 review and the shared ledger remain in force. The real worker drives stored discovery, match, policy, preparation and authorized synthetic settlement. |
| Stage 7 · sources | Reused Greenhouse, Lever and Ashby public board readers, exact startup board scope, existing authorization UI and original observations. The new Controlled fixture is labeled synthetic and hides its nominal provider URLs in opportunities. Manual mode starts empty with read-only provider exposure enabled only for exact operator-supplied board flags. Manual intake remains available with unverified-source labels. New partner contracts and extractor adapters remain open. |
| Connections | Gmail connection is available from Settings alongside the delivery permission controls. Lever explains employer credential ownership and exact posting review. Existing preview, token lifecycle, revocation, ledger and uncertainty behavior remain in use. The manual launcher disables credentialed sending. Google OAuth and employer acceptance require independently authorized provider validation. |
| Stage 8 · local operation | `start-manual-e2e.ps1` provisions persistent private native PostgreSQL, isolated evidence, vector and temporary paths, an application worker and a loopback server. `-Setup` installs dependencies and builds the UI and unpacked extension. `-CheckOnly` diagnoses prerequisites and port conflicts. PostgreSQL task polling keeps these profiles independent of Docker and Redis. |

The first delegated database startup exposed inherited Windows pipes. Logging PostgreSQL tools to the private profile and separating their process group allowed startup and orderly shutdown. An early smoke exposed that the fixture needed its exact board allowlist even with live discovery disabled. The final Controlled profile keeps that exact allowance for proof verification and scans stored postings without public requests.

## Executed checks

| Check | Evidence |
| --- | --- |
| Focused backend | 76 passed, 44 intentionally deselected, exit 0. Exercised campaign revision resume, source permissions, receipt replay, lost receipt, campaign Stop, and synthetic interactive resume. Selection used `-m 'not postgres'` with a targeted interactive filter. |
| Build and frontend | Lock verification, compilation, TypeScript, Vite production build, Node syntax checks, unpacked extension packaging, and 13 targeted Vitest cases passed. |
| Windows first run | The exact `-CheckOnly` and `-Setup` commands ran with the existing offline dependency caches. Controlled and Manual profiles reached readiness on their separate databases. Manual mode rendered an empty Opportunities list and unavailable delivery connections at a 390-pixel viewport. |
| Controlled journey | Chromium opened the real workbench. Autopilot prepared the seeded posting from its verified Python evidence. The candidate action recorded the exact review and approval. The production Playwright worker sent one multipart POST with both PDFs. The synthetic receiver returned a stored receipt and held its count at one. Pipeline showed Applied after reload. |
| Extension | Loaded the unpacked build in a fresh Chromium profile. The real workbench accepted its one-use pairing code, opened the exact fixture and disconnected without POST. The same field mapper populated synthetic contact fields and refused a changed action when invoked by the smoke harness. The final Chrome toolbar click and attachment selection remain owner manual checks. |
| Restart and safety | Verified the receiver count and Pipeline status after stopping the app and its PostgreSQL cluster and reopening the same named profile. The existing Stop, unknown-outcome and duplicate paths passed the targeted backend selection. No owner database, profile, Docker volume, source credential or installed Fieldwork asset participated. |

The browser proof is the focused local smoke recorded in `test-results/manual-product-final-ui-smoke.log` in the primary checkout. Browser source navigation was restricted to the isolated application and form. The discovery provider response in Controlled mode was supplied in-process. The receiver and production dispatch were actual HTTP and durable state.

## External and deferred checks

- A genuine live discovery-to-handoff journey still needs a named owner-approved public board in Manual mode. No live board fetch was used for this build's acceptance.
- Hosted managed browser and extension assistance require an exact authorized form contract covering disclosures, attachments, human-only actions and receipt semantics. Unqualified sites retain the official manual handoff.
- The extension pilot supports synthetic contact filling only. Real job reading and intake remain in the workbench, and the owner selects attachments and records any actual manual outcome.
- Gmail delivery and employer API submission require an approved account or employer credential, exact recipient or posting, and separate consent. The existing deterministic preparation path requires no paid AI.
- Complete Windows/Linux regression, exact-commit hosted CI, Compose, signed distribution and owner rollout are deferred to their separate QA and approval gates.

## Exact implementation manifest

- `.gitignore`
- `backend/app/api/routes/job_discovery.py`
- `backend/app/services/local_campaign.py`
- `backend/tests/unit/test_local_campaign.py`
- `backend/manual_e2e/__init__.py`
- `backend/manual_e2e/__main__.py`
- `backend/manual_e2e/synthetic_employer.py`
- `docs/codex-execution/OWNER_MANUAL_E2E_PLAYBOOK.md`
- `docs/decisions/ADR-0051-controlled-manual-workspaces.md`
- `extension/manifest.json`
- `extension/popup.css`
- `extension/popup.html`
- `extension/popup.js`
- `extension/worker.js`
- `frontend/src/App.tsx`
- `frontend/src/__tests__/BrowserApplicationPanel.test.tsx`
- `frontend/src/components/BrowserApplicationPanel.tsx`
- `frontend/src/components/ControlledExtensionHandoff.tsx`
- `frontend/src/components/DeliveryConnections.tsx`
- `frontend/src/components/GmailConnectionPanel.tsx`
- `frontend/src/types/index.ts`
- `frontend/src/views/AutopilotView.tsx`
- `frontend/src/views/SettingsView.tsx`
- `scripts/build-extension.mjs`
- `start-manual-e2e.ps1`
