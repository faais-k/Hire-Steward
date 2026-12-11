# Hire-Steward — System Architecture Specification

**Product:** Hire-Steward / JobPilot  
**Architecture Style:** Typed Modular Monolith with Local-First Single Page Application  
**Runtime:** Python 3.12+ (FastAPI, SQLAlchemy, Alembic, Pydantic v2) + Node.js (React 18, TypeScript Strict, Vite)  
**Database:** PostgreSQL 17.11 (Production `jobpilot_workspace`, Test `jobpilot_test`)  

---

## 1. System Context & Overview

Hire-Steward is a local-first workbench for job discovery and application preparation. Autopilot runs local preparation against current evidence and queues public reads only for separately authorized boards. The controlled Lever and Gmail channels require their own credential, exact packet review, approval and explicit dispatch confirmation. PostgreSQL retains the durable delivery record. The live integration boundary is documented in the [acceptance matrix](../codex-execution/AUTOMATION_ACCEPTANCE.md).

```mermaid
graph TD
    User["User (Local Browser)"] -->|HTTP / Localhost:8000| ReverseProxy["ASGI Middleware Stack"]
    
    subgraph "Application Core (Modular Monolith)"
        ReverseProxy --> AuthGuard["LocalClientOnlyMiddleware"]
        AuthGuard --> APIRouters["FastAPI Routers"]
        
        subgraph "API Layer"
            APIRouters --> AIEndpoint["/api/v1/ai (Router)"]
            APIRouters --> PrepEndpoint["/api/v1/preparation"]
            APIRouters --> TrackEndpoint["/api/v1/applications"]
            APIRouters --> DiscoverEndpoint["/api/v1/jobs & /sources"]
            APIRouters --> EvidenceEndpoint["/api/v1/facts & /profile"]
            APIRouters --> SystemEndpoint["/api/v1/system"]
        end

        subgraph "Domain Engines & Services"
            AIEndpoint --> AIRouter["AI Router & Budget Tracker"]
            PrepEndpoint --> PrepEngine["Application Preparation Engine"]
            TrackEndpoint --> TrackerService["Application Tracker Service"]
            DiscoverEndpoint --> DiscoveryService["Job Discovery Pipeline"]
            EvidenceEndpoint --> EvidenceService["Candidate Evidence Service"]
            SystemEndpoint --> WorkerService["Durable Background Worker"]
        end

        subgraph "Storage & System of Record"
            PrepEngine --> DB[(PostgreSQL 17.11 System of Record)]
            TrackerService --> DB
            DiscoveryService --> DB
            EvidenceService --> DB
            WorkerService --> DB
            EvidenceService --> Blobs[("Content-Addressed Blob Storage (Evidence)")]
        end

        subgraph "AI & External Adapters"
            AIRouter --> MockAdapter["Deterministic Offline Mock Evaluator"]
            AIRouter --> GroqAdapter["Groq LPU Adapter"]
            AIRouter --> GeminiAdapter["Google Gemini Adapter"]
            AIRouter --> AnthropicAdapter["Anthropic Claude Adapter"]
            AIRouter --> OpenAIAdapter["OpenAI GPT Adapter"]
            AIRouter --> OllamaAdapter["Local Ollama HTTP Adapter"]
            
            DiscoveryService --> LeverAdapter["Lever Adapter"]
            DiscoveryService --> GreenhouseAdapter["Greenhouse Adapter"]
            DiscoveryService --> AshbyAdapter["Ashby Adapter"]
            
            PrepEngine --> SimulatedATS["Simulated ATS Engine"]
        end
    end
```

---

## 2. Core Architectural Principles

1. **Modular Monolith:** Single, highly cohesive codebase with strictly typed boundaries and clear separation of concerns (Domain, Service, Adapter, Route).
2. **PostgreSQL as Source of Truth:** Relational schema with strict foreign keys, check constraints, and declarative migrations via Alembic.
3. **Loopback-Only Security Boundary:** Requests are strictly restricted to local loopback addresses (`127.0.0.1`, `::1`). Public network listeners or remote CORS origins are blocked pre-routing.
4. **Deterministic Policy Gates:** Crucial candidate policies (such as minimum compensation floors, cooldown intervals, and evidence truthfulness) are hard-coded deterministic invariants. No probabilistic LLM or third-party estimate is ever permitted to authorize submission.
5. **Double-Blind Evaluation:** Multi-model assessment engine with PII masking, provenance audit logging, and attempt fencing to prevent late response contamination.

---

## 3. Subsystem Breakdown

### 3.1 Frontend (React 18 + TypeScript Strict + Vite)
- **Design System:** Bespoke JobPilot Design System (Navy `#0f172a`, Slate `#475569`, Emerald `#059669`, Amber `#d97706`).
- **Layout Architecture:** Dedicated `.main-content` single-container vertical scrolling. Eliminates nested overflow traps and functions cleanly at 100% browser zoom across viewports.
- **State Management:** Reactive component hooks with typed API client (`frontend/src/api/client.ts`).
- **Static Asset Serving:** Compiled production distribution served by FastAPI with `Cache-Control: no-cache, must-revalidate, max-age=0` to prevent stale asset issues.

