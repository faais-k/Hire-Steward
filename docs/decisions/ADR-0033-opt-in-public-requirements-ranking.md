# ADR-0033 Opt-in public requirements ranking

Accepted for implementation on 2026-12-03. Live verification is pending separate credentials and spend authorization.

Reuse the spend ledger from [ADR-0025](ADR-0025-durable-ai-spend-approvals.md) for a bounded Groq request. The owner opts in at launch and confirms an individual estimate in Preparation. A token permits one call to a fixed provider, model and payload bound to the exact workspace posting and snapshot. General spend approvals cannot issue a token for this operation. The gateway settles reported usage and retains outstanding liability if an attempted call has no credible usage report.

The reviewed December 3 model card lists $0.17 per million input tokens and $0.36 per million output tokens. The estimate uses full input pricing, the completion limit, and a framing allowance. Verify the account's current pricing before enabling paid requests. [Groq model card](https://console.groq.com/docs/model/openai/gpt-oss-20b).

Only a recent successful observation through the guarded public ATS transport can supply requirements. The nullable observation binds the posting to the run and digest. Portable imports cannot set the observation and overwriting a posting clears it. A deterministic projection limits the outbound body to a fixed vocabulary, required or preferred categories and numbered positions. The model returns a permutation of those positions. Local code verifies it and uses active, document-linked candidate facts for materials. The existing review, approval and trusted compensation checks govern any later handoff.

Local code rechecks the authorization, posting and evidence immediately before the provider call, then rechecks data before rendering. There is no automatic hosted fallback or replay. Launch and credential configuration are independent from discovery permission and spend authority.
