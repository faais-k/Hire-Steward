# ADR-0042 Unattended local packet preparation

The campaign worker can freeze an exact local résumé and cover letter at the end of preparation when the operator starts the API with `HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS=true` and enables the local campaign. Existing installations default to draft-only preparation. Matching, current source, verified evidence, compensation and cooldown gates still apply before preparation.

The worker creates a review-required tracker record and one unreviewed packet for a new application in the same transaction as the campaign stage. Existing tracked applications remain untouched, including when the operator and worker try to start tracking the same posting concurrently. The packet retains the campaign candidate, posting fingerprint and verified fact hashes. The feature supplies an empty answer list because the worker has no exact employer form questions to match.

Preparation opens the existing packet and its exact hash. A recorded review stays available after reloading. The candidate reviews and authorizes that specific packet through the existing FR-37 transitions. The preparation worker has no dispatch step. A browser or provider delivery continues to require the relevant channel verification and explicit permission. [Local campaign](ADR-0034-local-campaign.md) · [Delivery projection](ADR-0039-campaign-delivery-projection.md).
