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

### Verification and portability follow-up

Frozen candidate `42423eaaa5037aa7fdf6d7a6ce93b5414e93a646` passed the Windows fast gate in 3.072 seconds and the complete offline selection in 227.050 seconds command wall (1,721 passed, 3 expected skips, 132 PostgreSQL deselections). Isolated Redis 7.4.12 authentication, AOF recovery and reconnection passed (5 combined PostgreSQL/Redis cases and 2 standalone cases). The native PostgreSQL 18.4 run found two regressions, with 124 passing cases and 6 skips. Its repeatable failures and local remediation are recorded below.

| Finding | Evidence and correction |
|---|---|
| An imported submitted tracker has no delivery or alias record | The synthetic exact-reference regression reached the provider boundary before the fix. The fence now consults existing submitted history at reservation and again at the write boundary. Known history blocks a duplicate while leaving receipt proof empty. Plain JSON portability carries business records. Use authenticated encrypted recovery to preserve the full attempt and receipt ledger. |
| Stale PostgreSQL tracker returned the delivery error instead of an optimistic-version conflict | The admission lock did not replace an application already cached in the caller's SQLAlchemy session. Confirmation now reloads the tracker after the workspace lock and before checking the expected version. An independent PostgreSQL session regression confirms the original frozen material survives. |
| Backup into a new custom root raised `FileNotFoundError` | The free-space check ran before the destination existed. Create the validated root first. The restored schema test verifies relational integrity and canonical row content hashes for the historical transport acceptance and uncertain delivery. |
| A stale session could issue a permit for an already committed write intent | A real PostgreSQL test held a `RESERVED` ORM object open in one session while a second committed `WRITE_INTENT`. Before the repair, the stale session issued another permit. The locked attempt, grant, plan and tracker are now refreshed before deciding. The regression asserts one write-intent event and rejects the replay. |

The focused native rerun passed seven cases against a positively identified disposable cluster, with two expected SQLite variants skipped. Evidence is in `test-results/stage2-final-native-f4f89f9ee7/postgres.log`. The stale permit reproduction is retained in `test-results/stage2-final-native-71e5952f17/postgres.log`. The broader native and Chromium attempt against the older candidate is retained in `test-results/stage2-final-native-1116295116/`.

**Local acceptance:** `1ebc28b` passed the final local gates, including 1,722 Windows tests, 128 native PostgreSQL tests, exact-image Redis 7.4.12 recovery, 120 Vitest tests, 576 Chromium tests, and Node rehearsal and real loopback. Stage 2 hosted CI is NOT RUN. Proceed locally to Stage 3 connection custody under the approved roadmap. [Stage 2 acceptance](STAGE_2_FINAL_ACCEPTANCE.md).

## Stage 3 · connection custody

Local branch `codex/stage3-connection-custody-2026-12-12` is based on Stage 2 closeout `5045745`. Migration C is `0029_integration_connections`. The initial mounted Lever status regression failed with a missing route. Settings now reads only typed availability, ownership and operation metadata. Scoped generations fence Gmail and Lever claims and the final permit. The focused SQLite, provider-protocol and mounted contract tests passed. Final frozen verification covers the independent PostgreSQL claim and revocation paths, recovery, and a narrow-screen Settings journey. [Connection authority decision](../decisions/ADR-0049-scoped-delivery-connections.md).

**Stage 3 locally accepted** on `5819e61`. Full encrypted recovery restored historical audit and fenced the active connection. Windows, PostgreSQL, Redis, the browser and frontend passed on the candidate. Stage 4 hosted execution still needs an exact authorized sandbox form and receipt contract. Stage 5 installation needs that form contract and an approved extension identity, native host registration and distribution scope. The Stage 6 campaign may use the already verified local employer path. [Stage 3 acceptance](STAGE_3_FINAL_ACCEPTANCE.md).

## Stage 6 · local campaign through delivery

The production loopback worker used to confirm a managed campaign's already queued synthetic application after Stop. `ADR-0050` restricts those packets to the active campaign revision and current job. A separately prepared packet can still be reviewed and explicitly authorized without restarting Autopilot. The list reads actual queued, uncertain, stopped and tracked outcomes. The genuine local browser regression uses the real scan, match, policy and freeze stages before sending to a controlled employer. Both the stopped and confirmed variants passed on SQLite. Final evidence for the frozen runtime, the release blockers and the reviewed local scope are recorded in the [multi-channel acceptance report](MULTICHANNEL_FINAL_ACCEPTANCE.md). [Campaign decision](../decisions/ADR-0050-campaign-stop-and-delivery-progress.md).

## Stage 7 · available source scope

Official scoped board feeds and user-supplied hiring posts have an existing intake path. Additional hosted connectors and extraction require named permission and contract evidence. [Source scope](STAGE_7_SOURCE_SCOPE.md).

## Stage 8 · isolated upgrade and release review

The Fieldwork binary and `0020_profile_revisions` schema ran with generated fixtures in their own cluster. The frozen candidate migrated the fixture to `0029_integration_connections` and started with matching profile and evidence response hashes and a rebuilt Chroma index. An encrypted restore into a second cluster reproduced the prior state and the archived binary reopened it after restart. Windows reference-environment, Redis 7.4.12 and exact-candidate compatibility evidence is recorded in the acceptance report. Hosted CI, exact Compose and owner rollout are still open. [Final acceptance](MULTICHANNEL_FINAL_ACCEPTANCE.md).
