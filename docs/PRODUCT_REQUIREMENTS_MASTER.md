# Master Product Requirements Specification: Hire-Steward

**Document Version:** 1.0.0-canonical
**Product Name:** Hire-Steward (Machine-safe metadata: `hire-steward`)
**Architecture:** Typed Modular Monolith (FastAPI + PostgreSQL 17.11 + React 18 / TypeScript Strict Mode / Vite SPA)
**Authoritative Reference Specifications:** `AGENTS.md`, `docs/project-requirements-document.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/api-spec.md`, `docs/ai-spec.md`, `docs/application-safety-policy.md`, `docs/job-discovery-sources.md`, `docs/security-privacy.md`, `docs/testing-evaluation.md`, `docs/export-import.md`, `docs/observability-and-cost.md`, ADR-0001 through ADR-0021.

---

## 1. System Foundation & Operational Invariants

1. **System of Record Invariant:** PostgreSQL 17.11 is the canonical transactional system of record across 28 public tables and 12 Alembic revisions (0001–0012). No synthetic data or unverified claims may pollute the user database (`jobpilot_workspace`). Automated tests must connect exclusively to disposable schemas in `jobpilot_test` or `jobpilot_e2e`.
2. **Local-First Threat Model & Host Isolation:** The system operates strictly as a single-user local-first application bound to loopback addresses (`127.0.0.1`, `::1`). External network requests, automated live ATS submissions, web scraping of anti-bot protected sites, unapproved paid AI inference, and live email transmissions are strictly forbidden (`NOT_APPLICABLE_BY_DESIGN` / `MANUAL_ONLY`).
3. **Deterministic Compensation Policy:** Publicly supplied or model-generated compensation figures are classified as unverified. Evaluator gates enforce a hard minimum floor (defaulting to INR 100,000/year / 1 LPA), reject unpaid/volunteer roles unconditionally, and fail closed to `REVIEW_REQUIRED` on ambiguous ranges. AI cannot override policy gates.
4. **Candidate Truth & Provenance Invariant:** Candidate facts extracted from documents must maintain coordinate-level provenance (byte spans for text; sheet/row/col/cell for spreadsheets) back to immutable content-addressed blobs. Unverified evidence is never automatically trusted, and parsing errors never delete accepted facts.
5. **Decoupled Submission Safety:** Application packets freeze resume markdown, cover letter markdown, answers, and SHA-256 hashes into an immutable `SubmissionPlan`. The state vocabulary strictly decouples `SubmissionPlan.review_state == "USER_REVIEWED"` from `Application.review_approval_state == "APPROVED"`. Replay caches are guarded by a 4-gate invalidation engine.

---

## 2. Core Feature Inventory (Requirements R1 through R6)

### Requirement R1: Canonical Persistence, Architecture Baseline & Evidence Ingestion (Milestone M1)

#### FR-01: Master Product Baseline
- **Milestone:** M1
- **Description:** Unified master specification cataloging all 48 core capabilities, 12 discovered features, 22 edge cases, acceptance criteria, and completion states across the application.
- **Authoritative Sources:** `docs/project-requirements-document.md`, `docs/phases.md`, `docs/PRODUCT_REQUIREMENTS_MASTER.md`
- **Acceptance Criteria:**
  - Complete enumeration of all functional capabilities with zero placeholders or omissions.
  - Full traceability to accepted ADRs (ADR-0001 through ADR-0021) and schema definitions.
  - Clear mapping of milestone dependencies (M1 through M5, E2E, FINAL).
- **Failure Modes:** Incomplete requirements inventory; missing edge case definitions; desynchronization between requirements and test suites.
- **Security & Privacy Invariants:** Prevents scope creep and ensures no requirements bypass human safety boundaries.

#### FR-02: Candidate Profile Onboarding
- **Milestone:** M1
- **Description:** Multi-section candidate profile onboarding engine capturing identity, headline, summary, contact info, work experience, education, projects, skills, and certifications with completeness scoring.
- **Authoritative Sources:** `docs/data-model.md` §2.1, `docs/api-spec.md` §3, `backend/app/db/models.py` (`CandidateProfileModel`)
- **Acceptance Criteria:**
  - Structured Pydantic schema validation for all candidate sections.
  - Deterministic profile completeness score calculated between 0% and 100%.
  - Profiles persist to PostgreSQL with updated timestamp and revision history.
- **Failure Modes:** HTTP 422 on invalid schema fields; partial profile save failure rolls back transaction.
- **Security & Privacy Invariants:** Candidate contact details and PII remain isolated to local storage; never transmitted to third parties without consent.

#### FR-03: Candidate Evidence Ingestion
- **Milestone:** M1
- **Description:** Safe, streaming multi-format document parser supporting PDF, DOCX, TXT, Markdown, CSV, and OpenXML XLSX formats with strict resource bounds.
- **Authoritative Sources:** `docs/project-requirements-document.md` §5 (FR-01), ADR-0021, `backend/app/services/document_parser.py`
- **Acceptance Criteria:**
  - Ingests files up to 10 MiB raw payload; caps expanded archive payloads at 20 MiB to prevent decompression bombs.
  - Zero external dependencies for CSV and OpenXML XLSX parsing.
  - Extracted text preserved in UTF-8 encoding alongside original binary payloads.
- **Failure Modes:** HTTP 413 on file size exceeding 10 MiB; HTTP 422 on corrupted zip/xml or malformed headers; rolls back transaction on parse crash.
- **Security & Privacy Invariants:** Safe XML parsing disables entity expansion (XXE protection); temporary file buffers deleted immediately upon processing.

#### FR-04: Dual-Blob Content-Addressed Storage
- **Milestone:** M1
- **Description:** Content-addressed dual-blob storage model storing both raw uploaded binary blobs and normalized UTF-8 extracted text blobs keyed by SHA-256 digests.
- **Authoritative Sources:** ADR-0011, `docs/data-model.md` §2.5a, `backend/app/db/models.py` (`CandidateDocumentBlobModel`)
- **Acceptance Criteria:**
  - SHA-256 digest computed and verified for every uploaded binary and extracted text artifact.
  - Duplicate uploads resolve to existing blob records without disk duplication.
  - Storage paths constructed deterministically from digest prefixes.
- **Failure Modes:** SHA-256 mismatch triggers `IntegrityError`; disk write failures roll back DB transaction.
- **Security & Privacy Invariants:** Immutable read-only storage prevents tampering with historical evidence artifacts.

#### FR-05: Coordinate-Level Provenance Tracking
- **Milestone:** M1
- **Description:** Precise coordinate-level citation linking extracted candidate facts back to source documents via byte offsets for text and cell coordinates (`sheet`, `row`, `col`, `cell`) for spreadsheets.
- **Authoritative Sources:** ADR-0011, ADR-0021, `backend/app/services/document_parser.py`, `backend/app/db/models.py` (`CandidateFactEvidenceModel`)
- **Acceptance Criteria:**
  - Text document facts capture `start_byte` and `end_byte` offsets within the extracted UTF-8 blob.
  - Tabular document facts capture `sheet_name`, `row_index`, `column_index`, and alphanumeric `cell_reference`.
  - API returns exact coordinate snippets to verify factual provenance.
- **Failure Modes:** Out-of-bounds byte spans fail validation; missing sheet names fail closed.
- **Security & Privacy Invariants:** Guarantees that every candidate qualification cited in applications is grounded in verifiable evidence.