### 3.2 Backend Service Layer
- **Candidate Profile & Evidence:** Manages candidate identity, skills, experiences, and document versions with byte-span provenance mapping.
- **Job Discovery:** Polls and normalizes postings from Lever, Greenhouse, Ashby, and manual intake. Deduplicates using SHA-256 payload hashes.
- **Job Matching:** Multi-category deterministic requirement evaluation (Mandatory, Core, Preferred) with keyword and semantic scoring.
- **Application Preparation:** Synthesizes tailored resumes, cover letters, and recruiter outreach notes citing only verified candidate facts.
- **Submission Plans:** Generates immutable application packets with cryptographic SHA-256 signatures before simulated or manual handoff.
- **Durable Background Task Worker:** Relational queue tracking tasks, worker heartbeats, and run execution records with zero external queue dependencies (Celery/Redis not required).

### 3.3 Provider Abstraction & Security
- **Credential Storage:** Keys loaded from environment (`HIRE_STEWARD_*_API_KEY`) wrapped in Pydantic `SecretStr` to prevent leakage in stack traces or logs.
- **Budget Tracking:** Pre-dispatch liability reservation enforcing a hard $5.00 spend ceiling.
- **Pluggable Transports:** Adapters support custom `httpx.BaseTransport` for 100% offline unit and integration testing without external network egress.

---

## 4. Architecture Graph Reconciliation & Modeling Boundaries

### 4.1 Graph Topological Metrics
The system context diagram in Section 1 models:
- **Node Count:** Exactly 28 nodes across 5 hierarchical subgraphs (Application Core, API Layer, Domain Engines & Services, Storage & System of Record, and AI & External Adapters).
- **Edge Count:** Exactly 31 directed communication edges representing primary control flow, request routing, and persistent storage boundaries.

### 4.2 Database Migrations
The relational storage layer is managed by Alembic through exactly 11 numbered migrations:
1. `0001_initial_schema`
2. `0002_add_missing_indexes`
3. `0003_candidate_profile_and_settings`
4. `0004_answer_bank_and_reconciliation`
5. `0005_ai_usage_and_budget_tracking`
6. `0006_application_preparation_and_plans`
7. `0007_application_attempts_and_auditing`
8. `0008_compensation_policy_tables`
9. `0009_eval_blind_attempts`
10. `0010_background_tasks`
11. `0011_plan_frozen_material`

### 4.3 Authoritative Application Lifecycle Statuses
Tracked applications strictly obey a 9-state finite state machine enforced by PostgreSQL check constraints (`ck_tracked_apps_status` and `ck_app_status_history_to_status`):
1. `SAVED` — Initial saved job opportunity.
2. `PREPARING` — Tailoring materials (resumes, cover letters, answers) in progress.
3. `READY_FOR_REVIEW` — Materials assembled; awaiting explicit candidate audit and approval.
4. `APPLIED` — Simulated or manual application successfully submitted.
5. `INTERVIEWING` — Candidate in active recruitment rounds with employer.
6. `OFFER_RECEIVED` — Candidate received employment offer.
7. `REJECTED` — Application not selected by employer (terminal state).
8. `WITHDRAWN` — Candidate voluntarily withdrew candidacy (terminal state).
9. `ARCHIVED` — Closed or inactive application record (terminal state).

*(Note: Legacy references in previous specifications to `SUBMITTED` or `ACCEPTED` are obsolete and superseded by `APPLIED` and `OFFER_RECEIVED` respectively).*

### 4.4 Explicit Graph Modeling Exclusions (What the Context Graph Does Not Model)
For readability, the high-level architecture graph intentionally abstracts several lower-level implementation details:
1. **Relational Schema Granularity:** Collapses 28 distinct relational database tables into a single `DB[(PostgreSQL 17.11 System of Record)]` node.
2. **Internal Domain Orchestration:** Omits internal inter-service call paths, such as `PrepEngine` delegating to `JobMatchingEngine`, `CandidateEvidenceService`, and deterministic policy evaluation functions (`evaluate_compensation_eligibility`, `evaluate_same_company_cooldown`).
3. **Background Worker Semantics:** Omits the durable background worker's internal polling loop, lease renewal heartbeats, concurrency locking, and execution retry policies.
4. **Double-Blind Evaluation Subsystem:** Omits the offline evaluation harness, candidate/job partition isolation, PII-stripping blinding decorators, fixture SHA-256 manifest verification, and multi-model judging workflows.
5. **Fine-Grained Middleware Pipelines:** Collapses individual HTTP interceptors (correlation ID propagation, request timing, security headers, exception handling) into the single `ReverseProxy` ASGI stack.
