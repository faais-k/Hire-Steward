# Hire-steward — Product and Engineering Documentation

**Status:** Local-first, single-user workbench. See the [current release checkpoint](docs/codex-execution/STATUS.md).
**Deployment target** — FastAPI, React and TypeScript, PostgreSQL, Redis task delivery, and persistent local Chroma. The Hire-Steward workbench registers 15 views, including Auto Apply. The installed Fieldwork release has 14 views.
**Primary objective:** A reliable, explainable, privacy-conscious job discovery, candidate profile, tailoring, and application tracking workbench with dry-run simulation, safe data portability, and deterministic safety gates.
See [measured audit evidence](docs/EVIDENCE.md) for the audit branch checks and [execution history](docs/codex-execution/EVIDENCE.md) for prior milestones.

## Capability Status Vocabulary & Truthful Boundary Summary

In accordance with Section 7 of the Master Engineering Specification, system capabilities are classified under the authoritative status vocabulary:

| Capability Area | Status | Operational Note |
| :--- | :--- | :--- |
| **Candidate Profile & Preferences** | `IMPLEMENTED_AND_VERIFIED` | Local profile data and settings are persisted. Verification uses isolated candidate fixtures. |
| **Document Parsing & Evidence Provenance** | `IMPLEMENTED_AND_VERIFIED` | Binary SHA-256 storage, decompression safety, byte-span provenance, user review state machine. |
| **Deterministic Compensation Gating** | `IMPLEMENTED_AND_VERIFIED` | Fail-closed: unverified evidence requires review; confirmed unpaid or below-floor jobs blocked. |
| **Similar-posting cooldown** | `IMPLEMENTED_AND_VERIFIED` | Fresh settings use 14 days for substantially identical postings from the same employer. Existing explicit values are preserved. |
| **Submission Planning & Hash Freezing** | `IMPLEMENTED_AND_VERIFIED` | SHA-256 packet hashing, verified reviewed resume and cover letter requirements. |
| **Dry-Run ATS Simulation** | `IMPLEMENTED_AND_VERIFIED` | Idempotent simulated dispatch, persistent receipts in ApplicationAttempt table, zero external egress. |
| **Application Tracking & Lifecycle** | `IMPLEMENTED_AND_VERIFIED` | Saved → Ready for Review → Applied → Interviewing → Offer/Rejected with audit trail. |
| **Answer Bank & Granular Consent** | `IMPLEMENTED_AND_VERIFIED` | `reuse_consent` defaults to False; opt-in enforcement across AI and preparation workflows. |
| **Data Portability & Import/Export** | `IMPLEMENTED_AND_VERIFIED` | Versioned JSON archive export and transactional import with rollback protection. |
| **Manual User Job Intake** | `IMPLEMENTED_AND_VERIFIED` | Immediate parsing, scoring, and matching for user-provided job descriptions and URLs. |
| **Job Discovery (Greenhouse, Ashby, Lever)** | `DISABLED_PENDING_APPROVAL` | Read-only adapters implemented and verified via mock HTTP contracts; live sync disabled pending user-configured employer handles. |
| **External AI Providers (Groq, Gemini, Anthropic, OpenAI)** | `IMPLEMENTED_NOT_FULLY_VERIFIED` | Groq accepted a live model-list request. Hosted inference requires separate approval. Other hosted adapters have local transport coverage. |
| **Local Autopilot** | `IMPLEMENTED_AND_VERIFIED` | Approved-board discovery, matching, policy and grounded draft preparation lead to exact-packet review. |
| **Controlled Lever and Gmail dispatch** | `IMPLEMENTED_NOT_FULLY_VERIFIED` | Explicit packet and channel confirmation, durable intent, and uncertainty handling have synthetic coverage. A controlled employer posting or approved email recipient is required for live acceptance. |

## Start here

1. [`docs/project-requirements-document.md`](docs/project-requirements-document.md) — what to build, for whom, features, scope, and measurable outcomes.
2. [`docs/architecture.md`](docs/architecture.md) — system boundaries, flows, components, deployment, and proposed repository structure.
3. [`docs/rules.md`](docs/rules.md) — engineering standards, dependency policy, AI boundaries, reliability, and prohibited shortcuts.
4. [`docs/phases.md`](docs/phases.md) — implementation phases, dependencies, gates, and acceptance criteria.
5. [`docs/design.md`](docs/design.md) — visual design system, tokens, typography, interaction states, and accessibility.
6. [`docs/memory.md`](docs/memory.md) — project status, completed decisions, current work, blockers, and next actions. Update this after meaningful changes.