#### FR-06: Candidate Fact Verification State Machine
- **Milestone:** M1
- **Description:** Explicit lifecycle state machine governing candidate facts: `UNREVIEWED`, `DOCUMENT_SUPPORTED`, `USER_VERIFIED`, `CONFLICTED`, `REJECTED`, and `SUPERSEDED`.
- **Authoritative Sources:** `docs/data-model.md` §2.4, `docs/api-spec.md` §3, `backend/app/db/models.py` (`CandidateFactModel`)
- **Acceptance Criteria:**
  - Newly extracted facts default strictly to `UNREVIEWED` or `DOCUMENT_SUPPORTED`.
  - Only explicit user interaction transitions facts to `USER_VERIFIED` or `REJECTED`.
  - Ingestion re-runs or parsing failures never silently delete or downgrade existing `USER_VERIFIED` facts.
- **Failure Modes:** Invalid state transition raises `InvalidStateTransitionError` (HTTP 409); conflicting facts flag `CONFLICTED`.
- **Security & Privacy Invariants:** Prevents automated systems or AI from hallucinating or self-authorizing candidate claims.

#### FR-07: PostgreSQL System of Record
- **Milestone:** M1
- **Description:** Canonical relational persistence in PostgreSQL 17.11 spanning 28 public tables, 23 SQLAlchemy models, foreign key cascades, and 12 sequential Alembic revisions.
- **Authoritative Sources:** ADR-0002, `docs/data-model.md` §1, `backend/app/db/models.py`, `backend/migrations/`
- **Acceptance Criteria:**
  - All migrations 0001 through 0012 apply cleanly forward and backward in isolated schemas.
  - Foreign key constraints enforce referential integrity across profiles, documents, jobs, and applications.
  - Preflight checks verify test database identity before test execution, failing closed if pointing to `jobpilot_workspace`.
- **Failure Modes:** Connection loss raises `OperationalError`; schema mismatch triggers failed preflight gate.
- **Security & Privacy Invariants:** Multi-layered schema isolation guarantees production/workspace databases cannot be accessed or corrupted by automated tests.

#### FR-08: Durable Database Worker & Queue
- **Milestone:** M1
- **Description:** Database-backed asynchronous background worker with dialect-aware atomic task claiming (`FOR UPDATE SKIP LOCKED` on Postgres; conditional atomic update on SQLite), lease fencing, worker heartbeats, and zombie task reaping.
- **Authoritative Sources:** ADR-0019, `docs/architecture.md` §4.3, `backend/app/services/background_worker.py`, migration `0010_background_tasks.py`
- **Acceptance Criteria:**
  - Tasks claimed atomically preventing concurrent worker double-processing.
  - Worker updates heartbeat every 15 seconds; worker leases fence task execution.
  - Tasks orphaned by crashed workers (>60s heartbeat loss) reaped and reset to `PENDING` up to `max_retries`.
- **Failure Modes:** Task retry exhaustion marks task `FAILED` with captured stack trace; database lock timeout gracefully backs off.
- **Security & Privacy Invariants:** Eliminates external message brokers (RabbitMQ/Kafka) to preserve single-process local-first simplicity and security.

#### FR-09: Timezone-Aware Local Scheduler
- **Milestone:** M1
- **Description:** Local background scheduler executing periodic maintenance, discovery runs, and stale task cleanup at 10:00, 17:00, and 22:00 in the `Asia/Kolkata` timezone.
- **Authoritative Sources:** ADR-0019, `docs/project-requirements-document.md` §5 (FR-03), `backend/app/services/local_scheduler.py`
- **Acceptance Criteria:**
  - Preserves exact wall-clock scheduling across Daylight Saving Time boundaries using IANA `Asia/Kolkata`.
  - Provides runtime pause, resume, and manual trigger controls via local API.
  - Prevents overlapping job execution for the same source or task type.
- **Failure Modes:** Missed tick catch-up executes at most once; invalid cron/timezone configuration defaults to safe sleep.
- **Security & Privacy Invariants:** Scheduling operates 100% locally with zero external telemetry or heartbeat pings to cloud services.

#### FR-10: Safe Data Portability (Export)
- **Milestone:** M1
- **Description:** Full workspace export generating an atomic `hire-steward-export-v1` JSON bundle containing all 21 core entities, SHA-256 integrity manifests, and Base64-encoded binary blobs.
- **Authoritative Sources:** `docs/export-import.md`, `docs/api-spec.md` §3, `backend/app/services/data_portability.py`
- **Acceptance Criteria:**
  - Export bundle contains version header `hire-steward-export-v1` and UTC export timestamp.
  - API keys, session secrets, and system passwords are strictly redacted from the export bundle.
  - Full SHA-256 manifest covers every entity table and embedded blob.
- **Failure Modes:** Serialization errors trigger transaction abort; partial exports are deleted and never emitted.
- **Security & Privacy Invariants:** Credential scrubbing prevents inadvertent exfiltration of API keys in portable user archives.

#### FR-11: Safe Data Portability (Import)
- **Milestone:** M1
- **Description:** Two-phase workspace import engine (`POST /api/v1/portability/preview` -> `POST /api/v1/portability/commit`) with cryptographic preview tokens, schema validation, and collision reporting.
- **Authoritative Sources:** `docs/export-import.md`, `docs/api-spec.md` §3, `backend/app/services/data_portability.py`
- **Acceptance Criteria:**
  - Phase 1 (/preview) inspects bundle, verifies SHA-256 manifests, reports collisions, and returns HMAC-signed preview token.
  - Phase 2 (/commit) accepts valid preview token, applies chosen collision strategy (skip, overwrite, merge), and executes in single atomic transaction.
  - Zero silent data overwrites permitted.
- **Failure Modes:** HTTP 400 on corrupted manifest or invalid token; transaction rollback on database constraint violation.
- **Security & Privacy Invariants:** Preview phase prevents accidental overwrite or schema corruption of active workspace data.

#### FR-12: Authenticated Encrypted Backups
- **Milestone:** M1
- **Description:** Authenticated Encrypt-then-MAC backup and restore engine (`hire-steward-data-backup-v2-etm`) using PBKDF2-HMAC-SHA256 (600,000 iterations), AES-256-CBC, and HMAC-SHA256.
- **Authoritative Sources:** `docs/security-privacy.md` §7, `docs/memory.md` §1, `backend/app/services/data_backup.py`
- **Acceptance Criteria:**
  - Backup packages database snapshot and evidence files into encrypted archive with detached HMAC tag.
  - Restore executes strict verify-before-decrypt: bit-flip in ciphertext causes immediate rejection before decryption.
  - Zero database or file modifications if signature verification fails.
- **Failure Modes:** `RuntimeError("HMAC verification failed")` on corrupt/tampered backup; wrong passphrase fails before disk write.
- **Security & Privacy Invariants:** Complete protection of candidate resume and job history at rest on local storage.

#### FR-13: Local-First Request Guard (CSRF)
- **Milestone:** M1
- **Description:** FastAPI security dependency `require_local_same_origin` enforcing loopback binding, matching `Host` and `Origin`/`Referer` headers across all 44 state-mutating endpoints.
- **Authoritative Sources:** `docs/ROUTE_INVENTORY.md`, `docs/security-privacy.md` §3, `backend/app/api/dependencies.py`
- **Acceptance Criteria:**
  - Intercepts all POST, PUT, PATCH, DELETE requests.
  - Verifies request originates from loopback address (`127.0.0.1` or `::1`).
  - Verifies `Origin` or `Referer` header exactly matches the local `Host` header.
