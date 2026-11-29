# ADR-0028 — Continue scheduled discovery across request windows

Accepted on 2026-11-20.

When scheduled discovery encounters a request cap or provider pause, the worker records a deferred board and schedules a follow-up in the existing PostgreSQL task queue. The follow-up is bound to the board and discovery run. Its idempotency key incorporates the recorded throttle outcome so duplicate settlement cannot enqueue the same follow-up twice. The task and its parent's settlement commit together under the task lease. Redis dispatches the durable task when it is due.

Each task records its board's run in the existing task payload before the first fetch, in the transaction that acquires the subscription lease. Updating ownership also requires a current task lease. If a worker exits after committing a discovery page and before scheduling a follow-up, the original task can recover its saved run after the subscription lease expires. Successful boards record their attempt counts in the transaction that completes discovery. Retrying an interrupted task reuses those counts without polling completed boards.

The next attempt waits at least the recorded retry delay. It must acquire the subscription lease and find the expected run still eligible under the rules in [ADR-0026](ADR-0026-persist-public-source-request-caps.md). It can wait out a competing lease within the same window. The original run can be at most 24 hours old when a follow-up begins, and the worker will never schedule a follow-up at or beyond that limit. A superseded run, disabled board or stale authorization stops the follow-up. The global discovery switch, board cooldown and persisted request caps govern each attempt.

System Diagnostics reports deferred boards separately from completed and failed boards. Each task counts new and updated postings from its own attempt, including pages committed before a deferral. The discovery run retains cumulative totals. Resumed scans record positive observations while absence-based lifecycle transitions require a complete scan starting from page zero.