## Supporting specifications

- [`docs/data-model.md`](docs/data-model.md) — proposed entities, important fields, constraints, and indexing approach.
- [`docs/ai-spec.md`](docs/ai-spec.md) — provider routing, extraction, matching, confidence, prompt-injection boundaries, and evaluations.
- [`docs/application-safety-policy.md`](docs/application-safety-policy.md) — eligibility gates, application state machine, consent, submissions, email, CAPTCHA, and legal declarations.
- [`docs/job-discovery-sources.md`](docs/job-discovery-sources.md) — per-source permissions, checkpoints, deduplication, backfill, rate limits, and provider capability checks.
- [`docs/api-spec.md`](docs/api-spec.md) — proposed internal API shape and response/error contracts.
- [`docs/security-privacy.md`](docs/security-privacy.md) — threat model, secrets, sensitive data, audit trail, and retention.
- [`docs/testing-evaluation.md`](docs/testing-evaluation.md) — quality strategy, fixtures, metrics, adversarial tests, and release gates.
- [`docs/operations-deployment.md`](docs/operations-deployment.md) — Docker Compose, configuration, backup, restore, upgrades, and recovery.
- [`docs/export-import.md`](docs/export-import.md) — portable, versioned export/import contract.
- [`docs/observability-and-cost.md`](docs/observability-and-cost.md) — run logs, AI usage, quotas, costs, alerts, and dashboards.
- [`docs/decisions/`](docs/decisions/) — architecture decision records (ADRs).

## How to interpret this pack

- **Confirmed requirement** means a decision agreed in product discussions.
- **Proposed default** means an explicit starting point that should be tested and may be changed deliberately.
- **Needs verification** means the team must validate the fact against the selected provider, terms, live behavior, or measured benchmark before relying on it.
- **Release gate** means a condition that must pass before moving to the next stage.

The workbench supports manual handoff and local recording of an employer confirmation. Its controlled Lever channel requires an employer-issued credential, a permitted exact posting, and candidate review and approval of the frozen packet. Gmail requires individual confirmation. Public polling, hosted ranking and external dispatch are separately enabled. [Release checkpoint](docs/codex-execution/STATUS.md) · [Windows operations](docs/operations-deployment.md).

## Current implementation status and defect remediation

Hire-Steward runs as an offline-first modular monolith with PostgreSQL as the workspace system of record. SQLite supports local test fixtures. Chroma stores the rebuildable vector index for local search. The following records describe implemented paths. The [completion matrix](docs/PRODUCT_COMPLETION_MATRIX.md) records their verification scope and remaining requirements.

1. **Answer Bank Consent Enforcement (P0):** Reusable responses strictly require opt-in consent (`reuse_consent=True`, default `False`). AI question answering, submission plan generation, and manual handoffs filter for consented answers only (`consent_only=True`). Answer revocation and version histories remain immutable.
2. **User Settings Persistence Decoupling (P1):** Search policies, compensation minimums, daily caps, and cooldowns are stored in a dedicated `user_settings` table (Alembic migration `0007_user_settings`). Candidate profile updates never overwrite or erase user search policies.
3. **Data Portability Integrity & Complete Restoration (P0):** Import bundles require valid SHA-256 checksums matching the bundle payload. Collision detection previews existing facts and settings. Commit operations execute inside an atomic database transaction with complete rollback on failure, restoring profiles, settings, candidate facts, consented answers, and tracked applications.
4. **Deterministic Submission Eligibility (P0):** Submission plans and ATS dry-run simulation enforce verified compensation (`is_compensation_eligible`) and cooldowns (`is_cooldown_clear`) without hardcoded overrides. Tailored drafts strictly fail closed (`422 APPLICATION_MATERIALS_INCOMPLETE`) rather than outputting generic ungrounded template text.
5. **Candidate Evidence Workflow & Parser Hardening (P1):** Document parser features strict decompression-bomb protection (20 MB uncompressed cap on DOCX and PDF) and detects scanned-only PDFs (`OCR_REQUIRED`). Candidate facts persist with document provenance and support user review (`POST /api/v1/facts/{id}/verify` and `POST /api/v1/facts/{id}/reject`).
6. **Honest AI Status & Zero Fabrication (P1):** AI & Usage reports the selected mode and whether live inference is authorized. Question responses without supporting facts return empty answers with explicit `evidence_gaps` rather than fabricated career claims.
7. **Source Registry Safety (P1):** Source updates require verified read-only capability and documented terms review (`TERMS_REVIEW_REQUIRED`). Live web scraping remains strictly disabled.
8. **UI integration:** Browser and API verification are recorded by layer in [execution evidence](docs/codex-execution/EVIDENCE.md).

