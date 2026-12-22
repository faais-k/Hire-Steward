# Hire-Steward audit repair ledger

Audit baseline `76141ab679c6de11ccecbea279c72f88df889704`. This run starts at `2b930b4379aee28ccb62842839f376fde180a812`, which already includes the discovery and workspace commits published after the audit. Repairs use `hs-audit-fixes` in a separate worktree. The acceptance record supplied by the owner remains the authority for thresholds.

| Record | Priority | Status | Evidence or next step |
|---|---|---|---|
| HS-00 | P1 | FIXED_VERIFIED | Separate branch and baseline measurements. Original files preserved. |
| HS-01 | P1 | CODE_COMPLETE_UNVERIFIED | 246 focused tests passed. Full release checks pending. |
| HS-02 | P1 | CODE_COMPLETE_UNVERIFIED | 189 backend checks and 7 focused Vitest checks passed. Release suite pending. |
| HS-03 | P2 | CODE_COMPLETE_UNVERIFIED | Public reference checks passed. Historical mDNS references remain restorable. |
| HS-04 | P2 | CODE_COMPLETE_UNVERIFIED | 89 parser and upload checks passed. Release suite pending. |
| HS-05 | P2 | CODE_COMPLETE_UNVERIFIED | 101 parser/API checks and 9 evidence UI tests passed. |
| HS-06 | P2 | CODE_COMPLETE_UNVERIFIED | 30 synthetic reposts, 50 negatives, and mounted detail check passed. |
| HS-07 | P2 | BLOCKED_OWNER | Synthetic benchmark available. Need 50 human-labeled queries and approved local corpus. |
| HS-08 | P2 | NOT_A_DEFECT | Bound handoff rejects four missing gates. Manual record is a candidate attestation. |
| HS-09 | P2 | CODE_COMPLETE_UNVERIFIED | Atomic import split. 34 focused checks passed. Other rank-F paths remain. |
| HS-10 | P2 | IN_PROGRESS | Filelock resolved 30 advisories. Six affected packages remain. |
| HS-11 | P1 | IN_PROGRESS | Existing service-container workflow can verify this branch. |
| HS-12 | P2 | BLOCKED_OWNER | Three live ATS reads passed. Approved AI calls, test inbox and Lever sandbox pending. |
| HS-13 | P2 | CODE_COMPLETE_UNVERIFIED | 100 inert document boundary cases passed locally. |
| HS-14 | P3 | CODE_COMPLETE_UNVERIFIED | Heading-first fact suggestions passed focused parser checks. |
| HS-15 | P3 | TODO | Scanned-PDF error is actionable. Optional OCR execution remains open. |
| HS-16 | P3 | CODE_COMPLETE_UNVERIFIED | PDF worker and alias checks passed. Redis verification pending. |
| HS-17 | P3 | TODO | Reproduction pending |
| HS-18 | P3 | FIXED_VERIFIED | Engineering corpus labeled and candidate evidence benchmark executed. |
| HS-19 | P3 | IN_PROGRESS | Baseline generated. Repaired-branch report pending. |
| HS-20 | P3 | IN_PROGRESS | Source worktree isolated and artifacts excluded. Owner-local artifacts remain in place. |

## HS-00 — Baseline and preservation

- `git status --porcelain=v1 -uall --branch` found 19 untracked files and no tracked modifications or staged changes in the primary checkout. The audit's dirty source had already been committed in `4bd7559` and `2b930b4`. Existing untracked documentation and the reserved filename remain in the primary checkout.
- A dedicated OS temporary backup holds the status, commit metadata, both binary diffs and exact copies of all 19 untracked files. The recovery location is provided privately. `git worktree add -b hs-audit-fixes test-results/hs-audit-fixes HEAD` exited 0.
- `gitleaks git --log-opts=--all --redact=100` flagged four historical occurrences across 83 commits. Review identified two values repeated through history: a test-only environment placeholder and a fixed request idempotency key in an offline unit test. The source worktree scan found the same two test values. Raw reports stay outside Git. A final-source scan is still required.
- Checkpoint `ea973c9`. The generated baseline measured 1,812 offline passes, 1 platform skip, 157 deselected, and 86.99% line coverage. TypeScript, build, compilation, lockfile and 130 Vitest tests exited 0. Playwright listed 577 cases. `pip-audit` exited 1 with 57 advisories in seven packages. No lint or static Python checker is configured in the project metadata.

## HS-19 — Evidence generation

The generator is initialized before product changes. Each invocation writes its actual command logs and rebuilds the evidence report from its own outputs. Baseline and final run artifacts remain separate.

## HS-01 — Phone redaction