- **Failure Modes:** HTTP 403 Forbidden with `ORIGIN_FORBIDDEN` or `HOST_FORBIDDEN` if origin does not match.
- **Security & Privacy Invariants:** Blocks cross-site request forgery from malicious browser tabs executing local requests.

#### FR-14: Response Security Headers
- **Milestone:** M1
- **Description:** Pure ASGI middleware `SecurityHeadersMiddleware` attaching strict HTTP security headers to 100% of API and static file responses.
- **Authoritative Sources:** `docs/architecture.md`, `docs/ROUTE_INVENTORY.md`, `backend/app/main.py`
- **Acceptance Criteria:**
  - Emits `Cross-Origin-Resource-Policy: same-origin`.
  - Emits `Cross-Origin-Opener-Policy: same-origin`.
  - Emits `X-Content-Type-Options: nosniff`.
  - Emits `X-Frame-Options: DENY`.
- **Failure Modes:** Header omission triggers automated contract test failure (`test_same_origin_security.py`).
- **Security & Privacy Invariants:** Defends local web UI against clickjacking, MIME-confusion, and speculative execution attacks (Spectre/Meltdown).

#### FR-15: Vite Dev Proxy Allowlist
- **Milestone:** M1
- **Description:** Request-level allowlist filtering in Vite dev server proxy ensuring only legitimate developer origins (`localhost:5173`, `127.0.0.1:5173`) are translated to backend host headers.
- **Authoritative Sources:** `docs/FINAL_ENGINEERING_REPORT.md` §1.2, `frontend/src/devProxy.ts`, `frontend/vite.config.ts`
- **Acceptance Criteria:**
  - Legitimate local requests from `localhost:5173` or `127.0.0.1:5173` translated seamlessly to backend.
  - Requests with untrusted or external `Origin` headers (e.g. `http://evil.com`) forwarded unchanged without host rewriting.
  - Untrusted requests rejected by backend `require_local_same_origin` with HTTP 403.
- **Failure Modes:** Malicious external origin attempting dev proxy bypass is blocked at backend.
- **Security & Privacy Invariants:** Prevents attackers from using the local dev proxy to launder malicious cross-origin requests.

---

### Requirement R2: Target-Role Job Discovery & Compliance Ingestion (Milestone M2)

#### FR-16: Target-Role Job Discovery
- **Milestone:** M2
- **Description:** Filtered discovery engine focusing strictly on canonical target taxonomies: `AI Engineer`, `AI Developer`, `AI/backend`, and `Forward Deployed Engineer`.
- **Authoritative Sources:** `docs/project-requirements-document.md` §3.2, `backend/app/services/job_discovery.py`
- **Acceptance Criteria:**
  - Evaluates job titles, descriptions, and role tags against canonical taxonomy keywords.
  - Automatically excludes categories: ML Engineer, Data Scientist, Data Analyst unless explicitly enabled by user.
  - Target role preferences persisted in `user_settings` table.
- **Failure Modes:** Non-matching postings marked `FILTERED_OUT` with explicit reasoning.
- **Security & Privacy Invariants:** Prevents application pollution with non-target engineering vacancies.

#### FR-17: User Manual Job Intake
- **Milestone:** M2
- **Description:** Offline vacancy intake modal (`POST /api/v1/jobs/intake`) allowing manual entry of job title, company, location, URL, and raw job description.
- **Authoritative Sources:** `docs/job-discovery-sources.md` §1, ADR-0017, `backend/app/api/routes/job_intake.py`
- **Acceptance Criteria:**
  - Offline URL syntax and scheme validation rejecting non-HTTP(S) or local IP URLs.
  - Plain-text section parsing extracting requirements, qualifications, and compensation if present.
  - Immediate local indexing and matching evaluation with zero external network calls.
- **Failure Modes:** HTTP 422 on invalid URL syntax or missing required fields (`title`, `company`).
- **Security & Privacy Invariants:** Operates completely offline with zero egress to target job sites.

#### FR-18: Modular Source Adapters
- **Milestone:** M2
- **Description:** Extensible, read-only connectors for Greenhouse Job Board API, Lever Postings API v0, and Ashby Public Posting API with rate limits, pagination, and circuit breaking.
- **Authoritative Sources:** ADR-0012, `docs/job-discovery-sources.md` §2, `backend/app/adapters/`
- **Acceptance Criteria:**
  - Read-only polling of documented public job board endpoints.
  - Exponential backoff on HTTP 429/5xx; circuit breaker trips after 3 consecutive errors.
  - All external connectors default to `DISABLED_PENDING_APPROVAL` until user explicitly configures company handles.
- **Failure Modes:** Rate limit triggers backoff; unreachable endpoint marks source status `ERROR`.
- **Security & Privacy Invariants:** Respects provider terms of service; zero automated browser scraping or credential stuffing.

#### FR-19: Source Registry & Terms Freshness
- **Milestone:** M2
- **Description:** Centralized source registry tracking source capabilities, daily crawl quotas, allowed operations, and mandatory 365-day terms-of-service review ceilings.
- **Authoritative Sources:** `docs/job-discovery-data-model.md` §3.1.1, `backend/app/api/routes/source_registry.py`
- **Acceptance Criteria:**
  - Tracks source capability states: `VERIFIED_READ_ONLY`, `MANUAL_ONLY`, `BLOCKED`, `NEEDS_REVIEW`.
  - Disallows automated polling if source terms review exceeds 365 days.
  - Daily request caps enforced per source.
- **Failure Modes:** Expired terms review transitions source to `NEEDS_REVIEW` and halts polling.
- **Security & Privacy Invariants:** Enforces legal and ethical compliance with source site policies.

#### FR-20: Anti-Bot & Compliance Invariant
- **Milestone:** M2
- **Description:** Non-negotiable architectural invariant prohibiting CAPTCHA bypass, access evasion, proxy rotation, account cycling, or fingerprint cloaking.
- **Authoritative Sources:** `docs/application-safety-policy.md` §7, §8
- **Acceptance Criteria:**
  - If a job site or API returns a CAPTCHA, bot challenge, or 403 Cloudflare block, the system immediately halts.
  - The discovery attempt transitions to `MANUAL_ACTION_REQUIRED` and pauses the affected source.
  - Codebase contains zero anti-bot evasion libraries or stealth puppeteer plugins.
- **Failure Modes:** Hard abort upon bot detection; records audit log event.
- **Security & Privacy Invariants:** Protects candidate identity and IP reputation from being blacklisted.

#### FR-21: Deterministic Compensation Floor
- **Milestone:** M2
- **Description:** User-configurable annual compensation preference defaulting to INR 100,000/year (1 LPA); enforces strict decimal arithmetic and rejects sub-floor postings.
- **Authoritative Sources:** ADR-0007, `docs/project-requirements-document.md` §5 (FR-02), `backend/app/domain/compensation.py`
- **Acceptance Criteria:**
  - Persisted singleton row with strict `Decimal` types (zero floating-point math).
  - Configurable minimum compensation defaulting to INR 100,000.00 / year (zero minimum is permitted).
  - Every modification recorded in an immutable compensation audit trail.
- **Failure Modes:** Compensation below floor flags `INELIGIBLE_COMPENSATION`; negative values rejected with HTTP 422.
- **Security & Privacy Invariants:** Deterministic rules cannot be overridden by AI suggestions or client flags.

