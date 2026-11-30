# ADR-0032 — Persistent recovery of a synthetic workspace

Accepted November 30, 2026.

The schema-level restore drill rolls back its transaction. It can check archived rows and files, but it cannot show whether a recovered application survives a PostgreSQL restart. The owner authorized that verification in a newly provisioned environment containing only synthetic data.

Keep the rollback drill as the default operator action. A persistent drill requires a separately named, empty recovery database, an explicit loopback connection and a new evidence destination. Recover the application schema at the archive revision, validate archived rows and evidence, apply the current migrations and verify the result through a fresh application process. Archive contents never supply an executable restore program. PostgreSQL remains authoritative; derived indexes can be rebuilt after recovery.

The recorded drill identifies the new source and destination clusters and their storage independently. Cleanup is limited to resources created by that drill and verified by identity. Owner databases, existing personal volumes and in-place upgrades are outside this decision.
