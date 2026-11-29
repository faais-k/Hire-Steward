# FR-46 timing amendment

**Accepted on 2026-11-28.** The owner approved separate command-wall limits for feedback and full regression. Both commands must pass on the final release snapshot.

## Evidence

| Check | Restored snapshot `f4f05fef77ab` |
| --- | --- |
| Complete offline command, without instrumentation | 1,282 passed, two Redis-only skips, 172.673 s command wall on Nov 22. |
| Complete offline command, with phase and migration hooks | 1,282 passed, two Redis-only skips, 153.004 s command wall on Nov 28. The same pytest selection was retained. |
| Focused local confirmation on Nov 22 | 44 passed in 4.202 s command wall. |
| Work measured inside the Nov 28 profile | Collection 3.284 s, setup 43.352 s, test bodies 98.472 s and teardown 1.201 s. The 111 Alembic calls accounted for 29.789 s of setup. |

An earlier profile counted 294 migration calls. Reusing a migration-built SQLite image for eligible fixtures reduced repeated setup while preserving independent databases and direct migration coverage. Test bodies still exercise real cryptographic derivation, Chroma persistence and corruption recovery, loopback transport contracts, and durable approval workflows. Eliminating every remaining measured migration call would save about 30 s on this observed serial run. [Verification ledger](EVIDENCE.md).

## Approved Tier 1 timing criterion

1. The fast-feedback selection must exit 0 in **under 15 seconds command wall time** on the documented Windows development reference environment. Run the pinned selection from the repository root.

   ```powershell
   uv run --offline --locked --no-env-file pytest -q backend/tests/unit/test_compensation_policy.py backend/tests/unit/test_hybrid_matching.py backend/tests/unit/test_recovery_target_isolation.py
   ```

2. The complete `uv run --offline --locked --no-env-file pytest -m "not postgres" -q -rs` selection remains mandatory for release. Require zero failures and measure command wall time from process invocation to exit on the same reference environment with no other test suite running. The full-suite limit is **under 240 seconds**. Any declared service-only skips must pass in their dedicated suites.
3. Keep PostgreSQL, native Redis and Chroma, API contracts, frontend, and Chromium checks mandatory. Record the source fingerprint and command wall times for both selections in the release evidence.

The 240-second cap gives roughly 39% headroom over the slower intact offline result on the reference snapshot.