#### FR-22: Absolute Unpaid Role Prohibition
- **Milestone:** M2
- **Description:** Independent, non-configurable domain rule unconditionally prohibiting applications to unpaid, equity-only, or volunteer roles.
- **Authoritative Sources:** ADR-0006, `docs/application-safety-policy.md` §3, `backend/app/domain/compensation.py`
- **Acceptance Criteria:**
  - Postings identified as unpaid (salary = 0, stipend = 0, unpaid internship) are permanently blocked.
  - Prohibition remains active even if user sets the compensation floor to zero.
  - Evaluator returns `BLOCKED` with `UNPAID_ROLE_PROHIBITED`.
- **Failure Modes:** Submitting to an unpaid role raises `UnpaidRoleProhibitedError` and halts pipeline.
- **Security & Privacy Invariants:** Safeguards candidate labor against exploitative or unpaid employment.

#### FR-23: Compensation Evidence Trust Boundary
- **Milestone:** M2
- **Description:** Strict boundary separating untrusted caller-reported salary figures from verified domain evidence; unverified or ambiguous compensation fails closed to `REVIEW_REQUIRED`.
- **Authoritative Sources:** ADR-0009, `docs/data-model.md` §2.19, `backend/app/domain/compensation.py`
- **Acceptance Criteria:**
  - Public API observations enter as `UNVERIFIED`.
  - Salary ranges crossing the threshold (e.g. INR 80k–120k vs min 100k) evaluate to `REVIEW_REQUIRED`.
  - Hourly rates without verified annual hours fail closed to `REVIEW_REQUIRED`.
- **Failure Modes:** Ambiguous compensation halts automated progression pending human verification.
- **Security & Privacy Invariants:** Model or caller cannot force `APPROVED` status on unverified compensation data.

#### FR-24: Same-Company 30-Day Cooldown
- **Milestone:** M2
- **Description:** Deterministic cooldown engine blocking duplicate applications to the same employer within a rolling 30-day window.
- **Authoritative Sources:** `docs/application-safety-policy.md` §4, `backend/app/domain/cooldown.py`
- **Acceptance Criteria:**
  - Normalizes company names (stripping Inc, LLC, Ltd, punctuation) to detect duplicate targets.
  - Blocks submissions if prior application was submitted within 30 days in `Asia/Kolkata` timezone.
  - Allows exception only if prior application was explicitly `REJECTED` or `WITHDRAWN`.
- **Failure Modes:** Active cooldown evaluates to `BLOCKED` with `COOLDOWN_ACTIVE` and days remaining.
- **Security & Privacy Invariants:** Prevents spamming employers and protects candidate professional reputation.

---

### Requirement R3: Multi-Provider AI Gateway, Vector Sync & Matching Engine (Milestone M3)

#### FR-25: Multi-Provider AI Gateway
- **Milestone:** M3
- **Description:** Unified provider-neutral AI gateway supporting Groq, Google Gemini, Anthropic Claude, OpenAI GPT, and local Ollama with capability-based model routing.
- **Authoritative Sources:** ADR-0004, `docs/ai-spec.md` §3, `backend/app/evaluation/ai_gateway.py`
- **Acceptance Criteria:**
  - Routes tasks to optimal providers based on capability (reasoning, extraction, embedding).
  - Implements circuit breaker tripping after 3 consecutive provider failures.
  - SecretStr wrapping for all API keys preventing credential exposure in logs or dumps.
- **Failure Modes:** Provider downtime fails over to configured secondary provider or offline mock.
- **Security & Privacy Invariants:** Cloud providers configured with `store: false` to enforce zero data retention.

#### FR-26: Pre-Socket Budget Fencing
- **Milestone:** M3
- **Description:** Hard budget ceiling enforcement ($5.00 default cap) requiring pre-dispatch reservation and user confirmation prior to incurring paid inference costs.
- **Authoritative Sources:** `docs/observability-and-cost.md` §5, `backend/app/evaluation/budget.py`
- **Acceptance Criteria:**
  - Pre-flight token estimation calculates maximum task cost before opening network socket.
  - Requires user approval via UI modal before initiating requests incurring paid spend.
  - Spend tracked cumulatively; hard lock stops all calls if total spend reaches $5.00.
- **Failure Modes:** `BudgetExceededError` raised if task cost exceeds remaining budget balance.
- **Security & Privacy Invariants:** Eliminates financial risk of runaway API billing.

#### FR-27: Provider Privacy Dispatcher
- **Milestone:** M3
- **Description:** Data sensitivity classification engine categorizing payloads into `PUBLIC_JOB_DATA`, `CANDIDATE_NON_SENSITIVE`, `CANDIDATE_SENSITIVE`, and `SECRET`.
- **Authoritative Sources:** `docs/ai-spec.md` §4, `backend/app/evaluation/privacy.py`
- **Acceptance Criteria:**
  - Payloads classified as `SECRET` (API keys, passwords) are permanently blocked from LLM transmission.
  - `CANDIDATE_SENSITIVE` (contact info, address) redacted unless explicit user approval is granted.
  - Local Ollama preferred for sensitive candidate data processing.
- **Failure Modes:** Transmission of unredacted sensitive payload raises `PrivacyViolationError`.
- **Security & Privacy Invariants:** Protects candidate personal identity and credentials from third-party LLM leakage.

#### FR-28: Offline Mock AI Evaluator
- **Milestone:** M3
- **Description:** Deterministic offline evaluation engine providing zero-cost matching, requirement classification, and rubric scoring for automated tests and offline mode.
- **Authoritative Sources:** `docs/product/CURRENT_PRODUCT_COMPLETENESS_AUDIT.md` §2, `backend/app/evaluation/mock_evaluator.py`
- **Acceptance Criteria:**
  - Executes 100% offline with zero network connectivity and $0.00 financial cost.
  - Generates reproducible, deterministic scores across matching and interview rubrics.
  - Enables full test suite execution in air-gapped CI environments.
- **Failure Modes:** Fallback to heuristic rules if mock data pattern is unrecognized.
- **Security & Privacy Invariants:** Guarantees test suites never make unauthorized paid API calls.

#### FR-29: Chroma Persistent Vector Index & Sync
- **Milestone:** M3
- **Description:** Rebuildable local Chroma vector index synchronized with PostgreSQL canonical records for candidate evidence and job descriptions.
- **Authoritative Sources:** `docs/architecture.md` §4.4, `docs/ai-spec.md` §7, `backend/app/services/vector_store.py`
- **Acceptance Criteria:**
  - Chroma operates as a secondary, rebuildable index derived strictly from PostgreSQL state.
  - Stores model ID, dimension, normalization flag, and source content hash in vector metadata.
  - Full rebuild command repopulates index from PostgreSQL without data loss.
- **Failure Modes:** Index corruption triggers automatic index wipe and rebuild from PostgreSQL.
- **Security & Privacy Invariants:** Vector embeddings stored strictly locally in application data directory.

#### FR-30: Hybrid Lexical & Semantic Matching
- **Milestone:** M3
- **Description:** Multi-channel job retrieval engine fusing PostgreSQL full-text search (BM25) and dense vector embeddings via Reciprocal Rank Fusion (RRF `k=60`).
- **Authoritative Sources:** `docs/architecture.md` §7, `docs/ai-spec.md` §7, `backend/app/domain/job_matching.py`
- **Acceptance Criteria:**
  - Channel 1 computes BM25 lexical relevance over job title and requirements.
  - Channel 2 computes cosine similarity over embedding vectors.
  - Channel 3 evaluates explicit skill keyword overlap.
  - RRF fuses channels using standard reciprocal rank formula ($RRF = \sum \frac{1}{60 + r_i}$).
