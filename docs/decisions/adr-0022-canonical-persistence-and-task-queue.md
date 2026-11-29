# ADR-0022 — Canonical PostgreSQL Persistence, Dialect-Aware Durable Task Queue, and Database Preflight Verification

The PostgreSQL ownership decision remains current. [ADR-0023](ADR-0023-redis-task-dispatch-and-cache.md) supersedes the PostgreSQL-only dispatch decision.

- **Status:** Accepted
- **Date:** 2026-11-16
- **Authors:** Teamwork Explorer m1_1 (Persistence & Database Architecture)
- **Deciders:** Engineering Team / Repository Owner
- **Consulted:** AGENTS.md, docs/rules.md §3, ADR-0002, ADR-0010, ADR-0019

---

## 1. Context

Hire-Steward is built as a typed, local-first modular monolith (FastAPI backend + React 18 / TypeScript strict mode Vite frontend) designed to automate and assist personal job search workflows with deterministic safety and evidence verification.

To operate reliably in single-user local and offline-first environments without compromising production enterprise standards, the system has three foundational infrastructure requirements:

1. **Transactional System of Record**:
   - The application requires durable, ACID-compliant relational persistence across 28 public tables (27 application domain tables + 1 `alembic_version` revision table).
   - Domain areas include: candidate profile and structured onboarding, coordinate-level evidence provenance, dual-blob content-addressed storage (PDF/DOCX/TXT/MD/CSV/XLSX), job discovery sources and subscriptions, deduplicated job postings and snapshot observations, 12-state application lifecycle tracking, reusable interview answer bank with explicit consent, frozen immutable submission plans, execution attempts, and audit events.
   - Schema evolutions must follow a strictly linear, continuous migration graph with zero branching or version collisions.

2. **Durable Local Asynchronous Processing**:
   - Background operations (multi-format document parsing, candidate fact extraction, deterministic match scoring, resume tailoring, and local scheduled discovery sweeps) require asynchronous background execution.
   - Per `docs/rules.md:70` ("Do not add by default: Redis, Celery, RabbitMQ, Kafka, Kubernetes..."), introducing external message brokers or separate database engines adds unnecessary operational friction, failure modes, and dependency bloat for a local desktop tool.
   - Background task claiming must be atomic, concurrency-safe, and dialect-aware (supporting both PostgreSQL in production/integration and SQLite in lightweight offline tests).
   - The engine must support strict lease fencing, zombie worker reaping (>60s timeout), bounded exponential backoff retries with jitter, permanent failure audit trails, and timezone-aware scheduling in `Asia/Kolkata` (10:00, 17:00, 22:00) with zero external network access.

3. **Database Preflight Verification & Absolute Isolation**:
   - The user's personal database (`jobpilot_workspace`) contains private application data and must remain inviolate, with zero synthetic row pollution, accidental table dropping, or test contamination.
   - Integration tests must execute strictly against an isolated test database (`jobpilot_test` or `jobpilot_e2e`) using dynamically allocated, disposable per-test schemas (`jobpilot_test_<uuid4>`).
   - If ambient configuration or test settings erroneously target protected databases, the test suite and migration runners must fail closed immediately before issuing any DDL or DML statements.

---

## 2. Decision

We establish PostgreSQL 17.11 as the canonical authoritative system of record, implement a database-backed durable task queue with dialect-aware concurrency control, and mandate fail-closed preflight safety verification across all environments.

### 2.1. PostgreSQL 17.11 as Canonical System of Record

1. **Database Platform & Driver**:
   - Pinned containerized runtime: `postgres:17.11-bookworm` via root `compose.yaml` with loopback-only binding (`127.0.0.1:5432`).
   - Python DBAPI driver: `psycopg` (v3) accessed via SQLAlchemy 2.0 URL `postgresql+psycopg://...`.
   - Single source of connection truth: `DATABASE_URL` loaded from the local runtime environment (never hardcoded in tracked files).

2. **Database Schema Topology (28 Public Tables)**:
   - 27 SQLAlchemy domain models inheriting from `backend.app.db.base.Base` (`DeclarativeBase`), plus 1 Alembic tracking table (`alembic_version`):
     - **Compensation Domain (3 tables)**: `compensation_preferences`, `compensation_preference_audits`, `compensation_assessments`.
     - **Candidate Evidence & Provenance Domain (7 tables)**: `candidate_document_blobs`, `candidate_evidence_storage_usage`, `candidate_evidence_storage_reservations`, `candidate_documents`, `candidate_document_versions`, `candidate_facts`, `candidate_fact_evidence`.
     - **Job Discovery & Ingestion Domain (6 tables)**: `job_sources`, `employer_subscriptions`, `discovery_checkpoints`, `discovery_runs`, `job_postings`, `job_posting_snapshots`.
     - **Application Pipeline Domain (4 tables)**: `tracked_applications`, `application_status_history`, `submission_plans`, `application_attempts`.
     - **Profile & Answer Bank Domain (2 tables)**: `candidate_profiles`, `answer_bank_items`.
     - **User Preferences Domain (1 table)**: `user_settings`.
     - **Audit Domain (1 table)**: `audit_events`.
     - **Durable Task Engine Domain (3 tables)**: `background_tasks`, `background_workers`, `background_task_runs`.
     - **Migration Tracking (1 table)**: `alembic_version`.

