# ADR-0053 · Registered evidence sources

Status Accepted for local implementation · 2026-12-13

## Decision

Register a bounded folder, standalone local Git repository, or exact GitHub repository and file selection. Registration grants local evidence processing for that scope. The existing local API origin guard, file and link checks, protected filenames, storage quotas and parser limits apply. The worker reads Git metadata and source text without executing repository code. A local working-tree snapshot can differ from its observed HEAD. GitHub imports bind the approved paths to the resolved commit, tree entries and verified blob hashes.

PostgreSQL stores source permissions, sync state, document versions and fact provenance. The existing durable scheduler detects local file changes by checking filesystem metadata once per minute while services run. A 15-minute reconciliation rehashes the selection to catch missed changes. A GitHub check uses the current commit to skip unchanged blobs. Derived indexes remain rebuildable from currently eligible facts. The normal campaign waits for a pending evidence sync before discovery and preparation.

Extraction can propose facts for review. Source text and declared dependencies establish what was observed, with authorship and personal contributions requiring separate evidence. Replacing or removing the only active source sends linked claims back to review and prevents automatic reuse of their linked answers. Removing a registration revokes future reads and retires its evidence while preserving historical artifacts. An incomplete scan keeps previously observed files and reports its errors.

Private GitHub uses a fine-grained read token plus an exact repository allowlist. Keep the token outside the repository in the launch environment and enable it explicitly on the Manual launcher. HTTP requests use the official pinned GitHub API without redirects. Imported evidence stays local. The present paid-ranking path receives reduced public job requirements, while the workbench matches candidate facts locally.

## Operational impact

Migrations `0030_evidence_sources` and `0031_repository_sources` add source, file, run and immutable observation tables. Apply them first in a separate candidate workspace. Recovered databases require source registration again before reading original paths or external repositories. Preserve an encrypted backup for recovery to an older application version. A downgrade can discard source history and may refuse GitHub registrations under the previous kind constraint.

Legacy Office formats, OCR, linked Git worktrees, broad repository intelligence and GitHub account browsing are outside this implementation. Polling has bounded latency while the application is running. Hosted AI, Gmail drafts and real external submission remain subject to their separate authorization and verification.
