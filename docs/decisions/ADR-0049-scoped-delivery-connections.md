# ADR-0049 · Scoped delivery connections

Status: Implemented on the local Stage 3 branch. Acceptance evidence is tracked separately.

## Decision

Keep Gmail credentials in the existing encrypted, local desktop OAuth store and use the existing environment configuration for the employer-issued Lever credential. Migration `0029_integration_connections` adds workspace-scoped authority, a provider-specific scope digest and a revocable generation. The database holds no provider secret or account token. New Gmail and Lever delivery grants reference the connection generation.

Gmail connects through isolated loopback PKCE and requires exactly `gmail.send`. The sealed credential carries a binding across token refresh. Reconnecting creates a fresh binding. Legacy sealed entries derive a stable binding with the existing encryption key and keep it when refreshed. Lever derives its scope from the configured employer site and write operation while its existing posting and snapshot allowlist remains binding. Rotate the Lever key by pausing its connection before replacing the private process configuration, then enable the verified current configuration. No API or UI accepts the employer key.

An operator can pause or enable a supported configured connection in Settings. The assistant still needs the existing exact packet, policy, review and channel consent for every delivery. The change endpoint is same-origin, explicit, and versioned. A stale control request cannot reactivate a paused connection. A later enable never revives older grants. Gmail provider revocation first disables local delivery, then invokes the existing revocation protocol.

Revalidate the exact connection at permit issue and again immediately before the transport under a database lock. If the request may already have been sent, the prior attempt remains held for reconciliation. Limits, approved recipients, exact destination and material hashes remain with the existing channel services.

## Recovery and compatibility

Migration is additive. It retains existing delivery and receipt rows. Previously issued possible effects remain unresolved until reconciled. An existing credential can be adopted by the standard authorized flow when no recorded local revocation exists. A revoked or changed connection needs explicit enablement with verified configuration. Controlled full database restore verifies the archived row hashes before fencing restored Gmail and Lever authority in the new database. Restoring an older archive requires preserving the disabled runtime configuration through the migration and separate reauthorization. Restoring data does not undo provider deliveries.

Public discovery, manual handoff, and the isolated browser contract use their existing authorization paths. Candidate write OAuth, partner credentials, provider inbox scopes and real acceptance testing require their own approved contracts.

[Google desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) · [Gmail API scopes](https://developers.google.com/workspace/gmail/api/auth/scopes).
