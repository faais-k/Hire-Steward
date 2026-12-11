# Hire-Steward live automation

The December 4 continuation adds a controlled official Lever application channel, read-only provider checks and one campaign action that can start approved-board polling before local preparation. The authoritative status for those changes is in the [current acceptance matrix](AUTOMATION_ACCEPTANCE.md). The baseline and earlier implementation records below preserve their original scope.

## Baseline audit

The audit covers Fieldwork commit `6bd678159abcd9763de10fb74e54727fe6d85d84` and was completed before changing application source. Implementation status and authorization describe different questions. A local contract test establishes interface behavior in its test environment.

| Capability | Status | Source and gap |
| --- | --- | --- |
| Greenhouse, Lever and Ashby public posting reads | LIVE_VERIFIED | The narrowly approved historical reads returned HTTP 200. The recorded Ashby compensation was EUR and failed the INR approval policy. See [execution evidence](EVIDENCE.md). Recurring polling for a particular owner board still needs authorization. |
| Board subscriptions and scheduled discovery | IMPLEMENTED_UNVERIFIED | `source_registry.py`, `job_discovery.py` and the scheduler implement gates, pagination, checkpoints, cooldowns and queue recovery. The Fieldwork launcher forces live discovery off. Provider-level terms review does not establish permission for every employer or operation. |
| Hosted AI transport and spend accounting | IMPLEMENTED_UNVERIFIED | Transport contracts and the PostgreSQL ledger exist. Owner launch has no hosted credentials and live paid calls have no current approval. |
| Hosted workbench drafting | BLOCKED | `ai_router.py` fences hosted modes. The preparation route supports deterministic and Ollama drafting. Data sharing, supported model selection, per-call spend approval and structured dispatch remain work. |
| Installed local Ollama inference | BLOCKED | The app supports an explicitly selected local model. The runtime and model have no owner verification. |
| Candidate evidence | IMPLEMENTED_UNVERIFIED | Documents, stored-byte checks, candidate fact provenance and Chroma retrieval operate locally. Verify owner visibility during rollout. |
| Matching and eligibility | PARTIALLY_IMPLEMENTED | Deterministic request-time matching, explicit approval, compensation, consent and cooldown gates exist. Campaign criteria such as location and sponsorship need enforcement before unattended processing. |
| Worker and scheduler | PARTIALLY_IMPLEMENTED | Leased tasks, Redis dispatch, recovery and discovery continuation exist. Only discovery and two maintenance handlers are registered. |
| Autonomous campaign, durable dependent stages and controls | MISSING | A campaign lacks its own configuration, consent, job state, stage dependencies and emergency stop. |
| Resume, cover letter, questions and recruiter drafts | PARTIALLY_IMPLEMENTED | Preparation generates editable local drafts and freezes hashed packets. Candidate facts, provenance and reuse consent already drive review. Automated generation and validated PDF/DOCX export remain work. |
| External application dispatch | MOCK_ONLY | Offline rehearsal persists synthetic attempt outcomes. The real workflow is explicit manual handoff and recorded submission. |
| External attempt reconciliation and browser form workflow | MISSING | There is no employer adapter with persisted intent, authoritative receipts, lawful browser assistance or uncertain-outcome reconciliation. |
| Gmail OAuth, draft and send | MISSING | Existing recruiter drafts can be edited and copied. There is no app-owned Google token flow, verified recipient policy, or persisted external message identity. |
| Follow-ups and notifications | PARTIALLY_IMPLEMENTED | Pipeline persists due dates and shows in-app reminders. No background notification delivery exists. |
| Fieldwork Autopilot screen | MISSING | Existing screens show operational state, jobs and tracked applications. Campaign controls and outcomes need their own view. |

## Execution design

Reuse the PostgreSQL and Redis work queue. A separate scheduler or an automation platform would duplicate its ownership and recovery semantics. Keep campaign config and per-job transitions in PostgreSQL, and use the existing lease and idempotency fences for tasks. Advance from deterministic matching through reviewed evidence and material validation. Missing or uncertain inputs route to review. Leave manual handoff available independently of live adapter permissions.

