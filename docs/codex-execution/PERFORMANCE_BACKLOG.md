# Windows full-suite performance backlog

## Monitoring requirement

Measure and retain command wall time for every final-candidate Windows functional run of `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20`. Report the exit code, collected or accounted-for total, passes, failures, skips with reasons, deselections, start time, commit and source fingerprints before and after. Keep both the full output and the slowest test phases. The 240-second wall time remains the optimization target. [FR-46 contract](FR-46-PROPOSAL.md).

For comparable measurements, use the documented Windows reference ThinkPad T480s with its i5-8350U and 16 GB RAM. Record the Windows build, CPU, RAM, storage, power mode, Python, uv, Node, Playwright and Chrome versions. Use the existing reference-host preflight, keep other suites idle, use the same selection and timing boundaries, and record cold or warm cache conditions. Retain CPU, available RAM, paging and disk counters. Label comparisons across different machines, selections or host conditions as diagnostic. Include collection, setup, call and teardown totals from focused profile runs and the slowest fixtures. Preserve both uninstrumented acceptance times and instrumented profile times so they remain distinguishable. [Reference preflight](STAGE_0_STABILIZATION.md#controlled-windows-timing-protocol).

Establish repeatability from successive valid samples on identical source and conditions. Compare later revisions using the same protocol and record changes in the suite selection or test inventory. Investigate sustained changes outside observed baseline variation, using per-phase timings and focused replays to locate a reproducible contributor. A numerical regression trigger is **pending calibration** and does not block functional acceptance.

On December 12, `fc60fc2` passed the full functional selection with 1,708 passes in 181.253 s wall. This is one under-target observation. The run had spot resource samples and no controlled comparison window. Its slowest calls were interactive browser reopening at 6.80 s and session resume at 5.26 s. The slowest reported setup was a backup authentication fixture at 0.98 s. Complete Windows timings (local archive).

## Open performance work

| Work | Evidence and completion criterion |
| --- | --- |
| Calibrate a comparable baseline | Obtain repeatable current-candidate or successor measurements on the qualified T480s. Record variance and decide whether the evidence supports a numerical trigger. Keep the prior 310.874 s and 283.111 s misses in the history. |
| Measure residual fixture and test costs | Profile setup separately from test bodies. Earlier overlapping spans attributed 42.731 s to 17 browser executions, 11.390 s to 18 PDF extractions, 11.651 s to 55 key derivations and 5.455 s to 20 Alembic upgrades. Review changes against those measurements, with isolated database copies, Chrome dispatch coverage and cryptographic work factors intact. |
| Investigate repeatable contention and launch variation | Compare cold and warm runs with host counters and trace changes in slow test phases. Confirm a causal link before changing fixture code or attributing timing to a user process. |

[Stage 0 performance evidence](STAGE_0_FINAL_ACCEPTANCE.md#performance-evidence) · Original phase profile (local archive).
