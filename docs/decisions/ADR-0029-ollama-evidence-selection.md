# ADR-0029 — Ollama-assisted evidence selection for manual drafting

**Status:** Accepted for local operation

## Decision

Manual draft generation uses Ollama when the operator selects Ollama in Settings. The gateway uses the configured literal HTTP loopback address and disables ambient proxies, redirects and provider fallback. The request includes the job title and description excerpt plus a bounded set of verified, active, non-confidential fact labels. The model selects and orders existing fact IDs.

The service accepts only unique IDs from the supplied set and reloads the selected facts before rendering. Empty, malformed, foreign or changed selections fail with a user-visible error. The existing deterministic renderer produces the resume, letter and traceability. Templates, draft review, application approval and submission eligibility remain separately enforced. Automatic drafting and the other Settings modes keep their existing deterministic preparation behavior.

## Verification boundary

The local contract tests inject an Ollama transport and cover valid selection, unknown and duplicate IDs, empty outputs, and evidence revocation while the call is in progress. A real Ollama model must be installed separately. Hosted inference remains disabled in the workbench.
