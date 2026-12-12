# Multi-channel implementation execution

## Baseline

Stage 0 is hosted-verified at `fc60fc2` with closeout `e9bb410`. Stage 1 is locally accepted. Its clean 34-path local candidate is `5f25f226c29e0f55a8f570b83b20d0753c578593`, tree `e0ee955b30c7b60cb032a74190731f1a0b0fac70`. Its tested runtime source `3bf0db73794c36f015a835567f5be15890296207` is byte-identical. Prior scan evidence recorded no sensitive added-line matches and source fingerprint `d845f38eb34601cb7b3f4bcb0cebba47276f22b31600fadc48836ffb98749490`. Hosted Stage 1 CI is NOT RUN. Its existing branch and exact manifest are ready for owner review. [Stage 1 acceptance](STAGE_1_FINAL_ACCEPTANCE.md).

## Active Stage 2

Local branch `codex/stage2-submission-ledger-2026-12-12` in `test-results/stage2-worktree`, based on Stage 1 closeout. Last accepted migration `0027_source_identity`. Primary worktree and unpublished roadmap are separate.

- **S2-I:** Add immutable references for canonical intent, action grant, attempt and typed receipt. Backfill authoritative legacy observations while retaining their original records. A legacy claim is ambiguous after restart. A legacy email acknowledgement proves transport acceptance only.
- **S2-F:** Wire the current channel facades through the same transactional reservation. Preserve exact byte review, synthetic browser destination, worker lease and all FR-37 gates. Shared claims block alternate channels when a possible effect exists.
- **S2-R:** Expose durable state and scoped candidate attestation. Keep uncertain records blocked when confirmation is unavailable. Verify existing UI and real controlled end-to-end paths.

The baseline regression observed a synthetic Lever transport invocation after a candidate manually recorded the same exact posting under a second observation. The Stage 2 fence now denies that second route. Migration `0028_submission_ledger`, channel permits, typed proof projection and candidate reconciliation are present in the local worktree. The focused SQLite and mounted contracts passed 73 tests, with 43 cases deselected by that targeted command. A prior mounted contract run found that it exercised only reconciliation denial. The amended test also records an attestation for a real isolated application and retained unknown attempt. A separate affected suite passed 43 cases before the additional route and UI checks. The locked build and 120 frontend unit tests passed.

The native PostgreSQL 18.4 development run passed 29 cases with one SQLite concurrency skip and 26 deselections. The Chromium application workflow passed all 46 cases, including the new persisted Pipeline proof after reload. Subsequent hardening added a second alias check before permit, unresolved historical exact-reference coverage, and encrypted archive verification for a populated ledger. The updated focused SQLite and mounted contract run passed 74 cases, 44 deselected. The latest changes still require native PostgreSQL and candidate regression evidence. [Ledger decision](../decisions/ADR-0048-shared-submission-ledger.md).

Next executable actions: run the Windows fast and offline functional gates on the frozen Stage 2 source. Run the native PostgreSQL workflow and browser checks with the positively identified dedicated clusters. Inspect the encrypted archive result and update the final stage verdict before advancing.
