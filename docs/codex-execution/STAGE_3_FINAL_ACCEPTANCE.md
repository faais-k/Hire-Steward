# Stage 3 scoped connection acceptance

**STAGE 3 — GO for local acceptance.**

Tested commit `5819e6122cf10c5a9c7b07c6715de5c0c4c0c863`, tree `9ad9514d55b71a6f821830154ddb2648514a8758`, Windows source fingerprint `bb62b174a51c8a7deb8796abdf93f862f33f2b7207efd12b135e286c7c95ac3d`. Migration `0029_integration_connections` was the only head.

Gmail keeps the encrypted local OAuth store and only the send scope. Refresh preserves the binding. A fresh OAuth grant changes the binding. Lever retains administrator-issued environment credentials and exact tenant/posting checks. Two same-origin routes expose safe metadata and accept explicit, versioned local changes. The shared ledger fences the connection generation during reservation, permit issue and immediately before transport. Local revocation and restore disable new effects while preserving uncertain and historical deliveries.

| Gate | Verified outcome |
| --- | --- |
| Python lock and migration | Lock check, compileall and sole Alembic head passed. |
| FR-46 fast | 50 passed, one POSIX permission skip, 2.589 seconds wall, exit 0. |
| FR-46 Windows functional | 1,726 passed, three documented skips and 140 PostgreSQL deselections. 203.621 seconds wall, exit 0. No retained scoped processes and source fingerprint matched. All 120 mounted operations exercised. |
| PostgreSQL | Native 18.4 disposable cluster, 132 passed, eight skips and 1,729 deselections, exit 0. Three skipped SQLite variants need PostgreSQL semantics. Five Redis cases ran separately. |
| Redis | Official Redis 7.4.12 image binaries in isolated WSL. Five combined PostgreSQL/Redis tests and two standalone tests passed, including authentication, AOF and pending work. |
| Frontend and Chromium | 122 Vitest and 577 Chromium tests passed. Production build passed. A 390-pixel Settings test exercised persisted state, missing-configuration errors, refresh and reload. |
| Node and loopback | 14 rehearsal passes and two real local employer tests passed. |
| Encrypted recovery | Two isolated databases in a fresh native PostgreSQL cluster. The full restore passed authenticated input, row hashes, evidence and integrity checks. Historical audit survived. Both connection authorities were closed in the restored app. The first harness run failed before backup due to a synthetic audit row missing its generated ID. Repeated with the normal audit service. |
| Hosted CI and exact Compose | NOT RUN on this branch. Publication needs separate approval. Docker Desktop's engine pipe was unavailable and the test WSL distribution has no alternative daemon. |

The normal Windows command was `uv run --offline --locked --no-env-file pytest -m 'not postgres' -q -rs --durations=20`. The evidence package is `stage3-verification.json`, `stage3-redis.log`, `stage3-final-native-28fb06671a/` and `stage3-final-native-fd9a577275/` under ignored `test-results/` in the original checkout. No owner resource or live provider was used.

Proceed with independent local campaign routing. Hosted contract execution and Chrome extension installation are separate gates. [Stage execution](MULTICHANNEL_MASTER_EXECUTION.md) · [Credential decision](../decisions/ADR-0049-scoped-delivery-connections.md).