1. Deploy exact Fieldwork with the prior verified backup and the accepted schema-compatible rollout boundary. Build away from active assets. Verify the owner mount IDs, migration, record fingerprints, assets and all fourteen views. Keep workers and all external dispatch disabled during this rollout.
2. Introduce a private, opt-in launcher configuration with an explicit key allowlist. Preserve process-supplied configuration precedence and fixed owner connection overrides. Introduce a separate explicit discovery launch switch requiring workers and the existing source checks.
3. Route hosted drafting through a bounded public-requirements ranking operation. Match canonical candidate facts and render locally. Use an explicit allowlisted supported model, approval bound to the posting and provider, calculated spend limits, validated structured output and the existing durable liability ledger.
4. Add a default-off persisted campaign with independently revocable permissions. Internal jobs use current active snapshots and scope settings, preserve user edits, and create only new reviewable packets. Add interruption, duplicate delivery and stage-transition tests before enabling it on any owner data.
5. Choose a provider-specific submission workflow with a supported authorization model. Implement durable intent, exact packet binding, destination checks, caps, ambiguous outcome handling and reconciliation in a sandbox first. Apply the same pattern to verified email recipients with separately authorized Gmail OAuth.
6. Connect the campaign and operator controls to Fieldwork. Verify data recovery and publishing gates independently of live provider permission. Keep live send, submit and paid calls disabled until each authorization is recorded.

The prior no-go required a new backup and drill. The owner now accepts the existing verified backup for this schema-compatible Fieldwork deployment. That acceptance applies to this deployment. Future migrations and externally consequential actions retain their own gates.

## Implementation progress