- **Failure Modes:** If embeddings unavailable, falls back gracefully to lexical BM25 matching.
- **Security & Privacy Invariants:** Matching execution occurs entirely locally without leaking candidate queries.

#### FR-31: Deterministic Matching Engine
- **Milestone:** M3
- **Description:** Transparent multi-component fit scoring model (`v1.0.0-deterministic`) summing to 100 points across 7 weighted criteria categories.
- **Authoritative Sources:** ADR-0014, `docs/ai-spec.md` §8, `backend/app/domain/job_matching.py`
- **Acceptance Criteria:**
  - Criteria weights: Role Match (25), Skills (20), Work Evidence (15), Experience (15), Seniority (10), Location (10), Compensation (5).
  - Maps numerical score to ordinal tiers: `STRONG_MATCH` (>=80), `PARTIAL_MATCH` (60-79), `WEAK_MATCH` (<60), `BLOCKED_OR_CONTRADICTED` (hard failure).
  - Returns explainable rubric breakdown detailing points earned per category.
- **Failure Modes:** Missing criteria data assigns 0 points to that component; never invents scores.
- **Security & Privacy Invariants:** Transparent scoring prevents opaque or biased AI hiring decisions.

#### FR-32: Candidate Truth RAG Retrieval
- **Milestone:** M3
- **Description:** Evidence-grounded Retrieval-Augmented Generation retrieval ensuring all synthesized candidate statements cite active, verified `CandidateFact` IDs.
- **Authoritative Sources:** `docs/ai-spec.md` §9, `docs/application-safety-policy.md` §1, `backend/app/services/rag_retrieval.py`
- **Acceptance Criteria:**
  - Queries retrieve only facts with state `DOCUMENT_SUPPORTED` or `USER_VERIFIED`.
  - Cites exact `fact_id` and document byte offsets for every qualification claim.
  - Preserves confidential employer and project names using redaction markers.
- **Failure Modes:** Questions lacking candidate evidence yield explicit `INSUFFICIENT_DATA` response.
- **Security & Privacy Invariants:** Strict zero-hallucination guarantee prevents falsified qualifications on resumes.

---

### Requirement R4: Application Preparation, Submission Hand-off & Tracker (Milestone M4)

#### FR-33: Evidence-Grounded Resume Tailoring
- **Milestone:** M4
- **Description:** Conservative resume tailoring engine adjusting emphasis and skill sequencing for specific vacancies while preserving factual truth and dates.
- **Authoritative Sources:** ADR-0015, `docs/project-requirements-document.md` §5 (FR-06), `backend/app/services/preparation_service.py`
- **Acceptance Criteria:**
  - Every bullet point anchored to verified `CandidateFact` records.
  - Prohibits fabrication of job titles, employment dates, company names, or metrics.
  - Emits clean Markdown formatted resume ready for compilation or manual export.
- **Failure Modes:** Synthesis of unsupported claims triggers fact-checking validation failure.
- **Security & Privacy Invariants:** Candidate retains full ownership and edit authority over generated markdown.

#### FR-34: Evidence-Grounded Cover Letter Synthesis
- **Milestone:** M4
- **Description:** Targeted cover letter generation engine synthesizing job-specific letters only when requested, strictly citing verified candidate achievements.
- **Authoritative Sources:** ADR-0015, `docs/project-requirements-document.md` §5 (FR-06), `backend/app/services/preparation_service.py`
- **Acceptance Criteria:**
  - Focuses on candidate accomplishments aligned with stated vacancy requirements.
  - Avoids generic filler and corporate clichés.
  - Recomputes SHA-256 hash upon generation and binds to preparation packet.
- **Failure Modes:** Failure to ground claims in candidate facts rejects letter generation.
- **Security & Privacy Invariants:** Prohibits automated submission of unreviewed cover letters.

#### FR-35: Reusable Answer Bank & Consent
- **Milestone:** M4
- **Description:** Central repository of structured candidate interview answers with granular per-answer reuse consent tracking.
- **Authoritative Sources:** ADR-0015, `docs/data-model.md` §2.6, `backend/app/api/routes/answer_bank.py`
- **Acceptance Criteria:**
  - Stores answers categorized by question type (behavioral, technical, situational).
  - Flag `reuse_consent` defaults to `False`; explicit user toggle required for reuse.
  - Answers without active consent cannot be automatically included in application packets.
- **Failure Modes:** Attempting to reuse non-consented answer raises `ConsentRequiredError`.
- **Security & Privacy Invariants:** Ensures sensitive candidate responses are never shared without explicit permission.

#### FR-36: Immutable Submission Plan Freeze
- **Milestone:** M4
- **Description:** Persistent `SubmissionPlan` entity capturing frozen markdown resume, cover letter, consented answers, and cryptographic packet SHA-256 digest.
- **Authoritative Sources:** ADR-0015, migration `0011_plan_frozen_material.py`, `backend/app/domain/submission_plan.py`
- **Acceptance Criteria:**
  - Computes SHA-256 digest over canonical JSON representation of resume, letter, and answers.
  - Persists frozen artifacts in `submission_plans` table.
  - Any subsequent edit to profile or resume does not alter previously frozen plan.
- **Failure Modes:** SHA-256 mismatch upon retrieval raises `TamperedPlanError`.
- **Security & Privacy Invariants:** Cryptographic immutability guarantees what the user reviewed is exactly what is submitted.

#### FR-37: Decoupled Approval Workflow
- **Milestone:** M4
- **Description:** Strict two-step safety gate separating plan review (`SubmissionPlan.review_state == "USER_REVIEWED"`) from application authorization (`Application.review_approval_state == "APPROVED"`).
- **Authoritative Sources:** ADR-0016, `docs/FINAL_ENGINEERING_REPORT.md` §1, `backend/app/domain/submission_plan.py`
- **Acceptance Criteria:**
  - Plan creation defaults to `UNREVIEWED`.
  - User must review frozen materials to transition plan to `USER_REVIEWED`.
  - Authorizing application to `APPROVED` requires 5 prerequisites: plan integrity verified, plan is `USER_REVIEWED`, compensation passes, candidate facts verified, cooldown passes.
- **Failure Modes:** Attempting approval while plan is `UNREVIEWED` returns HTTP 422 `USER_REVIEW_REQUIRED`.
- **Security & Privacy Invariants:** Eliminates accidental or automated one-click submission without deliberate human review.

#### FR-38: Simulation Replay Invalidation
- **Milestone:** M4
- **Description:** 4-gate pre-flight cache invalidation engine verifying job lifecycle, description hash, candidate facts, and answer consent before returning prior simulation receipts.
- **Authoritative Sources:** `docs/FINAL_ENGINEERING_REPORT.md` §1, `docs/memory.md` §1, `backend/app/services/simulation_service.py`
- **Acceptance Criteria:**
  - Gate 1: Verifies job posting is still active (not `CLOSED_CONFIRMED` or `STALE`).
  - Gate 2: Verifies job description raw hash has not changed.
  - Gate 3: Verifies all candidate facts referenced in plan remain active (not `REJECTED` or `CONFLICTED`).
  - Gate 4: Verifies answer reuse consent has not been revoked.
- **Failure Modes:** Failure of any gate bypasses cache, invalidates prior receipt, and triggers fresh evaluation or error.
- **Security & Privacy Invariants:** Prevents stale or revoked qualifications from being validated via cached receipts.

