# ADR-0026 — Persist public job-board request caps

Accepted on 2026-11-20.

Manual synchronization and the scheduled worker share the same request guard. Before each public GET, a short transaction locks the source row, rechecks persisted authorization, and commits a permit. The request history rolls over after 24 hours and stores at most 300 timestamps per provider. The configured per-minute limit applies across boards on the same provider. HTTP 429 sets a persisted pause using the provider's Retry-After value with a minimum of 60 seconds.

The guard uses PostgreSQL as its authority and commits before network dispatch. A crash can consume a permit without sending a request. This conservative behavior keeps restarts from resetting the quota. An unavailable rate-state table or an unreadable record stops the request. Rate throttling leaves the discovery circuit breaker's failure counter alone. The native encrypted archive includes this state with the rest of the database.

The existing subscription lease still governs page commits. The request guard does not hold database locks across network I/O. Public hosts, read-only requests, credential stripping, DNS validation, and disabled redirects remain enforced at the transport boundary.

If throttled after a committed page, the next attempt acquires a new lease and continues the latest compatible run at the next offset. The first page must have started within 24 hours. A newer substantive attempt supersedes the older cursor. Mutable offset feeds can shift between rate windows, so a resumed run records positive observations and leaves absence-based lifecycle transitions to complete scans that start from page zero.