Fieldwork has been deployed at exact commit `6bd6781`. During follow-up the services were stopped and the launcher record was stale. The controlled restart confirmed the dead PID, verified the container IDs, started the same installed release and passed the data fingerprints and 14 browser views. The final startup after isolated verification confirmed a single loopback listener for the exact archive. [Execution evidence](EVIDENCE.md#owner-restart-after-isolated-verification).

The separate checkout now has a private provider configuration file, exact source-board controls, and per-request Groq ranking with public-word projection and durable spend approval. Local Autopilot adds a default-off, bounded campaign with persisted candidate stages, deterministic policies and draft review. Its worker and scheduler use the existing queue. No application or email dispatch handler is enabled by the campaign.

```mermaid
flowchart LR
    UI[Fieldwork workbench] --> API[Loopback FastAPI]
    API --> PG[(PostgreSQL canonical state)]
    API --> Evidence[Private evidence files and Chroma index]
    Scheduler[Local scheduler] --> PG
    PG --> Worker[Leased worker with Redis dispatch]
    Worker --> Draft[Match, policy check and draft review]
    Worker -->|Exact approved board| ATS[Public ATS listing API]
    API -->|Explicit form preview for approved board| ATS
    Draft --> UI
    API -->|Public vocabulary and one-use spend approval| Groq[Groq ranking]
    API -->|Verified recipient and confirmed frozen message| Gmail[Google Gmail send]
    API -->|Explicitly approved controlled posting and reviewed packet| Lever[Lever Postings submission]
    Lever -->|Verified provider receipt| PG
```

| Channel | Supported capability in this checkout | Verification |
| --- | --- | --- |
| Greenhouse | Approved public board reads and a bounded current-form preview. Employer-controlled submission credentials are separate. [Official Job Board API](https://docs.greenhouse.io/job-board.html#retrieve-a-job) | Historical approved public board GET. Form preview verified against mock responses. No application submission. |
| Lever | Approved public board reads. Posting submission requires a key owned by a Lever account administrator. [Official Postings API](https://github.com/lever/postings-api) | Historical approved public GET and latest isolated contracts. No application submission. |
| Ashby | Board-scoped reads and structured compensation provenance. Application submission requires `candidatesWrite`. [Official application endpoint](https://developers.ashbyhq.com/reference/applicationformsubmit) | Historical approved public GET and latest isolated contracts. No application submission. |
| Browser handoff | Existing candidate-reviewed packet and manual destination. No site-specific automated form adapter has an approved sandbox. | Verified Fieldwork local workflow and synthetic browser checks. |
| Groq | An opt-in, topic-ranking call with a durable, one-use approval. [Structured outputs](https://console.groq.com/docs/structured-outputs) | Mock transport verified. Live spend NOT AUTHORIZED. |
| Gemini, OpenAI, Anthropic | Existing keyed provider adapters and ledger. No active hosted workbench drafting route for these providers. | Local transport contracts. Live spend NOT AUTHORIZED. |
| Gmail | Desktop OAuth, encrypted token storage and refresh, revocation and one explicitly reviewed send for an approved recipient and packet. Contact-only drafts remain local. Unknown outcomes require manual reconciliation. [Google desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) | Mocked token exchange, send and revocation with a real local callback. No owner sign-in or send. |
| Word and PDF materials | Separate reviewed resume and cover letter downloads in both formats. Text is rendered literally. PDF uses embedded Bitstream Vera, with DOCX available for characters it cannot represent. | Word parser round-trip, searchable PDF extraction and three PDF pages inspected. Word rendering and pagination remain unverified. |

### PDF dependency gate

Disposable copies of the current manifest failed `uv lock --offline` with both ReportLab pins. The cache could resolve metadata for `4.2.5` but lacked the required `chardet` distribution, and uv also flagged Pillow during resolution. The cache had no resolvable `5.1.3` release. ReportLab documents security fixes in releases 5.0, 5.1 and 5.1.3 that the old cached build predates. [5.0 release notes](https://docs.reportlab.com/releases/notes/whats-new-50/) · [5.1 release notes](https://docs.reportlab.com/releases/notes/whats-new-51/) · [5.1.3 release notes](https://docs.reportlab.com/releases/notes/whats-new-513/)

The owner subsequently approved fetching a maintained renderer and its dependencies from official PyPI. ReportLab 5.1.3 and Pillow 13.0.0 were added to the lock. The PDF route preserves supported glyphs as searchable text. Glyphs unavailable in the bundled font fail explicitly, including the tested Malayalam and CJK text and the rupee symbol. [Verification evidence](EVIDENCE.md#december-3-owner-fieldwork-and-automation-development).

## Docker inventory and retention

Ports below bind to `127.0.0.1`. Only the owner services in this inventory ran after the restart. The historical fixture containers are stopped and were preserved. The current test harness still references the E2E and PostgreSQL fixtures and the November 20 Redis fixture. The remaining stopped fixtures retain their named or anonymous volumes. Their removal would require proof that their recovery artifacts and reproduction use are obsolete. No pre-existing container, image or volume was removed.

| Container | ID prefix | Image | Port | Compose project and data ownership | Before restart / after |
| --- | --- | --- | --- | --- | --- |
| `autonomous-job-search-agent-db-1` | `a07756e322a2` | `postgres:17.11-bookworm` | 5432 | `autonomous-job-search-agent`, personal `autonomous-job-search-agent_postgres-data` | Stopped / healthy |
| `autonomous-job-search-agent-redis-1` | `7de308d8be79` | `redis:7-alpine` | 6379 | `autonomous-job-search-agent`, personal `autonomous-job-search-agent_redis-data` | Stopped / healthy |
| `hire-steward-rc-1129-redis-1` | `271be7006b25` | `redis:7-alpine` | 55929 | `hire-steward-rc-1129`, named fixture volume | Stopped / stopped |
| `hire-steward-codex-redis-compose-1120-redis-1` | `9d48fdb72200` | `redis:7-alpine` | 55741 | `hire-steward-codex-redis-compose-1120`, named fixture volume | Stopped / stopped |
| `hire-steward-codex-redis-compose-1119-redis-1` | `0e28a2268539` | `redis:7-alpine` | 56380 | `hire-steward-codex-redis-compose-1119`, named fixture volume | Stopped / stopped |
| `hire-steward-codex-postgres-e2e-1119` | `4f43784817a9` | `postgres:17.11-bookworm` | 55440 | Standalone Chromium fixture, anonymous volume | Stopped / stopped |
| `hire-steward-codex-postgres-test-1119` | `03e0b85018d4` | `postgres:17.11-bookworm` | 55439 | Standalone PostgreSQL test fixture, anonymous volume | Stopped / stopped |
| `hire-steward-codex-redis-1119` | `0af71662e376` | `redis:7-alpine` | 56379 | Standalone Redis fixture, anonymous volume | Stopped / stopped |
