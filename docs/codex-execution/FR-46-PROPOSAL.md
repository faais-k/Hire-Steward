# FR-46 release and performance contract

## Current policy — accepted on 2026-12-11

The owner approved retiring the 240-second Windows full-suite limit as a release gate. It remains the performance target. Record command wall time and the result against that target for every full Windows acceptance run. Earlier timing failures retain their original status.

- **Fast feedback.** The pinned selection below must exit 0 in under 15 seconds of command wall time on the documented Windows reference environment.
- **Full Windows functional acceptance.** Run `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20` on the final release candidate. Require exit 0, zero failures, the complete approved selection, justified skips, and clean isolation. Exercise service-only skips in their dedicated suites. Record the candidate commit, matching source fingerprints before and after, counts, wall time and artifacts.
- **Other required gates.** Full hosted CI must pass on the exact candidate. PostgreSQL, Redis, Chroma, frontend, browser and API contract checks remain mandatory where applicable. Security, authorization, isolation, integrity and recovery requirements retain their existing acceptance criteria.

The controlled host preflight qualifies timings for comparison. A safe functional run may proceed even when its timing cannot qualify for comparison. Keep release acceptance, performance observations and performance regression investigations separate. [Owner-approved decision](../decisions/ADR-0046-fr-46-windows-release-and-performance.md) · [Monitoring requirement](PERFORMANCE_BACKLOG.md).

## Historical policy — accepted on 2026-11-28

The owner approved separate command-wall limits for feedback and full regression. Both commands were required to pass on the final release snapshot under this policy.

### Original evidence

| Check | Restored snapshot `f4f05fef77ab` |
| --- | --- |
| Complete offline command, without instrumentation | 1,282 passed, two Redis-only skips, 172.673 s command wall on Nov 22. |
| Complete offline command, with phase and migration hooks | 1,282 passed, two Redis-only skips, 153.004 s command wall on Nov 28. The same pytest selection was retained. |
| Focused local confirmation on Nov 22 | 44 passed in 4.202 s command wall. |
| Work measured inside the Nov 28 profile | Collection 3.284 s, setup 43.352 s, test bodies 98.472 s and teardown 1.201 s. The 111 Alembic calls accounted for 29.789 s of setup. |

An earlier profile counted 294 migration calls. Reusing a migration-built SQLite image for eligible fixtures reduced repeated setup while preserving independent databases and direct migration coverage. Test bodies still exercise real cryptographic derivation, Chroma persistence and corruption recovery, loopback transport contracts, and durable approval workflows. Eliminating every remaining measured migration call would save about 30 s on this observed serial run. [Verification ledger](EVIDENCE.md).

### Original Tier 1 timing criterion

1. The fast-feedback selection must exit 0 in **under 15 seconds command wall time** on the documented Windows development reference environment. Run the pinned selection from the repository root.

   ```powershell
   uv run --offline --locked --no-env-file pytest -q backend/tests/unit/test_compensation_policy.py backend/tests/unit/test_hybrid_matching.py backend/tests/unit/test_recovery_target_isolation.py
   ```

2. The complete `uv run --offline --locked --no-env-file pytest -m "not postgres" -q -rs` selection remains mandatory for release. Require zero failures and measure command wall time from process invocation to exit on the same reference environment with no other test suite running. The full-suite limit is **under 240 seconds**. Any declared service-only skips must pass in their dedicated suites.
3. Keep PostgreSQL, native Redis and Chroma, API contracts, frontend, and Chromium checks mandatory. Record the source fingerprint and command wall times for both selections in the release evidence.

The 240-second cap gives roughly 39% headroom over the slower intact offline result on the reference snapshot.
