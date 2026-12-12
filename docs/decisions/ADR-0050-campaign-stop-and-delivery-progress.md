# ADR-0050 · Campaign stop and delivery state

Status: Implemented and tested in the approved local loopback scope. [Candidate acceptance](../codex-execution/MULTICHANNEL_FINAL_ACCEPTANCE.md).

The existing campaign revision remains the authority for Autopilot-managed work. When the worker freezes an application, it records its campaign candidate ID and `prepared_by_campaign`. Approval and delivery recheck the active campaign revision, exact candidate, snapshot and posting under the existing database guards. A stopped or revised campaign blocks its own unsent delivery. Independently prepared applications that incorporate a campaign draft retain their explicit per-packet review and approval workflow.

The campaign list reads its progress from the existing delivery attempts and tracked application. A missing or ambiguous receipt enters review. Applied history comes from the existing tracker. An in-flight or unresolved delivery takes precedence over a preparation stop. This preserves the attempt and any confirmation evidence if an already authorized effect needs reconciliation.

The Settings, channel review, FR-37 policy and one-use ledger remain the only authority for writes. The Autopilot view polls only while visible work is outstanding and can refresh or open Pipeline from the persisted result. Provider credentials and receipt identifiers stay out of the campaign list. No new tables, queues, endpoints or unattended consent are required.

The controlled loopback worker test runs a screened posting through discover, match, policy and preparation with opt-in freezing. It records the separate exact review and approval. It then verifies either one received multipart application and a persisted receipt or zero requests after Stop. The earlier failing test recorded `CONFIRMED` after Stop.
