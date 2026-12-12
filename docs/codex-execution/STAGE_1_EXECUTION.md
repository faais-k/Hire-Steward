# Stage 1 execution ledger

Base `e9bb4102882003e51c83c5388e3d13f93dd75db5` is the published documentation-only closeout. Application bytes match accepted Stage 0 `fc60fc2`. This local worktree is on `codex/stage1-multichannel-implementation-2026-12-12`. The owner’s December 11 plan stays in the primary checkout.

## Traceability and implementation order

| ID | Plan | Starting state and reuse | Required behavior and verification |
| --- | --- | --- | --- |
| S1-CAP | Target architecture, roadmap Stage 1, channel matrix | PARTIAL. Source flags and action names exist. Existing pinned public readers and distinct Greenhouse form route provide the transport boundary. | Typed operation, channel, evidence tier and principal. Exact provider and board scope. Project availability, expiry and reasons. Compare with existing permitted reads. Unknown or unimplemented operations cannot use a connector. |
| S1-PER | Migration A, security and roadmap Stage 1 | PARTIAL. Source, review, board allowlist, lease and budgets exist. Exact operation permission state is missing. | Persist and audit separate read grants and revision. Keep the established compatibility checks. Fence revoked or replaced authority before dispatch and page settlement. Test mid-page revocation, wrong board, expiry, supported operations and retry cursor. No write grant. |
| S1-ID | Migration A and target job identity | PARTIAL. Per-subscription native IDs and content snapshots are durable. Canonical identity and cross-source candidate aliases are missing. | Add a local workspace ID and scoped canonical identity. Use authoritative public observations for verified identity. Quarantine unverified exact aliases and conflicts. Preserve historical rows, hashes and application evidence. Test case, board and region isolation, deceptive titles/URLs, stale observations and transactional uniqueness. |
| S1-UX | Roadmap Stage 1, API surface, workflow and UX | MISSING. Existing Sources and Preparation views do not show scoped availability and identity review. | Extend existing source/subscription and job-detail responses. Use read-only Fieldwork explanations for available, blocked, manual and unresolved states. Exercise component and real browser paths. |
| S1-MIG | Migration A, acceptance and safety documents | MISSING. Alembic starts at `0026_browser_dispatches`. | Verify additive migration on fresh and existing isolated data with PostgreSQL and SQLite coverage. Preserve old writers and archive data. Document projection rollback and authority independence. |
| S1-REG | Roadmap and release gates, amended FR-46 | PARTIAL. Stage 0 passed on the accepted source. | Rerun Stage 1 local acceptance with actual counts and isolated infrastructure. Hosted Stage 1 CI requires separately authorized publication. |
| S1-FUTURE | Roadmap stages 2–8 | OUT_OF_STAGE_1. | Shared dispatch ledger, new sender or send route, applicant credential custody, extension, campaign routing and extraction providers remain later work. No live external verification is required by Stage 1. |

Sequence: test the existing HTTP and discovery boundaries, add migration A and typed policy, wire the read guards and identity evidence, integrate Sources and Preparation using existing Fieldwork components, then verify migration, recovery and the complete regression matrix. No new service or network authority is introduced.

## Milestones

1. Published only the eleven reviewed Stage 0 acceptance documents at `e9bb4102882003e51c83c5388e3d13f93dd75db5`. Both jobs passed on hosted run `48851585788`. Protected checkpoint commits and application bytes remain intact. The Stage 1 branch starts at this commit.
2. Implemented additive migration A (`0027_source_identity`), verified binding, possible aliases and independent operation revocation. Retained legacy public readers, authorization and pinned transport. Added exact scope and competing-clock checks to the existing discovery budget and page transaction.
3. Extended existing Sources, subscription and posting-detail wire contracts. Added Fieldwork explanations for operation availability, permission expiry and posting identity. The first focused backend run and typed/build/Vitest frontend passed. Tests cover deny-by-default, CSRF, exact tenancy, expiry, conflicting aliases, ambiguous IDs and revocation while an HTTP response is in flight.
4. Recorded the first full Windows failure and reproduced its obsolete SQLite fixture in isolation. Updated it to use the existing migrated fixture and retained its assertions. On frozen source `3bf0db73794c36f015a835567f5be15890296207`, the full functional run passed and the fast test gate remained below 15 seconds. Native PostgreSQL migration and discovery checks passed, as did the private Redis AOF recovery drill and 575 Chromium cases. The test and evidence manifest is in the [final acceptance report](STAGE_1_FINAL_ACCEPTANCE.md).

## Current Stage 1 component flow

```mermaid
flowchart LR
    S[Sources and Preparation] --> A[Existing FastAPI routes]
    A --> P[Read-only identity and permission projections]
    A --> D[Discovery and Greenhouse question preview]
    D --> G[Exact operation and persisted rate budget]
    G --> R[Existing pinned public GET]
    R --> F[Permission revision and discovery fence]
    F --> H[(PostgreSQL observations and canonical identity)]
    H --> P
    F --> Q[Reviewed form-question response]
```

The write paths for existing application channels keep their separate authorization and settlement. Stage 1 introduces no path from a capability row to a submission.