3. **Alembic Migration DAG Continuity (Revisions 0001–0012)**:
   - Schema revisions follow a strictly linear, unbroken sequence:
     ```
     0001_compensation_preference
       └── 0002_comp_evidence_trust
             └── 0003_candidate_evidence
                   └── 0004_job_discovery_persistence
                         └── 0005_application_tracking
                               └── 0006_candidate_profile
                                     └── 0007_user_settings
                                           └── 0008_consent_cooldown_plans
                                                 └── 0009_binary_docs_attempts
                                                       └── 0010_background_tasks
                                                             └── 0011_plan_frozen_material
                                                                   └── 0012_expand_simulated_receipt (HEAD)
     ```
   - Identifier constraint: All revision identifier strings are strictly $\le 32$ characters to fit the default PostgreSQL `alembic_version.version_num` column without truncation.

4. **Referential Integrity & Indexing Strategy**:
   - Foreign key constraints enforce parent-child integrity across document versions, evidence mappings, discovery runs, posting snapshots, status history, and task runs.
   - B-tree indexing covers high-cardinality foreign keys, search predicates, and status/timestamp polling paths (e.g., `ix_background_tasks_status_sched_prio`, `ix_tracked_applications_status`, `ix_candidate_documents_state_created`).

---

### 2.2. Durable Database-Backed Task Queue & Worker Engine

