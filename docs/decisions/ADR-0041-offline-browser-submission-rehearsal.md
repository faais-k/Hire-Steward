# ADR-0041 — Rehearse browser submission with an offline fixture

Use the existing Playwright dependency and a fresh offline Chromium context to exercise one synthetic application form. The rehearsal lives under `frontend/tests/browser-rehearsal` and uses a reserved `.invalid` destination. It fulfills the exact form and confirmation URLs in memory, blocks all other requests and WebSockets, and disables service workers. The test harness has no product entry point, configurable destination, database, or credentials.

A fixture confirmation digest binds the fixed destination, synthetic applicant details, cover text, and PDF hash. A missing or changed digest stops before browser access. The browser checks the exact form attributes, consent copy, field inventory, labels, and submit control before filling and again before dispatch. The intercepted native multipart POST must carry those exact fields and PDF bytes. Each run permits a single POST and accepts only an HTTP 200 page containing one visible receipt for the confirmed digest. Changed fields or consent stop before POST. A failed request, closed browser page, or missing, duplicate, mismatched, or HTTP-rejected receipt is an unknown synthetic outcome with no retry.

Run the isolated check from the repository root with Node.js 24, the installed frontend dependencies, and Google Chrome.

```powershell
node --test frontend/tests/browser-rehearsal/run.node.mjs
```

The rehearsal's digest binding is local to the fixture. Canonical FR-37 review, approval, and eligibility have their own mounted backend integration coverage. The supported Ashby and Lever hosted application flow remains candidate-operated. An employer sandbox exercise requires the exact approved test posting, documented permission to submit once, the accepted synthetic fields and any notification consent. It also requires the normal frozen-packet review and approval, a durable claim before delivery, and reconciliation if the outcome is uncertain. [FR-37](../PRODUCT_REQUIREMENTS_MASTER.md#fr-37-decoupled-approval-workflow) · [Candidate handoff](../ashby-candidate-handoff.md) · [Employer test authorization](../codex-execution/LIVE_TEST_AUTHORIZATIONS.md#2-one-controlled-employer-application).
