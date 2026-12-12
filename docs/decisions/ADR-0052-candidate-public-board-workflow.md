# ADR-0052 — Candidate public-board workflow

Accepted for the local candidate profile on December 12, 2026. [Exact source permissions](ADR-0047-source-scope-and-identity.md) · [Controlled manual workspaces](ADR-0051-controlled-manual-workspaces.md).

The Manual profile displays a small catalogue of named official public boards. The catalogue limits which default boards the launcher can read. A separate workspace action records the operator's source review and creates or enables the exact board subscription. The background worker uses the existing source permission and polling guards. The Controlled profile has an empty catalogue. Public listing access grants no form-fill or submission operation.

Pasted Greenhouse, Lever and Ashby links resolve to provider, board and posting identifiers. The application uses a fresh authorized observation or the existing bounded board sync. The submitted URL does not become a network destination. An exact official application link requires a fresh current observation and a provider URL that matches the same posting identity. Candidate-supplied descriptions and URLs keep their existing provenance.

Preparation can reopen the latest packet from the same local origin. Reopening verifies the frozen content and posting revision. Reopened text is read-only in the workbench, so the user generates a fresh draft with current provenance before editing and refreezing it. Review, authorization and reconciliation continue through the existing services. Candidate attestation remains available for an application already completed personally.

A recruiter draft may display exactly one explicitly published application mailbox from the current official posting. Ambiguous or incidental addresses stay unresolved. This is local preparation. The existing Gmail connection has a send-only scope. Saving a cloud draft would require a separately authorized OAuth scope and operation. [Gmail draft authorization](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/create).
