# ADR-0048 — Shared submission ledger and proof classes

Status: Implemented locally. Stage 2 acceptance is in progress.

## Decision

Reserve applications in a workspace-scoped canonical intent before permitting a delivery. Project exact Stage 1 alias evidence into the admission check. A related exact link can prevent another effect while the individual posting rows, packets and applications retain their identities. Titles and employer display names confer no identity.

The existing Lever, Gmail and loopback browser facades retain responsibility for exact payload review, destination eligibility, current consent, credentials, caps and channel-specific policy. Serialize shared reservations ahead of channel policy locks. Persist the approved packet and review hashes, hashed destination and attachment evidence, and tracker version. Commit `WRITE_INTENT` before a connector can perform its write. Recheck the current authorization after recovering the channel locks. Once a possible effect exists, preserve the exclusive hold across process and worker failure. A transport failure after a possible send cannot authorize another channel.

Provider confirmation and delivery evidence settle in the same transaction as the legacy receipt, tracker and audit. Gmail acknowledges message transport and does not advance the tracker to Applied. Users can explicitly record their observation of an exact uncertain or transport-accepted attempt through a versioned, same-origin reconciliation endpoint. This records candidate attestation without minting provider evidence or retrying a write. Simulation remains visible with its existing attempt evidence and takes no submission reservation.

## Migration and rollout

`0028_submission_ledger` follows `0027_source_identity`. It projects legacy claims, queues and receipts with stable references and timestamps. Historic Gmail acceptance keeps its transport classification. Ambiguous legacy claims block without creating a fresh action grant. Duplicate receipt evidence stays held for review. Existing provider records, snapshots and audit stay in place. New proofs keep scoped digests alongside the original provider receipt in its existing record.

Upgrade and rollback rehearsals run against disposable databases. Quiesce the previous writers before any future cutover. Compare attempts and evidence against the existing channel records. The downgrade drops additive ledger data and is for isolated rehearsal only. After a real effect, use a compatible forward repair or authorized backup recovery with separate reconciliation of anything newer than the archive. A database restore does not undo an external submission.