1. **Architecture & Broker Elimination**:
   - Operates entirely within PostgreSQL (and SQLite for unit tests) without external message broker dependencies (Celery, Redis, RabbitMQ).
   - Core tables:
     - `background_tasks`: Persistent queue state (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`), priority (higher claims first), scheduled time, lease expiration, worker ID, lease token, payload JSON, and error metadata.
     - `background_workers`: Active worker registry (`ACTIVE`, `PAUSED`, `STOPPED`), hostname, PID, and heartbeat tracking.
     - `background_task_runs`: Historical audit record of all execution attempts with run status (`SUCCEEDED`, `FAILED`, `INTERRUPTED`, `FENCED_OUT`), duration, and error traces.

2. **Dialect-Aware Atomic Task Claiming**:
   - **PostgreSQL**: Employs row-level locking with skipped locks to achieve non-blocking atomic claims across concurrent workers:
     ```sql
     SELECT * FROM background_tasks
     WHERE status = 'PENDING'
       AND (scheduled_at IS NULL OR scheduled_at <= :now)
     ORDER BY priority DESC, scheduled_at ASC
     LIMIT 1
     FOR UPDATE SKIP LOCKED;
     ```
   - **SQLite**: Employs an atomic conditional update check:
     ```sql
     UPDATE background_tasks
     SET status = 'RUNNING', lease_token = :lease_token, worker_id = :worker_id,
         started_at = :now, lease_expires_at = :expires, attempts_count = attempts_count + 1, updated_at = :now
     WHERE id = :candidate_id AND status = 'PENDING';
     ```
     Verifies `rowcount == 1`. If contention occurs, retries with the next candidate up to 5 attempts.

3. **Strict Lease Fencing & Heartbeat Renewal**:
   - Claimed tasks are assigned an ephemeral cryptographic `lease_token` (UUID4) and lease expiration (default: 60 seconds).
   - Active workers periodically renew leases via `renew_task_lease()`.
   - On completion (`complete_task`) or failure (`fail_task`), the worker must supply the matching `lease_token`. If the token does not match or the task is no longer in `RUNNING` status, the worker is declared fenced out: a `FENCED_OUT` run record is appended to `background_task_runs`, and a `LeaseFencingError` is raised.

4. **Zombie Worker Reaping & Bounded Exponential Retries**:
   - The reaper function (`reap_zombies`) queries for abandoned tasks (`status == 'RUNNING' AND lease_expires_at <= :now`).
   - For reaped tasks:
     - Appends an `INTERRUPTED` record to `background_task_runs` ("Worker lease expired; reclaimed by zombie reaper").
     - If `attempts_count < max_attempts`: resets status to `PENDING` with randomized exponential backoff:
       $$\text{delay} = \text{base\_seconds} \times 2^{\text{attempts}} + \text{jitter}(0.5, 2.0)$$
     - If retries exhausted: transitions status to `FAILED` and emits a `TASK_PERMANENT_FAILURE` audit event in `audit_events`.

5. **Local Timezone-Aware Scheduler**:
   - `LocalScheduler` evaluates recurring jobs strictly against the standard library `zoneinfo.ZoneInfo("Asia/Kolkata")` (UTC+05:30).
   - Default discovery schedule: 10:00, 17:00, 22:00 IST.
   - Enqueues tasks using deterministic idempotency keys formatted as `<job_prefix>:<YYYY-MM-DD>:<HH:MM>` (e.g. `discovery:daily:2026-11-16:10:00`).
   - Runs exclusively local, offline logic with zero external network calls.

---

### 2.3. Database Preflight Verification & Isolation

1. **Database Classification**:
   - **Forbidden / Protected Databases**: `jobpilot_workspace` (personal user data) and `jobpilot` (production/dev target).
   - **Allowed Test Databases**: `jobpilot_test` (PostgreSQL integration tests) and `jobpilot_e2e` (browser/E2E acceptance tests).

2. **Automated Session Preflight Hook**:
   - Implemented via `enforce_test_database_isolation` fixture in `backend/tests/integration/conftest.py`:
     - **Ambient Environment Sanitization**: If `DATABASE_URL` is detected pointing to any forbidden database, it is immediately stripped from `os.environ` during test execution to prevent unpinned services from accidentally touching protected data.
     - **Test URL Format Validation**: If `JOBPILOT_TEST_DATABASE_URL` is set, its driver must be `postgresql+psycopg`.
     - **Target Name Verification**: If `JOBPILOT_TEST_DATABASE_URL` targets `jobpilot_workspace` or `jobpilot`, pytest fails closed immediately with `CRITICAL SAFETY VIOLATION`.
     - **Live Server Identity Verification**: Prior to creating any schema or table, the test harness issues:
       ```sql
       SELECT current_database();
       ```
       If the live database identity is in `FORBIDDEN_DATABASES` or outside `ALLOWED_TEST_DATABASES`, the suite fails closed before any write or schema allocation can occur.

3. **Disposable Per-Test Schema Isolation**:
   - Each PostgreSQL integration test creates a unique, randomly named schema: `jobpilot_test_<uuid4().hex>`.
   - The test connection sets `search_path=<schema>`.
   - Migrations are applied cleanly inside the isolated schema via `alembic.command.upgrade(config, "head")`.
   - Upon test completion (even on failure), the teardown hook executes `DROP SCHEMA IF EXISTS "<schema>" CASCADE`.
   - The parent database is never dropped or recreated, preserving database-level privileges and connection pools.

4. **Fast Unit Test SQLite Isolation**:
   - Fast unit tests (`uv run --locked pytest -m "not postgres" -q`) execute against in-memory SQLite (`sqlite:///:memory:`).
   - Unit tests do not require PostgreSQL or Docker to be running, ensuring instant developer feedback and clean CI execution.

---

## 3. Consequences

### Positive
- **Deterministic Single Source of Truth**: All structured data, relationships, and task queues reside in a single transactional database, simplifying backups, exports, and integrity verification.
- **Zero External Broker Burden**: Completely avoids running and monitoring Redis, Celery, or RabbitMQ, adhering to `docs/rules.md:70`.
- **Race-Condition Immunity**: Dialect-aware `FOR UPDATE SKIP LOCKED` eliminates double-claim race conditions across parallel worker threads or processes.
- **Total Workspace Protection**: Automated preflight checks and dynamic per-test schema isolation make it mathematically impossible for tests to pollute or corrupt the personal `jobpilot_workspace`.
- **Instant Developer Workflow**: Offline unit tests run in seconds on SQLite, while PostgreSQL integration tests run on demand or in CI with guaranteed isolation.

### Negative / Trade-Offs
- **Worker Polling Overhead**: In the absence of pub/sub push notifications, the background worker polls `background_tasks` at configurable intervals (1–2 seconds) when idle.
- **SQLite Concurrency Limits**: In SQLite unit tests, high-contention task claiming relies on conditional update retries rather than native row-level lock skipping.

---

## 4. Compliance & Verification Status

| Requirement | Specification | Implementation / Verification Reference | Status |
|---|---|---|---|
| PostgreSQL 17.11 System of Record | AGENTS.md, ADR-0002 | `backend/app/db/models.py` (27 models), `compose.yaml` | **COMPLIANT** |
| 28 Public Tables | SCOPE.md §1 | 27 domain tables + 1 `alembic_version` verified via `Base.metadata.tables` | **COMPLIANT** |
| Alembic Migration DAG (0001–0012) | SCOPE.md §1 | `backend/migrations/versions/` (12 revisions, linear sequence, 0 forks) | **COMPLIANT** |
| Durable Background Task Queue | ADR-0019 | `backend/app/db/models.py:BackgroundTask`, `background_worker.py` | **COMPLIANT** |
| Dialect-Aware Locking (`SKIP LOCKED`) | ADR-0019 | `backend/app/services/background_worker.py:claim_next_task` | **COMPLIANT** |
| Lease Fencing & Zombie Reaping | ADR-0019 | `complete_task()`, `fail_task()`, `reap_zombies()` | **COMPLIANT** |
| Timezone-Aware Local Scheduler | ADR-0019 | `backend/app/services/scheduler.py` (`Asia/Kolkata` at 10:00, 17:00, 22:00) | **COMPLIANT** |
| Database Preflight & Isolation | AGENTS.md, ADR-0010 | `backend/tests/integration/conftest.py` (live check, per-test schema) | **COMPLIANT** |
| Fast Offline Checks | AGENTS.md | `uv lock --check`, `compileall`, `pytest -m "not postgres" -q` | **COMPLIANT** |
