# ADR-0024 Schema-isolated backup recovery

Accepted 2026-11-19.

Routine recovery verification uses a transaction-scoped schema in the dedicated `jobpilot_test` database. The previous temporary-database strategy required broad database creation privileges and used database names outside the test allowlist.

- Require a dedicated psycopg URL with a single explicit loopback target and validate the exact database name before opening a connection. Verify the PostgreSQL identity before any schema operation. Browser backup sources similarly require a dedicated `jobpilot_e2e` URL.
- Create native PostgreSQL custom archives with an exported repeatable-read snapshot shared by the dump, row fingerprints and evidence references. Verify staged blobs before publishing. The PostgreSQL dump client runs on the preflighted host. Workspace backups require an explicit source selection and authenticated encryption.
- Preserve the existing AES-256-CBC/PKCS7 ciphertext format with in-process encryption. The raw AES key stays in the backup process.
- Verify an immutable local staging copy before decrypting. Use `pg_restore` solely to project schema-filtered data to a file. Load only COPY data and validated sequence values into tables from known Alembic migrations. Verify recorded counts, content and evidence digests, foreign keys and migration head. Roll back all drill schema changes and remove temporary files.
- Preserve compatibility for schema-compatible archives with a known Alembic revision. Older manifests lacked row fingerprints, so report that verification separately.
- Routine tests still use disposable schemas. The separately authorized synthetic full restore requires an authenticated test archive with row fingerprints, a pre-created empty `hire_steward_recovery_<32 lowercase hex>` database on a verified loopback connection, and an absent evidence output directory. Decode with the host PostgreSQL tool and load into the migrated public schema in a single transaction. Validate rows, sequences and evidence before commit. Leave published evidence available if the commit outcome is uncertain.