#### FR-39: Simulated ATS Dispatch Rehearsal
- **Milestone:** M4
- **Description:** Offline simulated submission engine (`SimulatedAtsAdapter`) with fault injection (HTTP 429, timeout, ambiguous response) and zero external network egress.
- **Authoritative Sources:** `docs/application-safety-policy.md` §6, migration `0012_expand_simulated_receipt.py`, `backend/app/services/simulated_ats.py`
- **Acceptance Criteria:**
  - Rehearses end-to-end dispatch sequence offline.
  - Captures full simulation receipts expanded to `TEXT` in `application_attempts` table.
  - Supports simulated failure modes to test error recovery and retry logic.
- **Failure Modes:** Fault injection yields simulated failure receipt with full error trace.
- **Security & Privacy Invariants:** Strictly prohibits network connection to live ATS endpoints (`NOT_APPLICABLE_BY_DESIGN`).

#### FR-40: Manual Application Handoff Packet
- **Milestone:** M4
- **Description:** Comprehensive local handoff package (`MANUAL_ONLY`) assembling canonical job URL, tailored resume markdown, cover letter, answers, and filing instructions.
- **Authoritative Sources:** `docs/job-discovery-sources.md` §1, `docs/api-spec.md` §3, `backend/app/api/routes/application_preparation.py`
- **Acceptance Criteria:**
  - Generates downloadable ZIP or clipboard-ready bundle for manual job application.
  - Includes step-by-step checklist for candidate manual submission on employer portal.
  - Sets application state to `APPLIED` only after user confirms manual submission.
- **Failure Modes:** Missing plan components block packet generation with HTTP 422.
- **Security & Privacy Invariants:** Honest manual handoff replaces fragile, terms-violating automated web bots.

#### FR-41: Full-Lifecycle Application Tracker
- **Milestone:** M4
- **Description:** Full-lifecycle job application pipeline tracking 12 explicit states, stage transition history, follow-up reminders, and company cooldown synchronization.
- **Authoritative Sources:** `docs/data-model.md` §3, ADR-0016, `backend/app/api/routes/application_tracking.py`
- **Acceptance Criteria:**
  - Manages states: `SAVED`, `PREPARING`, `READY_FOR_REVIEW`, `SUBMITTING`, `APPLIED`, `INTERVIEWING`, `OFFER`, `REJECTED`, `WITHDRAWN`, `ARCHIVED`.
  - Immutable audit history records every state change, timestamp, and user note.
  - Synchronizes cooldown engine when applications transition to `APPLIED`, `REJECTED`, or `WITHDRAWN`.
- **Failure Modes:** Illegal state transition rejected with HTTP 409 Conflict.
- **Security & Privacy Invariants:** All application records and timeline notes stored locally in PostgreSQL.

---

### Requirement R5: Complete Frontend Usability, Interview Preparation & Operations (Milestone M5)

#### FR-42: 14 React 18 / Vite Screens
- **Milestone:** M5
- **Description:** Complete, type-safe single-page workbench in React 18, TypeScript strict mode, and Vite bundling, featuring all 14 application views with zero dead primary controls.
- **Authoritative Sources:** `docs/quality/full-ui-feature-inventory.md`, ADR-0020, `frontend/src/views/`
- **Acceptance Criteria:**
  - Implements 14 views: Overview, Opportunities Workbench, Application Pipeline, Application Preparation, Candidate Profile, Evidence Library, Answer Bank, Source Registry, AI Usage, Settings & Policy, Data Portability, Activity Log, System Diagnostics, and Interview Simulator.
  - Zero dead buttons, placeholder mock data, or unhandled errors.
  - Full responsiveness with vertical scrolling at 100% zoom.
- **Failure Modes:** `npm run build` or `npm run typecheck` failure blocks release.
- **Security & Privacy Invariants:** Single-origin routing served locally by FastAPI with CSP and security headers.

#### FR-43: Interview Simulator & Rubrics
- **Milestone:** M5
- **Description:** Interactive interview preparation workflow providing role-specific technical and behavioral questions, category rubrics, candidate answer input, and objective scoring.
- **Authoritative Sources:** `docs/quality/full-ui-feature-inventory.md` §3, `backend/app/services/interview_simulator.py`, `backend/app/api/routes/interview.py`
- **Acceptance Criteria:**
  - Generates questions tailored to target job requirements and candidate profile.
  - Evaluates candidate answers against 4 objective criteria: Clarity, Evidence Alignment, Technical Depth, Action-Result Impact.
  - Returns rubric breakdown (0–100 score), identified strengths, and improvement gaps.
- **Failure Modes:** Missing job or answer text returns HTTP 422.
- **Security & Privacy Invariants:** Interview rehearsal answers kept strictly local unless user adds them to Answer Bank.

#### FR-44: Operational Health & Readiness Probes
- **Milestone:** M5
- **Description:** Fast process liveness probe (`GET /health`) and deep database readiness probe (`GET /ready`) verifying PostgreSQL connectivity, migration head, and policy state.
- **Authoritative Sources:** ADR-0010, `docs/api-spec.md` §3, `backend/app/main.py`
- **Acceptance Criteria:**
  - `/health` returns HTTP 200 `{ status: "ok" }` in <10ms for process liveness.
  - `/ready` executes PostgreSQL query, verifies Alembic migration head, checks background worker status, and verifies compensation singleton.
  - Returns HTTP 503 if database disconnected or migrations pending.
- **Failure Modes:** Database connection loss causes `/ready` to return HTTP 503 with error details.
- **Security & Privacy Invariants:** Health probes emit system status without leaking connection strings or credentials.

#### FR-45: Structured Logging & Correlation IDs
- **Milestone:** M5
- **Description:** JSON structured logging framework with request correlation ID middleware, background task tracing, and automated credential/PII redaction.
- **Authoritative Sources:** `docs/observability-and-cost.md` §3, `docs/rules.md` §4, `backend/app/logging_config.py`
- **Acceptance Criteria:**
  - Injects `X-Correlation-ID` header into every HTTP request and propagates across background tasks.
  - Emits JSON structured log events with timestamp, log level, correlation ID, and module name.
  - Redacts passwords, API keys, bearer tokens, and candidate PII via regex filters before emission.
- **Failure Modes:** Logging failure fails open without crashing the business transaction.
- **Security & Privacy Invariants:** Guarantees zero credential or token leakage in log files or console streams.

---

### Requirement R6: Comprehensive End-to-End Testing & Defect Remediation (Milestones E2E & FINAL)

#### FR-46: 4-Tier Test Pyramid & CI
- **Milestone:** E2E
- **Description:** Comprehensive 4-tier automated test harness comprising fast unit tests (SQLite), PostgreSQL integration tests (`jobpilot_test`), contract tests, and browser acceptance suites.
- **Authoritative Sources:** `docs/testing-evaluation.md`, `docs/phases.md` §1, `backend/tests/`
- **Acceptance Criteria:**
  - On the Windows reference environment, the pinned fast-feedback suite must pass in under 15 seconds of command wall time. The complete offline suite (`pytest -m "not postgres"`) must pass functionally on the final candidate and its command wall time must be recorded. Under the owner-approved December 11 amendment, 240 seconds is a nonblocking performance target. Service-only skips must pass against their dedicated services. Full hosted CI and the applicable service, frontend and browser checks remain required. [Approved FR-46 contract](codex-execution/FR-46-PROPOSAL.md).
  - Tier 2: Dedicated PostgreSQL integration tests (`pytest -m postgres`) execute against isolated per-test schemas.
  - Tier 3: API contract tests validate all 79 mapped routes against OpenAPI specifications.
  - Zero synthetic rows created in `jobpilot_workspace`.
