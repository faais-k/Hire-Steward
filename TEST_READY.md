# Audit release checks

**Release gate closed.** The audit candidate is on `hs-audit-fixes`. The hosted suite passed. A Windows native browser-revocation case differed in its failure reason, and external test delivery still requires approval.

- [Measured evidence](docs/EVIDENCE.md) has the generated offline, coverage, TypeScript, Vitest, build and advisory results for the source revision it identifies.
- [Audit ledger](docs/LEDGER.md) records the reproduction, patch and remaining acceptance work for each audit item.
- [External acceptance checklist](docs/VERIFICATION_CHECKLIST.md) covers the approved test inbox, exact sandbox requisition, provider call permissions and private retrieval labels.

| Gate | Review evidence |
|---|---|
| Offline suite, coverage and frontend | Read the generated report and confirm the measured source matches the release candidate. |
| PostgreSQL, Redis, Compose recovery and Chromium | Confirm both GitHub Actions jobs for the proposed source. Browser listing measures collection. |
| Live arrival and provider receipt | Confirm one approved dispatch to an owner-controlled test destination through the frozen packet and exact approval gates. Inspect the independent receipt and attachment identities. |
| Retrieval quality | Evaluate with at least 50 human-labeled queries over the approved local corpus. |
| Secret and workspace review | Verify a clean source branch, staged file inventory and secret scans. Review unresolved dependency advisories. |

Use the commands in [the measured report](docs/EVIDENCE.md) to regenerate local evidence. Keep test recipient details, credentials, resumés and mailbox artifacts outside Git.
