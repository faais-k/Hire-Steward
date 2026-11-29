# ADR-0023 — Redis task dispatch and operational cache

- **Status:** Accepted
- **Date:** 2026-11-19

PostgreSQL owns task intent, payload, eligibility by schedule, idempotency, leases, outcomes, and history. Its committed due task rows serve as the outbox. Redis Streams carries only opaque references identifying a task and its generation. A local worker publishes due work, reads its consumer group, and claims the referenced row through the canonical PostgreSQL lease. It acknowledges a delivery after settlement commits or after establishing that the message is stale. It recovers abandoned deliveries through the consumer group. Failed settlements leave the lease and message eligible for recovery.

The worker reconciles due rows on subsequent polls, so losing Redis data or failing between the two stores cannot discard PostgreSQL task intent. An unavailable Redis service degrades to PostgreSQL claiming and the next poll retries Redis. Application write effects must share the handler transaction and commit with fenced task settlement. Handlers that perform external effects require a separate idempotency contract.

Redis also holds aggregate queue counts for the system diagnostics endpoint with a three-second TTL and best-effort invalidation after committed changes. Counts can lag briefly across concurrent requests. They never determine eligibility, task state, or business decisions.

Compose binds the authenticated Redis service to the host loopback address and retains its append-only log on a dedicated named volume. The application uses bounded Redis timeouts and an isolated namespace derived from the database target. This deployment serves one local operator. See [the runbook](../operations-deployment.md) for setup and degraded-mode diagnostics.
