# Stage 0 stabilization evidence

**December 11 · release NO-GO.** The working tree is based on the published WIP checkpoint `6d496af923a8790109c2112a4acf1d4a1700cace` on `codex/stage4a-checkpoint-2026-12-11`. The installed Fieldwork, existing data, credentials and volumes remain protected. This is a local test-only stabilization. The architecture plan is unchanged, and the stage's fixes have not been committed or published.

## Hosted baseline

Owner-supplied authenticated logs for run `48728214888`, job `149790864660` report 19 failed, 1,785 passed and 20 skipped. Eighteen failures were evidence inventory. One was `test_browser_executor_persists_loopback_employer_receipt[sqlite-confirmed]`. The combined backend step failed, so the frontend, rehearsal, loopback and full Chromium steps did not run. The exact original browser reason was absent from the failing assertion. New hosted execution needs a separately approved branch commit and push. [Baseline CI job](https://github.com/faais-k/Hire-Steward/actions/runs/48728214888/job/149790864660).

## Linux reproduction and local changes

An exact Git archive of the WIP commit ran in a separate Ubuntu 24.04.5 WSL directory with Python 3.12.3, locked Python and npm dependencies, and a private Chrome mount. The initial 19-case selection failed before fixes. The inventory fixture created paths under `/tmp`, and the production inventory rejects that ancestor by policy. The inventory fixture now uses a private user-home directory on POSIX and preserves the existing Windows temporary-directory behavior. The test coverage retains invalid-segment and link checks, plus separate negative cases for a `tmp` segment and a real excluded root.

Without configured Chrome, the browser case returns `BROWSER_EXECUTOR_UNAVAILABLE`. The direct launch probe independently reported that the Chromium `chrome` channel executable was absent. The official Chrome executable and missing runtime libraries were extracted into the synthetic lab, mounted only in a private namespace, and launched by an unprivileged test user. Chrome `159.0.8154.58`, Node `24.14.1` and the same locked test ran the exact browser case successfully. The focused selection then passed 21 of 21. This establishes the cause of the local missing-executable failure. The exact hosted failure mechanism remains undetermined. The integration assertion now reports the safe reason code on a failed preview. No browser or production policy change was made. Original failing selection (local archive) · Local launcher probe (local archive) · Fixed selection (local archive).

From the isolated Ubuntu source archive, run the exact two original selections as follows. Keep the runtime evidence and vector roots outside the archive and leave owner database and provider variables unset. Comparing the same command with and without the private Chrome executable mount isolates the local browser dependency condition.

```bash
uv run --offline --locked --no-env-file pytest -q --tb=short \
  backend/tests/unit/test_evidence_inventory.py \
  'backend/tests/integration/test_lever_dispatch_workflow.py::test_browser_executor_persists_loopback_employer_receipt[sqlite-confirmed]'
```

The staged local commands, environment isolation and private Chrome mount are preserved in the Ubuntu runner (local archive) and namespace wrapper (local archive).

The final frozen candidate passed the exact Linux selection again and the full offline Python selection. The latter ran 1,679 passes, 22 expected platform and Redis skips, and 125 PostgreSQL deselections in 218.23 seconds of pytest time, exit 0. This exercised the mounted browser case in full-suite order and did not reproduce the hosted failure with Chrome present. Final targeted Linux selection (local archive) · Linux complete offline runner (local archive).

Linux lock verification, Python compilation, frontend TypeScript, all 118 Vitest cases and the production frontend build passed. The Linux Node rehearsal passed 14 of 14 and the real loopback executor suite passed two of two. Each command exited 0. The browser tests used synthetic employers and the build wrote assets only in the isolated lab. Frontend (local archive) · Rehearsal (local archive) · Loopback (local archive).

The Windows Chromium harness installed locked dependencies and built fresh assets from a separate directory. After the run, all 656 scoped source files matched the working tree byte for byte. The focused evidence suite passed 18 of 18 in 70.797 seconds. The full Chromium suite passed 574 of 574 in 424.391 seconds of harness wall time. Both exited 0. The harness verified two new synthetic PostgreSQL databases, showed zero remaining test schemas in both and stopped the positively identified disposable cluster. The owner application and data were outside the harness. Native harness report (local archive) · Focused Chromium (local archive) · Full Chromium (local archive).

## Windows timing investigation

Earlier measurements and host samples remain in the [Stage 4A evidence](EVIDENCE.md#stage-4a-stabilization--december-11). Repeated execution of the same SQLite migration chain was a measured bottleneck in tests that exercise behavior at the migration head. Eight test modules now load per-test copies of the existing, migration-built head schema. The helper uses the same engine configuration and independent databases, with a direct Alembic fallback for SQLite builds without serialization. Actual upgrade-from-old tests retain their original upgrade calls. In the same 56-test selection, Alembic fell from 38 calls and 10.531 seconds to 3 calls and 0.701 seconds. Pytest setup fell from 8.220 to 0.786 seconds. Calls and imports also varied, so these timings isolate a setup improvement and leave whole-run variance unresolved. A direct comparison of independent in-memory databases matched schema, constraints and seed values after normalizing migration timestamps and ordering. An isolated write changed only its own database. Before profile (local archive) · After profile (local archive) · Schema comparison (local archive).

Final Stage 0 test fingerprint `f1fec30cd63475a898012b2a12105465409860a07b29328a8756c7d565018c51`. The timing runner verified the fingerprint before and after. All timing commands used disposable storage and `uv run --offline --locked --no-env-file`. The complete selection remained `pytest -m 'not postgres' -q -rs --durations=20`.

| Check | Wall time | Tests and exit | Gate |
| --- | ---: | --- | --- |
| Windows full 1 | 233.503 s | 1,698 passed, three expected skips, 125 deselected, exit 0 | PASS for this run |
| Windows full 2 | 259.067 s | 1,698 passed, three expected skips, 125 deselected, exit 0 | FAIL against 240 s |
| Windows fast | 3.949 s | 50 passed, one expected platform skip, exit 0 | PASS against 15 s |

The full runs differed by 25.565 seconds. The first started at 8% sampled CPU with 3,917 MB free and left only 6.497 seconds of timing margin. The host process counters showed 197.84 accumulated CPU-seconds from surviving Windows PowerShell processes during run 2. A follow-up read-only sample found a persistent PowerShell started at 12:56:54 IST under the `agy.exe.old.6637c9c3` parent, using 1.94 CPU-seconds in two seconds. The desktop also showed page reads and disk I/O. These measurements establish concurrent work, without attributing the entire timing miss to any process or antivirus. Both Docker daemon named pipes were absent. Redis 7 runtime and AOF recovery remain **NOT RUN**. Full run 1 (local archive) · Full run 2 (local archive) · Fast run (local archive) · Run 2 host counters (local archive).

## Final gates

| Gate | Result | Evidence or remaining dependency |
| --- | --- | --- |
| Linux evidence inventory | PASS | 20 inventory checks passed within the exact 21-case selection. Original production exclusions stayed in force. |
| Linux exact browser case | PASS | Passed with local Chrome in isolation and in full-suite order. Exact hosted failure reason remains unresolved. |
| Linux and Windows offline functionality | PASS | Linux 1,679 passed. Windows twice at 1,698 passed. All exited 0. |
| Lock, compilation, TypeScript, frontend build and Vitest | PASS | Locked Linux checks and 118 Vitest cases passed. |
| Browser rehearsal, local loopback and full Chromium | PASS | 14 rehearsal, two Node loopback, 18 focused Chromium and 574 full Chromium passed. |
| FR-46 Windows fast | PASS | 3.949 seconds against 15 seconds. |
| FR-46 Windows full | FAIL | 233.503 and 259.067 seconds against 240 seconds. Repeatable headroom is unestablished. |
| Redis 7 authentication and AOF recovery | NOT RUN | Windows Docker daemon pipes unavailable. Requires an isolated supported runtime. |
| Hosted baseline CI | FAIL | Run `48728214888`, job `149790864660`, 19 failures. |
| Hosted CI on these fixes | NOT RUN | Commit and push to a new isolated branch require separate owner approval. |

Stage 0 local changes are ready for review. Release remains **NO-GO** pending repeatable Windows timing, Redis 7 runtime and post-fix hosted CI. Resume with a quiet-host timing window and an available isolated Docker fixture. After publication approval, stage only the reviewed fixes and verify every required hosted step on the exact pushed SHA.

## Files changed in this stage

- `backend/tests/unit/test_evidence_inventory.py` — portable fixture and exclusion regressions.
- `backend/tests/integration/test_lever_dispatch_workflow.py` — safe browser reason in assertion output.
- `backend/tests/unit/test_adversarial_m2.py`, `test_answer_bank_consent_remediation.py`, `test_application_preparation.py`, `test_data_portability.py`, `test_preparation_and_simulation.py`, and `test_submission_plan_and_dry_run.py` — reuse migration-built SQLite fixture.
- `backend/tests/integration/test_data_portability_complete.py` and `test_twelve_journeys_end_to_end.py` — use fresh copies of the same migration-built schema for test API and restore fixtures.
- `docs/codex-execution/STAGE_0_STABILIZATION.md`, `docs/codex-execution/STATUS.md` and `docs/memory.md` — durable audit and resume point.

## Stage 0B continuation

### Fixture audit and Windows profile

The Stage 0 inventory fixture changes only where synthetic files are created. Production still rejects excluded absolute ancestors, traversal and malformed relative selections. The file and directory gates retain `lstat`, hardlink count checks, reparse detection and no-follow opening. The focused Linux selection includes the hardlink and symlink case, invalid selection cases and an excluded-root case.

The eight Stage 0 SQLite fixture changes retain their own engines and independent writes. The copied migration-head image includes the same columns, indexes, constraints and initial data. Generated migration timestamps and SQL ordering are the normalized differences in the schema comparison. Tests with explicit historical steps still execute Alembic, including the answer consent fix, reassessment of a legacy compensation record and profile revision migration. The browser preview test still requires `PREVIEW` and reports the safe reason separately on failure.

The instrumented Windows profile on `f1fec30cd63475a898012b2a12105465409860a07b29328a8756c7d565018c51` passed 1,698 tests and took 323.254 seconds of diagnostic wall time. Collection took 2.647 s, setup 48.830 s, test calls 254.961 s and teardown 2.612 s. Within those phases, 17 browser executions took 42.731 s, 18 PDF extractions 11.390 s, 55 key derivations 11.651 s, and 20 real Alembic upgrades 5.455 s. The browser and cryptography checks remain intact. Four host samples showed 591–912 MB available memory, 22–92% sampled CPU and 15–3,516 pages read per second. In a separate eight-second sample, the test Python process consumed 7.80 CPU-seconds, one Chrome process consumed 5.77 and an Antigravity helper consumed 1.91. The samples establish host activity and memory pressure during the diagnostic. They leave the allocation of timing variance and any antivirus contribution undetermined. Full profile (local archive) · Memory and disk samples (local archive) · Process sample (local archive).

With the same 31-case Windows selection, batching eight launcher refusals and five independent dotenv parser cases cut child processes from 18 to 7. Operational hardening test phases fell from 11.249 to 6.423 seconds. The two new fixture setups took 1.45 s and 0.91 s in the focused run. Each launcher call uses the real script in a child scope, with its bytes copied to a synthetic directory that contains no owner `.env`. Each parser case still reads its own file, retains its original parsed-key and exception assertions, and is reported independently by pytest. The occupied-port, read-only identity and verifier checks still use separate PowerShell processes. Before (local archive) · After (local archive).

```powershell
uv run --offline --locked --no-env-file python test-results/stage0-profile.py backend/tests/unit/test_operational_hardening.py backend/tests/integration/test_full_workflow_end_to_end.py
pwsh -NoProfile -NonInteractive -File test-results/stage0b-acceptance.ps1
```

### Frozen Windows acceptance

The candidate fingerprint was `b8c2089bb71dedf3f476f9f1ca00cd3a2a8572342fc75d784c9870492576c94d` before and after each trial. The full acceptance command remained `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20`. The harness ran both trials sequentially, with isolated storage and inherited service credentials removed.

| Windows gate | Wall time | Functional result | Timing verdict |
| --- | ---: | --- | --- |
| Full trial 1 | 310.874 s | 1,698 passed, three skips, 125 deselected, exit 0 | FAIL |
| Full trial 2 | 283.111 s | 1,698 passed, three skips, 125 deselected, exit 0 | FAIL |
| Fast feedback | 3.752 s | 50 passed, one skip, exit 0 | PASS |

The full runs differed by 27.763 seconds and both exceeded 240 seconds. Antigravity IDE activity accounted for 71.27 and 113.60 CPU-seconds among surviving processes during the two runs. The Windows host had 1,896 and 1,959 MB of free memory at the respective starting samples. These counters explain why both runs were recorded as shared-host measurements and leave causality for the measured timing differences open. No unrelated processes were stopped. The prior Stage 0 results, the instrumented diagnostic and both new acceptance misses remain recorded. Trial 1 (local archive) · Trial 2 (local archive) · Fast run (local archive) · Before/after fingerprints (local archive) · Trial 1 host (local archive) · Trial 2 host (local archive).

### Hosted verification plan

The authenticated connector confirmed the backend failure and that frontend, rehearsal, loopback and Chromium steps were skipped. The job logs identify Ubuntu image `20261129.29`, whose inventory lists Chrome 158.0.8127.88. The workflow already uses Playwright's system `chrome` channel. The original assertion omits the executor's reason, so the first launch outcome remains undetermined. The local Ubuntu test passed with Chrome 159. The hosted services use PostgreSQL 17 with a dedicated `jobpilot_test` database and Redis `7.4-alpine` without Compose authentication or AOF settings. Chromium uses a separate `jobpilot_e2e` database. [Original job](https://github.com/faais-k/Hire-Steward/actions/runs/48728214888/job/149790864660) · [Exact runner image inventory](https://github.com/actions/runner-images/blob/ubuntu24/20261129.29/images/ubuntu/Ubuntu2404-Readme.md#browsers-and-drivers).

After explicit publication approval, branch from the preserved checkpoint using a fresh name such as `codex/stage0b-ci-2026-12-11`. Stage the ten reviewed Stage 0 test modules and the Stage 0B `backend/tests/unit/test_operational_hardening.py` change by explicit path. Keep the architecture plan, private excluded files and ignored test artifacts out of that commit. Review the staged diff and its fingerprint, scan staged bytes for credentials and personal data, and push that single branch normally to the verified `faais-k/Hire-Steward` origin. Match the hosted run's head SHA to the pushed commit. Inspect checkout, lock, compilation, dependency install, backend including PostgreSQL, frontend, rehearsal, loopback and Chromium steps individually. If the browser case fails, capture the new reason code before changing Chrome setup. The preserved checkpoint stays on its existing SHA. Inspection of the original logs was read-only.

### Redis 7 runtime and AOF

The WSL lab retrieved the exact Compose tag `docker.io/library/redis:7-alpine`. It verified the registry's index, selected the Linux amd64 image at digest `sha256:e4ee3e03ce8f75471f40937a7c6b2b0e500390b6812fcdf5cb32c01295ded446` and verified its configuration and layer digests before extracting Redis 7.4.12 and its Alpine libraries. The lab ran the Compose configuration generator with a disposable password and file path. It used a new loopback-only network namespace and a disposable data directory. The server ran as an unprivileged Linux user on a reserved loopback port.

The engine accepted the correct credential, rejected missing and wrong credentials, and the application handled both a wrong and malformed credential. The server reported `appendonly yes`, `appendfsync always` and `protected-mode yes`. A controlled `SHUTDOWN NOSAVE` left AOF files and no RDB snapshot. The original client reconnected after starting the same binary with the same data directory, recovered the exact test value and reclaimed the same pending Stream entry. The production worker used canonical SQLite fallback during the outage and reconciled a new task through Redis after reconnecting. Both tasks committed one durable audit effect each, and queue counts were invalidated. The separate Redis-only transport selection passed two tests, with five PostgreSQL-marked Redis tests deselected. The test server shut down again and the generated credential file was removed. This verifies the exact runtime and settings under WSL. Docker Compose orchestration and the combined PostgreSQL/Redis service cases remain unrun on this candidate. Image provenance (local archive) · Runtime and AOF checks (local archive).

The reproducible lab commands are below. Use the exact private path printed by the first command for the second. A complete sequential regression runner also contains these commands. Image extractor (local archive) · Runtime checks (local archive) · Regression runner (local archive).

```powershell
$helpers = '/mnt/c/projects/Personal/AI-ML/AI-ML/Autonomous-Job-Search-Agent/test-results'
$redisImage = @(wsl -d Ubuntu-24.04 --exec bash "$helpers/stage0b-redis.sh" download)
if ($LASTEXITCODE -ne 0) { throw 'Redis fixture download failed.' }
$redisLab = $redisImage | Where-Object { $_.StartsWith('Isolated Redis lab: ') } |
    ForEach-Object { $_.Substring('Isolated Redis lab: '.Length) }
wsl -d Ubuntu-24.04 -u root --exec unshare --net -- bash "$helpers/stage0b-redis.sh" run $redisLab
```

### Final Stage 0B gates

| Gate | Result | Evidence |
| --- | --- | --- |
| Evidence inventory and fixture audit | PASS | Exact Ubuntu selection passed 21 tests, including 20 inventory tests and the original browser case. A fresh comparison verified migration-head schema and seed equivalence and independent SQLite writes. |
| Windows offline Python | PASS | Both full trials exited 0, each with 1,698 passed, three skips and 125 deselections. |
| FR-46 fast, under 15 s | PASS | 3.752 s. |
| FR-46 full, under 240 s | FAIL | 310.874 and 283.111 s on the same final fingerprint. |
| Redis 7 runtime and AOF | PASS | Official image binary and Compose settings passed in isolated WSL. Two real Redis transport tests, controlled AOF restart and application reconnection passed. |
| Docker Compose orchestration and PostgreSQL-marked Redis cases | NOT RUN | WSL verified the exact binary and settings without Docker. Five Redis/PostgreSQL cases were outside that Redis-only acceptance run. |
| Lock, compilation and frontend | PASS | Locked deps, Python compilation, TypeScript, Vite production build and 118 Vitest passed. |
| Browser rehearsal and real loopback delivery | PASS | 14 rehearsal cases and two real loopback executor tests passed. |
| Native Chromium and PostgreSQL-backed journeys | PASS | Separate evidence selection 18 passed in 48.875 s. Full Chromium 574 passed in 373.047 s. Both exited 0. |
| Original hosted CI | FAIL | Run `48728214888`, job `149790864660`, 19 failures. The original browser reason remains unresolved. |
| Exact-fix hosted CI | NOT RUN | Waiting for explicit approval to publish an isolated branch. |

The native Chromium copy matched all 656 scoped source files byte for byte. The two positively identified synthetic PostgreSQL databases had zero remaining test schemas and the lab cluster stopped cleanly. The final regression runner recorded exit 0 for each local check it ran and the same candidate fingerprint before and after. Linux focused (local archive) · Frontend (local archive) · Rehearsal (local archive) · Loopback (local archive) · SQLite equivalence (local archive) · Native Chromium report (local archive) · Final exits and source identity (local archive).

Stage 0B additionally changed `backend/tests/unit/test_operational_hardening.py`, this ledger, `docs/codex-execution/STATUS.md` and `docs/memory.md`. The preceding Stage 0 file list remains intact. The Git index is empty, `git diff --check` passed and the checkpoint HEAD stayed at `6d496af923a8790109c2112a4acf1d4a1700cace`. The architecture plan, Fieldwork and owner data remain protected.

**Release NO-GO.** Repeatable Windows performance and exact-candidate hosted verification remain open. Resume timing during a quiet host window with the unchanged command. Hosted verification has a prepared isolation and staging plan and requires separate publication approval.

## Stage 0C hosted verification preparation

### Exact publication candidate

The primary source fingerprint remains `b8c2089bb71dedf3f476f9f1ca00cd3a2a8572342fc75d784c9870492576c94d`. The primary checkout and published checkpoint still point to `6d496af923a8790109c2112a4acf1d4a1700cace`, and the primary index is empty. The push URL resolves to the public repository `faais-k/Hire-Steward`. A read-only branch query found the checkpoint at the expected SHA and no existing remote `codex/stage0c-ci-2026-12-11` ref.

The local branch `codex/stage0c-ci-2026-12-11` is checked out in the isolated, ignored `test-results/stage0c-ci-worktree` with exactly the following paths staged. Its current HEAD is the checkpoint. The staged Git tree is `49a92a666b0ac336f1606a709aef805c145e04ef`. The byte-for-byte staged patch SHA-256 is `0c21e17b1e62da501bde112ac7276e0b0b3e95dbb15497741b12fda2df80394c`.

```text
backend/tests/integration/test_data_portability_complete.py
backend/tests/integration/test_lever_dispatch_workflow.py
backend/tests/integration/test_twelve_journeys_end_to_end.py
backend/tests/unit/test_adversarial_m2.py
backend/tests/unit/test_answer_bank_consent_remediation.py
backend/tests/unit/test_application_preparation.py
backend/tests/unit/test_data_portability.py
backend/tests/unit/test_evidence_inventory.py
backend/tests/unit/test_operational_hardening.py
backend/tests/unit/test_preparation_and_simulation.py
backend/tests/unit/test_submission_plan_and_dry_run.py
```

The staged patch matched the primary source diff exactly after Git normalization. All staged blobs matched the working files exactly or after CRLF-to-LF normalization. The review compared test entry points and parameter values, preserved the distinct launcher and dotenv cases, and confirmed that the browser still asserts `PREVIEW`. The exact staged blobs were scanned for credential values, private-key headers, contact and identity patterns, private home paths, and runtime references. Pattern hits were already present in the published parent or synthetic fixtures. The two phone-like hits matched example-number patterns in test profiles. The scan found no new sensitive pattern matches. The staged path allowlist consists exclusively of 11 test modules. It excludes the architecture plan, checkpoint notes, environment files, profiles, generated artifacts and local verification scripts. This is a delta audit against the already-published parent. Staged manifest, checksums and redacted findings (local archive).

Proposed commit message:

```text
test(ci): verify Stage 0 stabilization candidate

Fix Linux inventory fixtures and report safe browser preview failures.
Reuse isolated SQLite schemas and Windows test setup.

CI verification only. FR-46 remains open.
```

### Hosted verification after approval

Recheck that the candidate branch is still absent on the remote and that the isolated staged tree and checkpoint HEAD match the reviewed values. Commit only from the isolated worktree, then push normally to the proposed branch. Check the remote ref using `git ls-remote --heads origin refs/heads/codex/stage0c-ci-2026-12-11` and match its SHA to the hosted workflow's `head_sha` and checkout log. Inspect every required step: dependency locks and compilation, Linux inventory and browser review in the complete Python and PostgreSQL suite, frontend and Vitest, browser rehearsal, real synthetic loopback delivery, and full Chromium on its separate database. A skipped or failing required step does not satisfy hosted verification. Capture the exact job log and failing step before changing code, including the safe browser reason if it reproduces. Publication approval is pending. The candidate has no hosted commit, run or result. The older checkpoint run remains a failure. [Checkpoint run](https://github.com/faais-k/Hire-Steward/actions/runs/48728214888/job/149790864660).

### Controlled Windows timing protocol

The reference host is the same Windows 10 build 19045 ThinkPad with i5-8350U, eight logical processors and about 15.9 GiB of addressable RAM. The probe used Python 3.12.10, uv 0.11.28 and a PowerShell 7.7 wrapper. Before sampling, the protocol fixed seven samples ten seconds apart, at least 3,072 MiB available throughout, median CPU at most 15% and peak at most 25%, at most 100 pages read per second, physical disk queue at most one, transfer at most 10 MiB/s, at least 5 GiB free on the source and scratch volumes, and no concurrent test suite. These are criteria for a measurement window. They leave the FR-46 command and thresholds unchanged.

The first preflight had 2,084–3,051 MiB available and peaked at 159 pages read per second. CPU had an 8% median and 14% peak. Disk queue remained zero and throughput was below 1 MiB/s. The IDE and its helper used 16.44 CPU-seconds in aggregate during the sample. The first window was unsuitable, so no full suite was started. Preflight samples (local archive).

A second preflight after the WSL services stopped had 2,817–3,542 MiB available, CPU median 7% and peak 26%, up to 960 pages read per second and a zero disk queue. It exceeded the preset peak CPU and paging limits and fell below minimum available memory. The conditional runner therefore reported **NOT RUN** for controlled acceptance. No unrelated process was stopped or reconfigured. Stage 0B's 310.874 s and 283.111 s misses remain the latest full acceptance results and the FR-46 release gate remains **FAIL**. Second preflight (local archive) · Conditional decision (local archive).

The four lightweight startup rounds measured 0.101–0.135 s for a fresh Python process. Locked uv plus Python took 1.039 s on the first observed invocation and 0.285–0.346 s on the next three. Starting the Windows PowerShell test host took 0.502 s first and 0.330–0.437 s afterward. These are observed first-process and subsequent-process comparisons with existing filesystem caches. The 27.763-second spread between the two Stage 0B full runs cannot be assigned to cache state. The instrumented profile still shows 42.731 s across 17 browser executor calls, 11.390 s across 18 PDF parses, 11.651 s across 55 key derivations and 5.455 s across 20 migrations. These spans can overlap pytest phases. The diagnostics keep all browser, parser, security and persistence coverage in place. Startup probe (local archive) · Instrumented profile (local archive).

The conditional runner checks the exact fingerprint, takes a fresh preflight and invokes the unchanged acceptance command only when the window qualifies: `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20`. It rechecks the fingerprint after any executed suite. Preflight (local archive) · Conditional runner (local archive).

### Remaining Redis integration

The original Stage 0B exact-image Redis 7.4.12 authentication and AOF evidence remains valid. Stage 0C extracted Ubuntu's official PostgreSQL 16.2 base packages into a fresh WSL directory after the cached update package URLs returned 404. The exact previously verified Redis binary and Compose configuration ran in a private loopback-only namespace beside that new PostgreSQL server. The test cluster positively confirmed its disposable data directory, role and `jobpilot_test` database. All five PostgreSQL-marked Redis cases passed in 11.07 seconds, with the two already-verified standalone Redis cases deselected. Authenticated reconnection and AOF recovery retained the pending delivery. The production worker's outage fallback and reconciliation exercised PostgreSQL as the canonical store, and each synthetic task produced one durable result. Both lab services shut down and the PostgreSQL check found zero remaining test schemas. Package preparation (local archive) · Combined authenticated runtime and recovery (local archive).

Docker Compose accepted a synthetic render with authenticated AOF, loopback publication, and uniquely project-scoped PostgreSQL and Redis volumes. The static check created zero resources. Docker engine pipes were unavailable, so the Compose lifecycle and its exact PostgreSQL 17.11 image remain **NOT RUN**. A future lifecycle run should use a unique fixture-only project, new passwords and ports, and positively identify both containers and volumes before exercising the restart. Static Compose checks (local archive).

### Stage 0C verdict

| Gate | Result | Evidence |
| --- | --- | --- |
| Exact isolated index and publication manifest | PASS | Eleven test modules only. Same checkpoint and source fingerprint. Approval still pending. |
| Existing local functional matrix | PASS | Stage 0B evidence on the unchanged candidate: 1,698 Windows Python passes in each run, 21 focused Linux passes, 118 Vitest, 14 rehearsal, two loopback and 574 full Chromium passes. |
| Protected Compose configuration | PASS | Static project names, mounts, loopback ports, Redis authentication and AOF verified with synthetic values. |
| Exact Redis 7 and PostgreSQL integration in WSL | PASS | Five PostgreSQL-marked Redis tests, authenticated AOF restart, and durable PostgreSQL reconciliation passed. |
| Docker Compose runtime lifecycle | NOT RUN | Both Windows Docker engine pipes were absent. |
| Stage 0C controlled Windows timing | NOT RUN | Both preflights rejected the host before the full suite started. |
| FR-46 full release gate | FAIL | Latest accepted-command measurements remain 310.874 s and 283.111 s against 240 s. |
| Hosted CI on the staged tree | NOT RUN | No commit, push or exact-candidate workflow run pending owner authorization. |

**Release NO-GO.** The recommended next action is owner approval of the exact CI-only tree for one commit and a normal push to `faais-k/Hire-Steward:codex/stage0c-ci-2026-12-11`. The primary checkpoint, architecture plan, Fieldwork and owner data were preserved.

## Stage 0D hosted browser diagnosis

Stage 0C was published in the separately authorized one-commit push as `c8e5aad17bc93e0efcea7af980380122e7adbb85`. Run `48811345778`, job `150075232900`, checked out that SHA and reported 1,805 passed, one failed and 20 skipped. The 18 inventory failures did not recur. The failed case was `test_browser_executor_persists_loopback_employer_receipt[sqlite-confirmed]`. Its preview returned `ACTION_NEEDED` with `BROWSER_EXECUTOR_UNAVAILABLE` instead of `PREVIEW`. Frontend, browser rehearsal, loopback and Chromium steps were skipped following the failed backend step. [Hosted job](https://github.com/faais-k/Hire-Steward/actions/runs/48811345778/job/150075232900) · Exact run evidence (local archive).

### Where the failure can occur

Python selects Node from the restricted child `PATH`, uses a temporary profile environment, and writes one JSON line to stdin. Node loads Playwright relative to the executor module. The lock was installed through `npm ci`. The executable uses the system Chrome channel with an eight-second launch limit. A preview expects a valid JSON response. A submission additionally requires the `READY_TO_POST` message and the existing deadline-bound authorization written back to stdin. The original parent waits up to 32 seconds for the protocol, then closes stdin, waits two seconds for exit and kills a lingering child. Windows fences the process tree with a Job Object. Linux uses the same child protocol without that Windows fence.

The hosted safe reason collapsed several distinct failures, including Node spawn or loader failure, Chrome launch failure, early exit, no reply, invalid protocol output, I/O failure and timeout. The original parent discarded stderr and Node suppressed the exception at its CLI boundary. Later real browser cases succeeded, and the runner image lists Chrome 158.0.8127.88. The log does not contain the exception, per-case launch duration, child exit status or a timeout indication for the failing first preview. These gaps prevent identifying its exact failure mechanism. The log shows that the successful-preview cache was empty for that case. Subsequent cases can reuse a successful inspection, while the explicit confirmed and resume cases exercise real inspection, and deliveries still use the real executor.

### Local reproduction and bounded diagnostics

An exact archive of the published commit ran twice in Ubuntu 24.04 with an isolated loopback network, Node 24.14.1, Playwright 1.65.0 and Chrome 159.0.8154.58. The system channel path and required shared libraries were available. The installed executable's version was read from package metadata before the tests, without launching Chrome. The first and subsequent invocations passed the same case in 10.37 s and 4.74 s of pytest time. Both spawned fresh browser processes, and neither deliberately reset the host's filesystem caches. Original source reproductions (local archive).

The local candidate adds an explicit test-only diagnostic collector. Python keeps at most 16 KiB of stderr in memory and reports only allowlisted stage, category, numeric timing and child exit information. Node classifies launch errors locally and emits fixed markers rather than exceptions or page data. Neither raw stderr nor diagnostics enter API replies. Controlled real-browser probes reached the original API reason with distinct traces for a missing executable and for a missing shared library, both with child exit code 1. With normal Chrome present, the final candidate's first and subsequent observed launch times were 1,954 ms and 175 ms. Both previews passed. That difference establishes local startup variation but does not establish the hosted cause. The workflow adds an observation-only prerequisite step and enables diagnostics for the existing integration test. It keeps the same launch flags, deadlines, no-retry behavior and employer fixture. Passing traces (local archive) · Missing executable (local archive) · Missing library (local archive).

### Local candidate

The five intended files live in the isolated worktree on `codex/stage0d-browser-diagnostics-2026-12-11`:

- `.github/workflows/ci.yml`
- `backend/app/services/browser_dispatch.py`
- `backend/tests/integration/test_lever_dispatch_workflow.py`
- `backend/tests/unit/test_browser_executor_diagnostics.py`
- `frontend/server/browser-executor.mjs`

The primary checkout, both published commits and the Stage 0C branch remain protected. The final Linux test checkout matched the five local source files byte for byte. The stage audit matched each staged blob to those tested files after Git line-ending normalization and found no new sensitive pattern matches. It checked that the Python packet, authorization and settlement declarations, JavaScript form implementation, integration assertions, and existing CI jobs and test commands remain intact. The staged tree is `9df379c87d6d108c6cb44e764235510c8827195a`, based on `c8e5aad17bc93e0efcea7af980380122e7adbb85`. Local evidence and checkpoint notes are outside the index. Exact index audit (local archive).

### Final local results

| Check | Result |
| --- | --- |
| Exact first and subsequent Linux browser invocation | PASS, one case each |
| Missing Chrome and missing shared library | PASS as fault injections. Each test intentionally failed at the public preview assertion, with exit 1 and the expected safe diagnostic category. |
| Node subprocess diagnostics | PASS, 10 tests, including loader failure, empty and malformed replies, timeout, process I/O, sensitive sentinel suppression and uncertain delivery after a permit. |
| Browser and Lever workflow module | PASS, 23 SQLite cases and 23 PostgreSQL cases. The new isolated PostgreSQL fixture shut down with no test schemas remaining. |
| Full Linux offline backend | PASS, 1,689 passed, 22 skipped, 125 deselected, exit 0 in 200.17 s of pytest time. |
| Native Windows process tests | PASS, 11 tests, exit 0, including Job Object cleanup. |
| Browser rehearsal and real synthetic loopback | PASS, 14 rehearsal and two real-loopback cases. |
| Lock, compilation and frontend | PASS, TypeScript, production build and 118 Vitest cases. |
| Stage 0D hosted diagnostic run | NOT RUN, awaiting separate publication approval. |
| Windows FR-46 full acceptance | FAIL, latest measurements remain 310.874 s and 283.111 s against 240 s. The Linux timing does not change this gate. |
| Docker Compose lifecycle | NOT RUN. |

The first Linux backend invocation printed 1,689 passing tests, but a local wrapper edit interrupted the shell after pytest finished. The disposable PostgreSQL preflight also first rejected the namespace view from `/sys/class/net` before starting the database. The clean backend repeat and a socket-based namespace check verified both commands without candidate source changes. Initial runner outcomes (local archive) · Clean local outcomes (local archive) · PostgreSQL browser cases (local archive) · Linux regression (local archive) · Windows process checks (local archive) · Frontend (local archive).

**Release NO-GO.** The proposed commit is `test(ci): add safe first-launch browser diagnostics` on `codex/stage0d-browser-diagnostics-2026-12-11`. The next action requires approval of this exact staged tree for one hosted diagnostic run. Review the first preview's stage, category, elapsed time and exit code before deciding on a runtime correction. No commit, push, merge or deployment was performed.

## Final Stage 0 execution

The owner approved CI-only publication. The primary checkout and owner resources were excluded from verification. The approved five-file diagnostic tree `9df379c87d6d108c6cb44e764235510c8827195a` became `0f2ee755e388a4e4532cffcf3713ea96432be188`. Its local, remote, workflow and runner checkout SHAs matched. Run `48840167906`, job `150177658960`, exited with 1,815 passed, one failure and 20 skips in 189.02 seconds. Frontend and browser steps after the backend were skipped. [Hosted diagnostic job](https://github.com/faais-k/Hire-Steward/actions/runs/48840167906/job/150177658960).

The failing SQLite preview reached Node and Playwright, then reported `stage=chrome_launch category=launch_timeout elapsed_ms=8007` and `stage=read_preview category=process_exit_before_response elapsed_ms=14098 exit_code=1`. The runner had Chrome 158.0.8127.88, Node 22.23.5 and Playwright 1.65.0. Five later observed preview launches took 103–118 ms. The evidence establishes where the process failed and the insufficient launch deadline for that invocation. The cause of the underlying Chrome cold-start delay remains unmeasured.

The same SQLite workflow ran twice under private Ubuntu mount and loopback-only network namespaces, with one 9.25-second delay injected before starting the existing packaged Chrome executable. The original revision failed at a launch timeout of 8.030 seconds, exit 1. The candidate reached Chrome readiness at 9.451 seconds and returned a preview at 10.980 seconds. The complete scenario passed, including the original employer POST, attachments, persisted receipt and replay assertions, with exit 0. Only preview startup may use the new 18-second allowance. The dispatch startup limit remains eight seconds, the parent deadline remains 32 seconds, and neither path retries the launch. Failure replay (local archive) · Passing replay (local archive).

The first final-verification commit `0bf8cb273f7407cf081a70fc990a5cd694823f5d` was published to `codex/stage0-final-verification-2026-12-11`. The staged review preserved every prior required test command and found zero new sensitive patterns in the three reviewed files. The workflow adds an independent Compose job and lets frontend/rehearsal checks report independently of the backend outcome when their build prerequisites succeed. The first real Compose run reached healthy, authenticated PostgreSQL 17.11 and Redis 7.4.12, rejected invalid credentials and stopped Redis, then failed at `compose start --wait` because the installed Compose 2.38.2 does not support that option on `start`. The job stopped its disposable resources after failure. [Initial Compose job](https://github.com/faais-k/Hire-Steward/actions/runs/48842251059/job/150185113471) · Exact index audit (local archive).

The Windows reference preflight at 23:18 IST rejected the host. Available memory reached 2,253 MiB, median CPU was 18%, peak CPU was 90%, paging reached 32,882 pages per second and disk transfer reached 55,587,231 bytes per second. No competing test runner was detected. The earlier 310.874-second and 283.111-second functional passes remain FR-46 timing failures. Host samples (local archive).

Final verification commit `fc60fc2bc0d5a336f4f06569b5f125dca11e9aad`, tree `1116aa17fbe7f60af228a5ef4a9e88eea33c75d2`, was a normal fast-forward to the CI-only branch. The Compose repair restarts the exact existing container using `up --wait` without recreating or pulling. Both hosted jobs passed on the final SHA. Backend passed 1,816 with 20 skips, Vitest 118, rehearsal 14, loopback two and Chromium 574. The exact Compose runtime passed authenticated Redis 7.4.12 AOF recovery, PostgreSQL 17.11 persistence, worker reconnection and all seven Redis cases. Both runner checkout SHAs matched the remote. [Workflow](https://github.com/faais-k/Hire-Steward/actions/runs/48842890174) · Exact step timings (local archive).

**Stage 0 NO-GO / INCOMPLETE.** Native Windows source `ee1dd6138c68b4ef2a1367819d9eeb97bc0f96d21d01ee74176c8157abd4ac76` passed fast feedback at 3.827 s, but the second preflight also rejected the reference host and the two full timing runs remain unexecuted on this candidate. The full timing criterion stays at 240 s. [Final gate matrix](STAGE_0_FINAL_ACCEPTANCE.md#final-gate-matrix).

## Owner-approved FR-46 amendment — December 11

The preceding NO-GO reflects the November 28 timing policy. The December 11 amendment keeps the 240-second full-suite target for optimization and records the earlier misses as historical failures. The frozen candidate still requires the complete Windows functional suite to pass. The fast, hosted, security and service gates retain their requirements. [Decision](../decisions/ADR-0046-fr-46-windows-release-and-performance.md) · [Current gate matrix](STAGE_0_FINAL_ACCEPTANCE.md#final-gate-matrix).

**December 12 — STAGE 0 GO.** On the published `fc60fc2` candidate, five portability setup errors in the first Windows run were traced to a harness path-length issue and cleared by shortening the synthetic temporary root. All five focused cases then passed, followed by all 1,708 runnable offline cases, with three documented skips and 125 PostgreSQL deselections. The full command exited 0 in 181.253 s wall with matching fingerprints and no retained test processes. The 240 s target was met in this observation. Controlled benchmark calibration remains open and historical timing failures retain their recorded outcomes. Exact-commit hosted CI and Compose recovery remain applicable. Final Windows result (local archive) · [Final acceptance](STAGE_0_FINAL_ACCEPTANCE.md).
