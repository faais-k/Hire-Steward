# Stage 2 submission-ledger acceptance

## Source and scope

**STAGE 2 — GO for local acceptance.** Stage 2's reviewed delivery paths, proof settlement and recovery passed on the frozen source. Hosted release verification remains pending.

The tested local source is `1ebc28bc79ede233064bae599286074e8018d02d`, Git tree `5294911bf9ce5f46657447198cafe2c5412f5207`, on `codex/stage2-import-preservation-2026-12-12`. The runtime and test fingerprint is `d12915c3fd3ea76728078904a4523bd577d6db18987c6c88ac4fcec6fca372d7`. Stage 1 local acceptance `5f25f226c29e0f55a8f570b83b20d0753c578593` is the parent baseline. The private December 11 roadmap §2 and Migration B define this scope.

| Requirement | Implementation and evidence |
| --- | --- |
| S2-I · one intent and preserved history | Migration `0028_submission_ledger` adds workspace-scoped canonical intents, versioned action grants, attempts and typed receipts. The PostgreSQL migration rehearsal preserved original transport-only acceptance and unresolved historical claims. Restoring an encrypted populated schema verified relational integrity and row-content hashes. |
| S2-F · one shared permit boundary | Lever, Gmail, the local browser worker and candidate attestation share the workspace and canonical-posting fence. A real PostgreSQL race admitted one effect. An independent stale session failed to reissue a permit from a cached attempt. Exact portable history stops duplicates at reservation and at permit. History does not become employer proof. |
| S2-R · settlement and reconciliation | A confirmed provider receipt advances the Pipeline with the dispatch and audit in one settlement. Gmail transport acceptance and unknown outcomes remain held. The same-origin, versioned reconciliation operation accepts a candidate attestation for one exact uncertain attempt. Preparation, Autopilot and Pipeline reuse the proof labels. Simulated attempts retain their own evidence. |

## Executed verification

| Gate | Exact source evidence |
| --- | --- |
| Python lock, compile and migrations | Locked offline environment, Python compilation, and sole Alembic head `0028_submission_ledger` passed. |
| FR-46 fast | 50 passed, one expected POSIX skip. 8.585 s command wall, exit 0. Under the required 15 s. |
| FR-46 Windows full and API | 1,722 passed, three expected skips and 135 PostgreSQL deselections. 254.268 s command wall, exit 0. The scope includes the mounted contract inventory of 118 operations. Functional PASS. The 240 s optimization target was exceeded. Pre-run and post-run CPU samples were 93% and 7%. These samples do not establish the cause of the measured difference from the earlier run. |
| Native PostgreSQL and encrypted recovery | PostgreSQL 18.4, 128 passed, seven skips and 1,725 deselections, 288.75 s pytest, exit 0. Two skips are SQLite variants of PostgreSQL concurrency tests. Five real Redis cases ran on this same source in WSL. |
| Redis 7 | Official Redis 7.4.12 image binaries in an isolated WSL network with PostgreSQL 16.2. Five combined cases and two standalone cases passed. Missing and wrong passwords failed closed. AOF restart retained pending work and the application reconnected. |
| Frontend | 120 Vitest passes, locked TypeScript and Vite build passed. |
| Browser protocol | Fourteen Node rehearsal and two real loopback tests passed. The native-form and interactive multipart tests sent only synthetic data to the isolated employer. |
| Chromium | 576 passed in 5.8 minutes, exit 0. Includes Pipeline proof after reload, the FR-37 workflow and browser-driven encrypted recovery. The isolated schemas were cleaned and the verified fixture cluster stopped. |
| Hosted CI and exact Compose lifecycle | NOT RUN on this candidate. Publication remains outside the current authorization. Docker Desktop's Linux engine pipe is unavailable. Earlier Stage 0 hosted Compose evidence is separate. |

The full Windows command is `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20`. The fast selection uses the compensation policy, hybrid matching and recovery-target unit test files. PostgreSQL uses `pytest -m postgres -q -rs --tb=short` against the separately identified `jobpilot_test` fixture. Chromium uses the locked Playwright runner with `--workers=1 --project=chromium` and isolated `jobpilot_e2e`. Windows fingerprints matched before and after. No scoped child processes remained after the Windows timing runs.

The passing parent Windows run at `42423eaaa5037aa7fdf6d7a6ce93b5414e93a646` took 227.050 s. Its native run failed two cases. The fresh archive directory was missing at disk-space preflight and a stale ORM application returned a generic ledger conflict. The focused repairs also caught a separate stale permit replay. The failing runs remain part of the evidence.

## Assurance and boundaries

Uncertain delivery cannot cause automatic replay. An import restores business history and creates no authority or new receipt. Authenticated recovery preserves the full ledger and requires reconciliation of any effects newer than the backup. Downgrade is limited to isolated rehearsals once new delivery records exist. Historical checkpoints, the primary checkout, deployed Fieldwork and owner resources were outside the verification environments. No remote push, real email or employer submission was performed.
