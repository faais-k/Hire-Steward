# ADR-0059 · Keep browser question reviews scoped to the application

**Status** · Accepted

Managed browser inspection and Chrome assistance can record a bounded unanswered question with its form fingerprint. Store the question and local candidate draft in `browser_question_reviews`. Keep the operator-facing audit limited to the reason and the form digest. A changed packet, form or question invalidates the prior local draft. A stale revision or revoked permission blocks changes to the checkpoint.

The local answer does not authorize data release and does not enter the Answer Bank automatically. The candidate can transfer it on the official page. For reusable automation, consent through the existing Answer Bank, freeze and approve a fresh packet, and reinspect the current form. Sensitive answers stay with the candidate on the employer site. Reinspection can clear a prior question intervention without changing the application to Applied or reopening a held submission.

Migration `0037_browser_question_reviews` creates a table referencing the existing submission plan. It makes no changes to existing records. Downgrade refuses to drop stored reviews. Use a compatible backup when a version rollback is necessary.
