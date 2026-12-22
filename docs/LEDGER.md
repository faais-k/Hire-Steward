# Hire-Steward audit repair ledger

Audit baseline `76141ab679c6de11ccecbea279c72f88df889704`. This run starts at `2b930b4379aee28ccb62842839f376fde180a812`, which already includes the discovery and workspace commits published after the audit. Repairs use `hs-audit-fixes` in a separate worktree. The acceptance record supplied by the owner remains the authority for thresholds.

| Record | Priority | Status | Evidence or next step |
|---|---|---|---|
+| HS-00 | P1 | IN_PROGRESS | Snapshot saved and review branch created |
| HS-01 | P1 | CODE_COMPLETE_UNVERIFIED | 246 focused tests passed. Full release checks pending. |
| HS-02 | P1 | IN_PROGRESS | Development split passed after the fix. Evaluation split pending. |
| HS-03 | P2 | TODO | Reproduction pending |
| HS-04 | P2 | TODO | Reproduction pending |
| HS-05 | P2 | TODO | Reproduction pending |
| HS-06 | P2 | TODO | Reproduction pending |
| HS-07 | P2 | TODO | Human-labeled evaluation data is pending |
| HS-08 | P2 | TODO | Reproduction pending |
| HS-09 | P2 | TODO | Reproduction pending |
| HS-10 | P2 | TODO | Reproduction pending |
| HS-11 | P1 | TODO | Reproduction pending |
| HS-12 | P2 | TODO | Exact live delivery targets and inference scope are pending |
| HS-13 | P2 | TODO | Reproduction pending |
| HS-14 | P3 | TODO | Reproduction pending |
| HS-15 | P3 | TODO | Reproduction pending |
| HS-16 | P3 | TODO | Reproduction pending |
| HS-17 | P3 | TODO | Reproduction pending |
| HS-18 | P3 | TODO | Reproduction pending |
| HS-19 | P3 | IN_PROGRESS | Evidence generator is in progress |
| HS-20 | P3 | TODO | Reproduction pending |

## HS-00 — Baseline and preservation

- `git status --porcelain=v1 -uall --branch` found 19 untracked files and no tracked modifications or staged changes in the primary checkout. The audit's dirty source had already been committed in `4bd7559` and `2b930b4`. Existing untracked documentation and the reserved filename remain in the primary checkout.
- A dedicated OS temporary backup holds the status, commit metadata, both binary diffs and exact copies of all 19 untracked files. The recovery location is provided privately. `git worktree add -b hs-audit-fixes test-results/hs-audit-fixes HEAD` exited 0.
- `gitleaks git --log-opts=--all --redact=100` flagged four historical occurrences across 83 commits. Review identified two values repeated through history: a test-only environment placeholder and a fixed request idempotency key in an offline unit test. The source worktree scan found the same two test values. Raw reports stay outside Git. A final-source scan is still required.
- Coverage, test counts, compilation, lockfile and advisory results will be recorded by the evidence generator.

## HS-19 — Evidence generation

The generator is initialized before product changes. Each invocation writes its actual command logs and rebuilds the evidence report from its own outputs. Baseline and final run artifacts remain separate.

## HS-01 — Phone redaction

- Red run `python -m pytest -q backend/tests/unit/test_audit_phone_redaction.py --tb=no` exited 1 with 51 failures and 59 passes on the initial synthetic matrix. The existing expression recognized a narrow grouping and matched numeric text without context.
- The coordinate mapper now uses a bounded candidate span, regional numbering-plan checks through pinned `phonenumbers`, and context for numeric labels, dates, currency and explicitly labeled contact fields. Replacement spans retain the original Unicode coordinates.
- The focused run with the redaction matrix, held-out library numbering examples, coordinate and section citations, AI gateway and RAG exited 0 with 246 passed and one existing dependency warning. The development matrix contains 64 phone formats, 45 non-phone values and one prompt regression. The holdout adds 64 formatted library example numbers. These figures measure constructed formats.
- Configurable region preference is available at the mapper interface. Location text lacks a reliable ISO country field, so the normal caller uses the supported regional plans. Unlabeled digit sequences remain inherently ambiguous. Provider-side live testing was outside this check.

## HS-02 — Answer grounding

- The development split red run `python -m pytest -q backend/tests/unit/test_audit_rag_grounding.py -k development --tb=short` exited 1 with 32 failures and 8 passes. A boolean overlap or vector similarity could ground an unrelated question and attach irrelevant facts.
- The repaired development split exited 0 with 40 passed and 120 evaluation questions deselected. Grounding now requires support for the rarest question terms in the same permitted fact and checks corpus-weighted coverage, lexical score and negation. Vector distance can resolve ranking ties after lexical support.
- The React red test found that the existing API response contained evidence gaps that the question view did not render. The UI and API client now surface them.
