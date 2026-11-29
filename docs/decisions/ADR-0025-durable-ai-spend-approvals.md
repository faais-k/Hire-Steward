# ADR-0025 Durable AI spend approvals

Accepted 2026-11-20.

The application uses PostgreSQL to authorize paid AI spend across gateway instances and restarts. Each approval stores a SHA-256 token digest, an exact provider and task scope, an expiry and an authorized amount in integer micro-USD. The endpoint returns the raw token once with a no-store cache policy.

- Approval checks current headroom. Before provider execution, a read-committed PostgreSQL transaction locks the canonical settings row, checks total known spend and outstanding reservations against the current cap, redeems the token once and commits the reservation. A missing canonical settings row is initialized in the same transaction from existing application defaults. Estimated and actual provider charges round up to whole micro-USD.
- Settlement records known usage once in a separate transaction, including when the provider refuses the call or returns unusable output. A timeout, missing usage, settlement failure or worker exit leaves the reservation charged against headroom. Approval expiry only limits initial redemption. Retained reservations require provider-confirmed usage before an operator can safely reconcile them.
- The ledger belongs to the canonical database and its authenticated backups. Portable import and export exclude approval and spend records. Point-in-time recovery requires checking provider usage before any future resumption of paid dispatch.
- Application draft generation remains offline. Known-price and unknown-usage paths are exercised with local provider stand-ins. Live provider enablement requires a separate reviewed and authorized change.