The API binds to loopback when run with the commands below. `/health` reports process liveness; `/ready` checks database connectivity, the complete required table and column shape, current Alembic migration heads, and a valid migrated compensation-preference row. The local same-origin write check is not authentication and does not make remote exposure safe.

## Local development setup

### Frontend Development & Build Workflow
```powershell
# Typecheck TypeScript (strict mode)
npm --prefix frontend run typecheck

# Run Vitest component tests
npm --prefix frontend run test

# Compile production bundle for FastAPI serving (dist/)
npm --prefix frontend run build

# Start Vite HMR dev server (proxies to FastAPI on 127.0.0.1:8000)
npm --prefix frontend run dev
```


Follow the [Windows installation and operations runbook](docs/operations-deployment.md#4-local-database-and-api-commands) to configure Compose, migrate PostgreSQL, build the frontend, and start the API. The runbook also covers isolated tests, storage, and startup checks.

## Core principles

1. Correctness and consent beat application volume.
2. Eligibility and safety gates run before ranking can authorize an action.
3. Missing evidence is `unknown`, not automatically `false` and not permission to invent a fact.
4. Every consequential action is attributable, reviewable, and reconciled against external evidence.
5. Start simple, measure bottlenecks, and scale only where data demonstrates a need.
6. Company-owned material is confidential; this repository should contain only authorized concepts and original implementation. Do not copy proprietary code, secrets, or internal data into Hire-steward without explicit authorization.

## 14-Screen Workbench Architecture & Local Execution

Hire-Steward provides a comprehensive, responsive local workbench mounted directly from the FastAPI modular monolith:

1. **Overview Dashboard** (/): High-level system vitals, pipeline metrics, candidate completeness meter, and recent activity feed.
2. **Job Discovery Workbench** (/workbench): Deterministic evidence-backed job matching, multi-criteria filtering, score tiering, and manual opportunity intake.
3. **Application Pipeline**: Kanban-style status tracking through the validated state machine (SAVED → PREPARING → READY_FOR_REVIEW → APPLIED → INTERVIEWING).
4. **Application Preparation**: Tailored resume and cover letter synthesis strictly grounded in active verified candidate evidence.
5. **Candidate Profile**: Structured profile manager with completeness scoring and field recommendations.
6. **Evidence Library**: Multi-format document parser (.txt, .md, .docx, .pdf), candidate facts table, and byte-span provenance links.
7. **Interview Answer Bank**: Versioned reusable Q&A responses with explicit reuse consent and revocation.
8. **Job Source Registry**: Verified read-only source adapters with rate-limiters and safety guardrails.
9. **AI & Usage Headroom**: Budget tracking with hard spend limits, provider mode selection (OFFLINE_MOCK), and zero secret exposure.
10. **Search Policies & Settings**: Minimum compensation floor (INR), daily submission caps, same-company cooldowns, and workplace preferences.
11. **Data Portability & Backup**: Safe JSON export conforming to hire-steward-export-v1 with secret scrubbing and atomic commit restore.
12. **Activity Log & Audit Feed**: Chronological, immutable audit timeline of all state transitions and system events.
13. **System Health & Diagnostics**: Operational diagnostics, database status, evidence storage availability, and loopback verification.
14. **Interview Prep**: Local rehearsal prompts, deterministic rubric feedback, and saved practice history.

### Running the Workbench Locally

After the API passes the readiness check, open the [local workbench](http://127.0.0.1:8000/workbench). Follow the [workbench check](docs/operations-deployment.md#workbench-check) for a first-run walkthrough.
