# ADR-0047 — Scoped public reads and posting identity projections

Status: Implemented in the local Stage 1 candidate, pending release acceptance.

## Decision

Reuse the existing source registry and discovery transaction. An installed read contract binds provider, region, exact employer board, operation, channel, contract version, method and endpoint shape. The local operator is the authority for an approved public read. The source review window, runtime board allowlist, source and subscription states, circuit breaker, pinned transport and persisted budgets still apply. A public read carries no applicant data.

`capability_permissions` records the review hash, effective window, revocation and revision for a single subscription and operation. `DISCOVER_LIST` and Greenhouse `READ_QUESTIONS` are independently revocable. A valid existing review can materialize a missing grant for the exact installed contract. A newer review advances the revision. Explicit revocation survives source re-review and reactivation until the same operation is explicitly re-enabled. In-flight reads cannot be recalled. Recheck their captured revision and source state under the source/subscription locks before committing a page, inferring absence or returning form questions. A denied page leaves the last committed cursor intact.

Persist a singleton opaque workspace identifier. PostgreSQL enforces uniqueness of the canonical provider, region, tenant and posting key within the workspace. A current exact observation from the pinned public transport can establish identity. Manual URLs and synthetic adapter responses can supply possible aliases for review. Conflicting identifiers remain rejected and separate. Title similarity and supplied URLs do not promote evidence, make compensation trusted, or change prior application ownership. Retain original posting, snapshot, tracker, intent and receipt IDs. Stage 2 owns cross-channel reservation and uses reviewed canonical identities only after its own acceptance.

## Alternatives and trade-offs

- Board-level permission alone cannot distinguish listing access from access to a posting's questionnaire. Keep board controls and add operation scope within the same registry.
- Merging existing rows would risk attaching frozen packets and receipts to the wrong vacancy. The projection adds evidence while keeping all legacy records and authority checks in place.
- Match manual links only on approved direct provider path shapes. Custom domains, redirects, new host/region combinations and newly named channels require their own reviewed contract. A comparable title, repost or unresolved alias remains a separate observation.

## Rollout and recovery

Apply additive `0027_source_identity` after `0026_browser_dispatches` on an isolated, backed-up workspace before any rollout. Upgrade backfills one `UNRESOLVED` alias per legacy posting and creates no grants or tasks. Foreign keys and uniqueness constrain ownership. The whole-database encrypted archive retains workspace identity, grant revisions and current alias evidence. Revalidate operator configuration on restore. Portable data import grants no provider permission.

`HIRE_STEWARD_SOURCE_PROJECTIONS_DISABLED=true` hides new Sources and Preparation projections during investigation. It preserves observations and enforcement, including explicit revocation. A schema downgrade discards Stage 1 projections and grant history and is suitable only for disposable rehearsal. Operational rollback uses the accepted encrypted restore procedure and a separately authorized compatible source build. Keep live discovery off while reconciling prior revocations and application state. Validate backups and use a separate destination before any owner decision.

Stage 1 supports no new submission, credential, party or extraction connector. Existing employer-authorized Lever, Gmail and loopback browser paths retain their separate guards and evidence boundaries.