- Red run `python -m pytest -q backend/tests/unit/test_audit_phone_redaction.py --tb=no` exited 1 with 51 failures and 59 passes on the initial synthetic matrix. The existing expression recognized a narrow grouping and matched numeric text without context.
- The coordinate mapper now uses a bounded candidate span, regional numbering-plan checks through pinned `phonenumbers`, and context for numeric labels, dates, currency and explicitly labeled contact fields. Replacement spans retain the original Unicode coordinates.
- The focused run with the redaction matrix, held-out library numbering examples, coordinate and section citations, AI gateway and RAG exited 0 with 246 passed and one existing dependency warning. The development matrix contains 64 phone formats, 45 non-phone values and one prompt regression. The holdout adds 64 formatted library example numbers. These figures measure constructed formats.
- Configurable region preference is available at the mapper interface. Location text lacks a reliable ISO country field, so the normal caller uses the supported regional plans. Unlabeled digit sequences remain inherently ambiguous. Provider-side live testing was outside this check.
- Commit `56ea259`. Synthetic development recall 64/64 (95% Wilson CI 94.34%–100%). Specificity 45/45 (92.13%–100%). Held-out examples 64/64 (94.34%–100%). All eight region groups passed 8/8 in each phone split. The intervals describe the cases, which share numbering plans.

## HS-02 — Answer grounding

- The development split red run `python -m pytest -q backend/tests/unit/test_audit_rag_grounding.py -k development --tb=short` exited 1 with 32 failures and 8 passes. A boolean overlap or vector similarity could ground an unrelated question and attach irrelevant facts.
- The repaired development split exited 0 with 40 passed and 120 evaluation questions deselected. Grounding now requires support for the rarest question terms in the same permitted fact and checks corpus-weighted coverage, lexical score and negation. Vector distance can resolve ranking ties after lexical support.
- The React red test found that the existing API response contained evidence gaps that the question view did not render. The UI and API client now surface them.
- Commit `ab73b0c`. The first combined evaluation caught a compatibility regression for the existing `Skill: PostgreSQL` prefix. After treating `Skill:` as framing, the same suite exited 0 with 189 passed and one existing dependency warning. The synthetic evaluation had 60/60 answerable cases and 60/60 abstentions (95% Wilson CI 93.98%–100% for each). Questions share topic families, so these are fixture-level results. The API, current provenance and unreviewed evidence checks passed. The focused React suite passed 7 tests and typecheck exited 0.

## HS-04 — Office archive parsing

- Red run `python -m pytest -q backend/tests/unit/test_audit_office_archive.py --tb=short` exited 1 with 3 failures and 1 pass. DOCX accepted a benign DTD and lacked entry-count and compression-ratio checks.
- DOCX and XLSX now use the pinned defensive XML parser for every XML member. Both paths check the archive budget before extraction and use bounded reads. Tests exercise benign DTD rejection, low configured budgets and valid citation coordinates. Harmful expansion payloads were not generated.
- Green run covering the new checks, existing document parser tests and upload API exited 0 with 89 passed and one existing dependency warning.
- Commit `113e4a3`.

## HS-05 — Empty document handling

- `python -m pytest -q backend/tests/unit/test_audit_empty_documents.py --tb=short` initially exited 1 with 9 failed and 6 passed. The format dispatcher accepted empty text and returned inconsistent errors for other formats.
- The common dispatcher rejects empty uploads and handles blank text, Office documents and workbooks. The upload API retains the existing 400 empty-body contract. The UI distinguishes no readable content and a PDF that needs OCR.
- The focused parser and API suite exited 0 with 101 passed. EvidenceView Vitest passed 9 tests and TypeScript passed. Commit `3111145`.

## HS-03 — Public HTTPS references

- `python -m pytest -q backend/tests/unit/test_audit_posting_reference_urls.py --tb=no` initially exited 1 with 60 failed and 3 passed. The ATS validator accepted non-public IP addresses.
- The ATS and stored-reference paths share validation. ATS links require HTTPS and reject non-public literal destinations. The first full run caught the added mDNS exclusion breaking restores of older offline fixture references and a changed invalid-scheme error precedence. The follow-up retains historical mDNS references for restoration and filters them on the public ATS path.
- The first adapter/API run passed 175 tests. The full-run restore failures passed in the focused compatibility rerun, which exited 0 with 35 tests. The subsequent URL and retrieval compatibility run exited 0 with 227 tests. No hostname resolution was attempted.

## HS-06 — Cross-source reposts

- The mounted detail test initially exited 1 because the verified source-specific identity had no cross-source similarity hint.
- The detail API compares active records from other ATS providers for the same employer, title and location. It checks a bounded set of 200 recent observations and returns up to five hints with at least 0.8 trigram Jaccard overlap. It does not merge or reserve applications.
- The synthetic matrix passed 30/30 positives (Wilson 95% CI 88.65%–100%) and 50/50 negatives (92.87%–100%). The mounted API, Greenhouse/Ashby and discovery persistence group passed 23 tests. Different titles, locations, employers, content, missing location and older than the bounded candidate set can reduce recall.

## HS-07 and HS-18 — Retrieval measurement