- **Failure Modes:** Test failure fails CI pipeline; unsafe database configuration aborts preflight.
- **Security & Privacy Invariants:** Autouse fixture guards prevent test execution against non-test databases.

#### FR-47: Master 26-Step Chrome CDP E2E
- **Milestone:** E2E
- **Description:** Automated end-to-end browser acceptance testing suite driving Chrome over DevTools Protocol (CDP) / Playwright validating all 26 workflow steps against `jobpilot_e2e`.
- **Authoritative Sources:** `docs/quality/full-ui-test-report.md`, `docs/memory.md` §1, `tests/e2e/`
- **Acceptance Criteria:**
  - Traverses complete user journey: onboarding, document parsing, job discovery, eligibility evaluation, matching, preparation, plan review, simulation, tracking, and backup export.
  - Zero unhandled JavaScript exceptions, broken links, or visual layout clipping.
  - Persisted state verified directly in PostgreSQL database upon test completion.
- **Failure Modes:** DOM selector timeout or assertion failure captures screenshot and console log.
- **Security & Privacy Invariants:** Operates exclusively against dedicated disposable `jobpilot_e2e` database.

#### FR-48: Failure & Recovery Testing
- **Milestone:** FINAL
- **Description:** Rigorous fault-injection and resilience testing covering database disconnections, background worker SIGKILL crashes, corrupted backup archives, and proxy laundering attacks.
- **Authoritative Sources:** `docs/testing-evaluation.md` §3, `docs/FINAL_ENGINEERING_REPORT.md`, `backend/tests/test_data_preservation_operational_acceptance.py`
- **Acceptance Criteria:**
  - Simulates database drop: application reconnects cleanly without data loss.
  - Simulates worker process crash: orphan task reaped and re-executed cleanly.
  - Simulates corrupted backup archive: verify-before-decrypt aborts before modifying state.
  - Negative controls verify that security guards detect and block malformed attacks.
- **Failure Modes:** Inability to recover from fault fails test; unhandled crash fails assertion.
- **Security & Privacy Invariants:** Proves system resilience and safety invariants under adversarial conditions.

---

## 3. Discovered Features Specification (from Survey Miner)

| ID | Category | Name | Description | Authoritative Sources | Acceptance Criteria | Failure Modes | Security / Privacy Invariants | Milestone |
|---|---|---|---|---|---|---|---|---|
| **DF-01** | Persistence | Singleton Compensation Preference | Persisted INR/year minimum compensation setting stored in dedicated singleton row | `docs/data-model.md` §2.19, ADR-0008, migration `0001` | Updates via PATCH; increments `version_id`; strictly enforces decimal format; default INR 100,000.00 | HTTP 422 on negative, non-decimal, NaN, Infinity, or exponent | Deterministic singleton prevents duplicate policy records | M1 |
| **DF-02** | Evidence | Coordinate Provenance for Spreadsheets | Cell coordinate extraction from CSV and OpenXML XLSX files | ADR-0021, `backend/app/services/document_parser.py` | Extracts facts with `sheet`, `row`, `col`, `cell` metadata; 10MB file limit | HTTP 413 on payload too large; rollback on corrupt XML/CSV | Guarantees spreadsheet claims cite exact cell coordinates | M1 |
| **DF-03** | Background Tasks | Atomic Task Claiming with Lease Fencing | Multi-worker task claiming using dialect-aware locking (`FOR UPDATE SKIP LOCKED` on Postgres; conditional atomic update on SQLite) | ADR-0019, migration `0010_background_tasks.py` | Claimed task locked for `timeout_seconds`; returns None if no tasks pending | Lock contention backs off; lease expiration allows re-claim | Eliminates race conditions and duplicate task execution | M1 |
| **DF-04** | Background Tasks | Zombie Worker Reaping | Dead worker detection when heartbeat exceeds 60 seconds | ADR-0019, `backend/app/services/background_worker.py` | Marks dead worker `STOPPED`; resets running tasks to `PENDING` | Fails task permanently if retry count exceeds `max_retries` | Local recovery without requiring external daemon supervisor | M1 |
| **DF-05** | Security | Local Same-Origin CSRF Guard | FastAPI dependency `require_local_same_origin` validating `Host`, `Origin`, and loopback IP | `docs/ROUTE_INVENTORY.md`, `backend/app/api/dependencies.py` | Validates all 44 mutating endpoints; loopback matching Host and Origin | HTTP 403 Forbidden with `ORIGIN_FORBIDDEN` or `HOST_FORBIDDEN` | Blocks external websites from submitting local requests | M1 |
| **DF-06** | Security | Vite Dev Proxy Origin Protection | Request-level allowlist filtering in Vite dev server proxy | `docs/FINAL_ENGINEERING_REPORT.md` §1.2, `frontend/src/devProxy.ts` | Allows `localhost:5173` and `127.0.0.1:5173`; untrusted origins forwarded untranslated | Untrusted origin rejected by backend with HTTP 403 | Prevents malicious web pages from laundering requests via dev proxy | M1 |
| **DF-07** | Application Planning | 5-Condition Approval Enforcement | Mandatory verification of 5 approval conditions before application authorization | `docs/memory.md` §1, `backend/app/domain/submission_plan.py` | Requires: plan verified, plan `USER_REVIEWED`, comp passed, facts verified, cooldown passed | HTTP 422 `USER_REVIEW_REQUIRED` if any condition unmet | Prohibits automated submission without explicit user review | M4 |
| **DF-08** | Application Planning | 4-Gate Simulation Replay Invalidation | Cache invalidation checking job lifecycle, raw hash, candidate facts, and consent | `docs/FINAL_ENGINEERING_REPORT.md` §1, `backend/app/services/simulation_service.py` | Invalidates cache on job status drift, hash change, fact rejection, or consent revocation | Replay cache bypassed; fails closed with explicit error | Prevents serving stale or revoked application receipts | M4 |
| **DF-09** | Database | Simulation Receipt Text Expansion | Expansion of `simulated_receipt` column to TEXT with downgrade guard | `docs/FINAL_ENGINEERING_REPORT.md` §1.1, migration `0012` | Widened column to `TEXT`; downgrade guard raises `RuntimeError` if data >128 chars | Downgrade fails closed if data truncation would occur | Prevents silent truncation of detailed simulation receipts | M1 |
| **DF-10** | Data Portability | Verify-Before-Decrypt ETM Backups | Authenticated Encrypt-then-MAC backup validation | `docs/memory.md` §1, `backend/app/services/data_backup.py` | HMAC-SHA256 signature verified before decrypting ciphertext | `RuntimeError` immediately if tag mismatch; zero DB creation | Prevents chosen-ciphertext attacks and corrupt data loading | M1 |
| **DF-11** | Job Discovery | Conservative Lifecycle Reopening | Postings transition to `REMOVED` only after consecutive missed runs; never reopens confirmed closed | `docs/job-discovery-data-model.md` §1, `backend/app/services/job_discovery.py` | Preserves `CLOSED_CONFIRMED` state even if listing reappears in feed | Requires explicit human review to reopen confirmed closed vacancy | Prevents applying to obsolete or cancelled vacancies | M2 |
| **DF-12** | Evidence | Durable Upload Reservations | 10 MiB reservation tracking to prevent filesystem/database orphan bloat | `docs/data-model.md` §2.5a, migration `0003` | Tracks pending upload reservations; unreferenced blobs cleaned up | Reservation expires if upload aborted; orphan reclaimer frees space | Prevents disk exhaustion from aborted file uploads | M1 |