- `python -m scripts.evaluate_candidate_retrieval --synthetic` exited 0 with 24 questions over 12 synthetic passages. All four tested strategies scored synthetic MRR and Recall@3 of 1.0 on 12 answerable questions. BM25, feature hashing and fusion abstained on 0/12 unsupported questions when used as raw rankers. Lexical grounding abstained on 12/12.
- The script measures Precision@K, Recall@K, MRR, nDCG@K, unsupported-question abstention and paired MRR bootstrap intervals. This synthetic set showed no ranking advantage for a replacement embedder, so the indexed vector model and dimensions are unchanged. Learned model comparisons on approved candidate passages await the owner's labels and corpus.
- The legacy engineering-source script identifies its corpus in its JSON output.

## HS-08 — Application transition review

- Direct status changes cannot set Applied. The exact handoff confirmation rechecks frozen material, matching approval, consent, and packet integrity before recording candidate evidence.
- Mounted tests withheld confirmation for a missing frozen resume, removed approval, revoked consent and a changed packet hash. The older manual recording path persisted channel `MANUAL`, state `ATTESTED` and proof kind `CANDIDATE_ATTESTED`; it made no provider submission. The focused compatibility rerun passed 35 tests. See the [generated transition diagram](application-status-transitions.md).

## HS-09 — Portability complexity

- Added a characterization test that fails after SQL flush. It proves both the profile and Answer Bank changes roll back. The pre-refactor characterization run exited 0 with 5 tests. Existing tests cover portable round-trip fidelity, content hashes and secret scrubbing.
- `commit_import_dataset` now coordinates validation and 23 named restore phases within the original transaction. Validation, single-savepoint ownership, flush order, filesystem staging and failure handling preserve the original order. A late database failure can still leave an unreferenced, content-addressed blob.
- `radon cc -n A -s backend/app/services/data_portability.py` measured the import entry point at CC 8, down from 222. Restore methods peak at 21. The focused portability checks exited 0 with 34 passed. File changes are limited to the portability service and its remediation tests.
- Rank F inventory after the split (22 functions). Export and preview and the submission and policy paths still need separate characterization before refactoring.

| Module | Remaining functions and CC |
|---|---|
| adapters/lever | parse_posting_payload 68 |
| api/routes/application_tracking | _build_manual_handoff_packet 57 |
| api/routes/job_discovery | list_job_postings 75, get_job_detail 43 |
| domain/application_preparation | generate_tailored_resume 66 |
| domain/candidate_profile | calculate_profile_completeness 50 |
| domain/data_portability | validate_bundle_entity_records 64 |
| domain/job_matching | assess_job_match 131, evaluate_requirement 125 |
| services/ai_service | execute_task 92 |
| services/background_worker | _poll_scheduled_discovery 54 |
| services/candidate_evidence | finalize_document_version 52 |
| services/data_portability | export_dataset 76, _preview_import_dataset 60 |
| services/document_parser | parse_xlsx 74 |
| services/interview_simulator | evaluate_interview_answer 44 |
| services/job_discovery | orchestrate_discovery_run 48 |
| services/job_matching | load_candidate_evidence 68 |
| services/local_campaign | validate_candidate_packet 41 |
| services/simulation_service | execute_simulation 120 |
| services/submission_eligibility | evaluate_compensation_eligibility 43, evaluate_same_company_cooldown 41 |

## HS-10 — Dependencies

- The baseline identified 57 advisories in seven packages. Upgrading only filelock from 4.2.12 to 4.7.0 reduced its reported advisories from 30 to zero. The next scan reported 27 across ChromaDB (5), opentelemetry-api (1), orjson (8), Pillow (1), pytest (2) and Starlette (10).
- The first full run with filelock reported 2,223 passed, 6 failed, 1 skipped, and 157 deselected. The six failed cases involved historical URLs, URL error ordering and grounding vocabulary. Their focused reruns passed after compatibility remediation. Final suite results remain required.

## HS-12 — External integration acceptance

- `python -m scripts.verify_public_boards --confirm-public-read greenhouse/lynxanalytics lever/wealthfront ashby/outmarket` exited 0 on 2026-12-22 UTC. Production adapters normalized 9 Greenhouse, 12 Lever and 19 Ashby listings.
- Public GET results cover these boards only. Obtain the exact approved inbox, sandbox requisition, and provider/model cost authorizations for the remaining live tests. Follow the [external acceptance checklist](VERIFICATION_CHECKLIST.md).

## HS-13 — Untrusted document boundary

- 100 inert combinations of document presentation and policy vocabulary exercised the external prompt sanitizer and read-only native tool boundary. The cases assert contact redaction, stable system instructions, no privileged tool exposure and zero executions. They use a local contract provider. This does not measure the behavior of a live model.
- The combined run with phone, PDF and alias tests exited 0 with 283 passed.

## HS-14 — Fact type suggestions

- The new six-case suite initially exited 1 with three failures where text overrode the heading. Classification now favors section headings and matches whole terms. Canonical verification remains unchanged.
- The focused classification and profile parser run exited 0 with 56 passed.

## HS-16 — PDF and compatibility coverage

- Direct worker tests exercised page records and the scanned-PDF error. Dynamic alias tests verified that legacy imports reuse the canonical singleton objects. Existing subprocess cases still run through the ordinary PDF adapter. The focused combined group passed 283 tests. Real Redis evidence remains part of HS-11.