---

## 4. Edge Cases Specification (from Survey Miner)

| ID | Feature | Trigger Input / Condition | Observed / Required Behavior | Exact Acceptance Criteria | Failure Mode / Handling | Security & Privacy Invariant | Milestone |
|---|---|---|---|---|---|---|---|
| **EC-01** | Compensation Setting | Setting amount = `"0.00"` | Valid decimal minimum; allows zero floor | Sets minimum threshold to 0.00; increments version | Unpaid roles remain independently prohibited | Zero floor permitted but does not authorize unpaid roles | M2 |
| **EC-02** | Compensation Setting | Setting amount = `"-50000.00"`, `"abc"`, `NaN`, `Infinity`, or `"1e5"` | HTTP 422 Unprocessable Entity | Rejected by strict Pydantic regex and Decimal bounds | Request rejected; database unmodified | Prevents numerical overflow and policy corruption | M2 |
| **EC-03** | Compensation Gate | Confirmed unpaid role (salary = 0) with user setting = 0 | Blocked with `INELIGIBLE_COMPENSATION` | Application halted; status `BLOCKED`; logs `UNPAID_ROLE_PROHIBITED` | Submission blocked permanently | Hard non-negotiable block on unpaid labor | M2 |
| **EC-04** | Compensation Gate | Salary range crosses minimum (e.g. INR 80k–120k vs min 100k) | Evaluates to `REVIEW_REQUIRED` | Requires human verification; never assumed pass or fail | Automated approval blocked pending human review | Prevents false approvals on ambiguous ranges | M2 |
| **EC-05** | Compensation Normalization | Monthly recurring salary with known currency (INR 10,000/month) | Normalized as `10,000 * 12 = INR 120,000/year` | Computes annualized amount; records assumption and evidence | Ambiguous currency fails closed to `REVIEW_REQUIRED` | Transparent normalization preserves audit trail | M2 |
| **EC-06** | Compensation Normalization | Hourly rate without reliable annual working hours | Do not annualize; fails closed to `REVIEW_REQUIRED` | Fails closed; requires manual user clarification | Automated approval blocked | Prevents arbitrary multiplication of part-time rates | M2 |
| **EC-07** | Compensation Trust | Public API POST with `verified=true` or `decision="APPROVED"` | Extra/unexpected fields rejected with HTTP 422 | Forces state to `UNVERIFIED`; ignores client flags | Injected fields rejected or overridden | Client cannot self-certify compensation claims | M2 |
| **EC-08** | Cooldown Policy | Re-application to same company within 1–29 days | Blocked with `COOLDOWN_ACTIVE` | Returns `BLOCKED` with days remaining; blocks submission | Re-application blocked | Enforces 30-day anti-spam cooldown | M2 |
| **EC-09** | Cooldown Policy | Re-application on exact 30-day boundary | Evaluated in `Asia/Kolkata` timezone | Passes cooldown if elapsed seconds >= 30 * 86,400 | Rejects if elapsed time < 30 days | Strict timezone handling avoids boundary errors | M2 |
| **EC-10** | Cooldown Policy | Prior application was `REJECTED` or `WITHDRAWN` | Cooldown exception applies | Allows candidate to apply to new requisition at same company | Duplicate application to identical role still blocked | Balances cooldown with legitimate re-application | M2 |
| **EC-11** | Plan Approval | Material edits to resume or cover letter markdown after approval | Prior approval invalidated immediately | Resets application review status back to `DRAFT` | Stale approval cleared; requires re-review | Guarantees approved materials cannot be tampered with | M4 |
| **EC-12** | Simulation Replay | Job status changed to `CLOSED_CONFIRMED` or `STALE` after prior simulated success | Replay lookup invalidated | Fails closed with `JOB_NOT_ACTIVE`; rejects simulation | Cached receipt discarded; error emitted | Prevents submitting to dead job postings | M4 |
| **EC-13** | Simulation Replay | Candidate fact used in plan is rejected or conflicted | Replay lookup invalidated | Fails closed with `FACT_VERIFICATION_REVOKED` | Cached receipt discarded; error emitted | Prevents submitting revoked candidate claims | M4 |
| **EC-14** | Simulation Replay | Answer consent revoked in Answer Bank after simulated success | Replay lookup invalidated | Fails closed with `CONSENT_REVOKED` | Cached receipt discarded; error emitted | Enforces candidate privacy consent revocation | M4 |
| **EC-15** | Document Ingestion | Corrupted archive or decompression bomb (> 20 MB expanded) | Ingestion aborted immediately; HTTP 413 / 422 | Detects decompression ratio; aborts; rolls back DB | File rejected; zero disk or DB corruption | Defends against zip bomb DoS attacks | M1 |
| **EC-16** | Document Ingestion | Scanned image PDF without text layer | Parser detects lack of extractable characters | Sets document status to `OCR_REQUIRED`; facts unchanged | No partial facts extracted; existing profile intact | Prevents corrupting profile with empty text | M1 |
| **EC-17** | Document Ingestion | Empty or zero-byte text file upload | HTTP 422 Unprocessable Entity | Rejected before blob creation; profile intact | Request rejected with clear validation error | Prevents zero-byte orphan blobs | M1 |
| **EC-18** | Job Intake | Manual intake with invalid or malformed URL (e.g. `javascript:alert(1)`) | HTTP 422 Unprocessable Entity | Offline URL validator rejects unsafe schemes and local IPs | Request rejected | Prevents XSS and SSRF via stored URLs | M2 |
| **EC-19** | Background Worker | Worker process killed via SIGKILL / task crash while holding lease | Heartbeat expires (>60s); zombie reaper resets task to `PENDING` | Secondary worker claims task and resumes execution | If `retry_count >= max_retries`, marks `FAILED` | Resilient task execution across process crashes | M1 |
| **EC-20** | Backup Restore | Single bit flipped in encrypted backup ciphertext | Authenticated HMAC-SHA256 signature check fails | Process raises `RuntimeError` before decryption; zero DB writes | Restore aborted; active database untouched | Cryptographic integrity defense against data corruption | M1 |
| **EC-21** | Test Isolation | Integration test accidentally launched with `DATABASE_URL` pointing to `jobpilot_workspace` | Autouse fixture query guard detects target | Raises `CRITICAL SAFETY VIOLATION` and aborts immediately | Process exits with error; zero mutations to workspace | Absolute protection of personal workspace database | M1 |
| **EC-22** | Vite Dev Proxy | Request arriving with `Origin: http://evil.com` | Vite proxy forwards header unchanged; backend returns HTTP 403 | Allowlist rejects evil origin; backend CSRF guard blocks | HTTP 403 Forbidden | Prevents dev proxy cross-origin attack laundering | M1 |

---

## 5. Verification & Traceability Harness

To verify compliance with these requirements, execute the standard verification suites:
```powershell
# 1. Dependency lock & code compilation
uv lock --check
uv run --locked python -m compileall -q backend/app backend/migrations

# 2. Fast backend test suite (SQLite unit & mocks)
uv run --locked pytest -m "not postgres" -q

# 3. PostgreSQL integration test suite (requires running Postgres on 127.0.0.1:5432)
$env:JOBPILOT_TEST_DATABASE_URL = "postgresql+psycopg://jobpilot:local_dev_only@127.0.0.1:5432/jobpilot_test"
uv run --locked pytest -m postgres -q

# 4. Frontend typecheck & Vitest build
cd frontend
npm run typecheck
npm run build
npm test -- --run
cd ..
```
