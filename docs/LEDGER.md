# Hire-Steward audit repair ledger

Audit baseline `76141ab679c6de11ccecbea279c72f88df889704`. This run starts at `2b930b4379aee28ccb62842839f376fde180a812`, which already includes the discovery and workspace commits published after the audit. Repairs use `hs-audit-fixes` in a separate worktree. The acceptance record supplied by the owner remains the authority for thresholds.

| Record | Priority | Status | Evidence or next step |
|---|---|---|---|
| HS-00 | P1 | FIXED_VERIFIED | Separate branch and baseline measurements. Original files preserved. |
| HS-01 | P1 | FIXED_VERIFIED | 64/64 held-out phone formats and 45/45 negative development examples. Provider calls are tracked under HS-12. |
| HS-02 | P1 | FIXED_VERIFIED | 60/60 supported and 60/60 unsupported synthetic cases. UI and real Chromium paths verified. |
| HS-03 | P2 | FIXED_VERIFIED | Public-reference and compatibility checks passed. No arbitrary destination fetching. |
| HS-04 | P2 | CODE_COMPLETE_UNVERIFIED | 89 parser and upload checks passed. The explosive XML stress fixture remains unrun. |
| HS-05 | P2 | FIXED_VERIFIED | 101 parser/API checks and 9 evidence UI tests passed. |
| HS-06 | P2 | FIXED_VERIFIED | 30 synthetic reposts, 50 negatives, and mounted detail check passed. |
| HS-07 | P2 | BLOCKED_OWNER | Synthetic benchmark available. Need 50 human-labeled queries and approved local corpus. |
| HS-08 | P2 | NOT_A_DEFECT | Bound handoff rejects four missing gates. Manual record is a candidate attestation. |
| HS-09 | P2 | CODE_COMPLETE_UNVERIFIED | SQLite and PostgreSQL round-trip, hash, scrubbing and rollback verified. Export and submission paths retain rank-F functions. |
| HS-10 | P2 | BLOCKED_UPSTREAM | All four available fixes tested. Nine distinct IDs remain across three packages. |
| HS-11 | P1 | FIXED_VERIFIED | Hosted PostgreSQL and Redis and 577 Chromium passes. Windows native discrepancy detailed below. |
| HS-12 | P2 | BLOCKED_OWNER | Three live ATS reads passed. Approved AI calls, test inbox and Lever sandbox pending. |
| HS-13 | P2 | CODE_COMPLETE_UNVERIFIED | 100 inert document boundary cases passed locally. |
| HS-14 | P3 | FIXED_VERIFIED | Heading-first fact suggestions passed 56 focused checks. |
| HS-15 | P3 | TODO | Scanned PDFs get an actionable OCR error. The optional in-app engine is still absent. |
| HS-16 | P3 | FIXED_VERIFIED | PDF worker and alias checks passed. Hosted Redis-backed suite passed. |
| HS-17 | P3 | IN_PROGRESS | Compensation mutation run and survivor-focused tests. Other survivors remain open. |
| HS-18 | P3 | FIXED_VERIFIED | Engineering corpus labeled and candidate evidence benchmark executed. |
| HS-19 | P3 | FIXED_VERIFIED | Baseline and repaired branch evidence generated, with source metadata and reproducible commands. |
| HS-20 | P3 | FIXED_VERIFIED | Checked the clean audit worktree and local inventory. Primary owner work is preserved. |

## HS-00 — Baseline and preservation

- `git status --porcelain=v1 -uall --branch` found 19 untracked files and no tracked modifications or staged changes in the primary checkout. The audit's dirty source had already been committed in `4bd7559` and `2b930b4`. Existing untracked documentation remains in the primary checkout. The reserved filename was moved intact.
- A dedicated OS temporary backup holds the status, commit metadata, both binary diffs and exact copies of all 19 untracked files. The recovery location is provided privately. `git worktree add -b hs-audit-fixes test-results/hs-audit-fixes HEAD` exited 0.
- `gitleaks git --log-opts=--all --redact=100` flagged four historical occurrences across 83 commits. Review identified two values repeated through history: a test-only environment placeholder and a fixed request idempotency key in an offline unit test. The source worktree scan found the same two test values. Raw reports stay outside Git. Final results appear under HS-20.
- Checkpoint `ea973c9`. The generated baseline measured 1,812 offline passes, 1 platform skip, 157 deselected, and 86.99% line coverage. TypeScript, build, compilation, lockfile and 130 Vitest tests exited 0. Playwright listed 577 cases. `pip-audit` exited 1 with 57 advisories in seven packages. No lint or static Python checker is configured in the project metadata.

## HS-19 — Evidence generation

The generator is initialized before product changes. Each invocation writes its actual command logs and rebuilds the evidence report from its own outputs. Baseline and final run artifacts remain separate. [Original generated baseline](https://github.com/faais-k/Hire-Steward/blob/31a5df6ab44be6f03521535f19bc5ded58f196fb/docs/EVIDENCE.md).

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

The package scan initially returned 57 findings, representing 46 distinct advisory IDs. The combined installed environment returned 14 findings, representing nine distinct IDs. Duplicate reports with the same ID are counted once here. Neither run skipped a package.

| Dependency | Before | After | Distinct IDs before → after | Evidence or mitigation |
|---|---:|---:|---:|---|
| filelock | 4.2.12 | 4.7.0 | 30 → 0 | `65819b2`. The first full run identified six unrelated compatibility regressions. Restores and grounded vocabulary were repaired and rerun. |
| Starlette | 0.52.1 | 1.3.1 | 5 → 0 | `41fe968`. 111 focused and 2,345 offline tests passed. |
| pytest | 8.4.2 | 9.0.3 | 1 → 0 | `54a415a`. Isolated full offline selection passed 2,346 tests with one Windows permission-bit skip. |
| OpenTelemetry API | 1.45.1 | 1.45.2 | 1 → 0 | `78073b3`. Isolated full offline selection passed 2,346 tests. The SDK and semantic conventions move with their version constraints. |
| ChromaDB | 1.5.9 | 1.5.9 | 4 → 4 | No fix version reported. The app uses an in-process Rust-backed PersistentClient, no Chroma HTTP listener or dynamically loaded embedding provider. Keep Chroma unexposed. |
| orjson | 3.13.0 | 3.13.0 | 4 → 4 | No fix version reported. Application HTTP and stored-data paths use framework JSON and the standard library. orjson remains installed through the locked transitive graph. |
| Pillow | 13.0.0 | 13.0.0 | 1 → 1 | No fix version reported. Application code does not expose ImageMath. PDF intake uses its isolated extraction worker and enforces limits. |

Existing deployment boundaries limit exposure. The affected transitive code remains installed. Re-run the advisory scan before any release. Remaining IDs are PYSEC-2026-311, PYSEC-2026-3813 through 3815, PYSEC-2026-4403 through 4406, and CVE-2026-137940.

## HS-11 — Service-backed suites

- Local Windows clean clone of `31a5df6` installed the lockfile and frontend packages. Native PostgreSQL passed 147 tests with eight skipped, five for a missing local Redis URL and three SQLite-only cases. Full Chromium passed 566, failed two and left nine serial cases unrun. The first hosted run reproduced the same assertions.
- `ede3c2a` preserved both original questions as abstention checks and kept the separate grounding and citation assertions on an evidenced question. Focused local Chromium passed 32 tests. Hosted [50991625598](https://github.com/faais-k/Hire-Steward/actions/runs/50991625598), source `41fe968`, passed 2,480 Python tests with 23 skips, 133 Vitest, 577 Chromium, the browser and Chrome contracts, the loopback receipt and authenticated Compose recovery.
- Hosted tests start disposable PostgreSQL 17 and Redis 7.4. The local 147-test run used isolated PostgreSQL 18 test databases. This proof covers isolated services and the loopback receiver. External delivery requires the owner-controlled destination in HS-12.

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

## HS-15 — Optional OCR

Image-only documents still return OCR_REQUIRED. The evidence view offers a text-based export or a separately processed local OCR file. There is no integrated OCR engine or page-backed provenance for an OCR transcript yet. An adapter needs to preserve parser replay, text hashes and the PDF resource limits before it can be enabled.

## HS-20 — Source hygiene

- The oversized archive, reserved Windows filename and eight inactive PostgreSQL scratch directories were relocated intact to a sibling preservation directory. The file backup covers the original 19 untracked records. Reference repositories, owner documents and NTFS junctions were preserved.
- The audited branch does not track credentials, dumps, databases, archives, backup folders or browser profiles. The measured source `78073b3` has 913 blobs totaling 9,537,302 bytes. The largest is `uv.lock` at 768,229 bytes. The full path and byte inventory is available locally.
- Historical scanning found two repeated, reviewed test-only strings. The repeated full-history scan exited 1 for the same four historical test-fixture occurrences. The exact tracked-source scan flagged the same two known test values. The audit commit range and staged patches exited 0 under gitleaks. The primary branch retains the owner's untracked documentation.

## Changed source by record

| Record | Implementation or test locations | Checkpoint |
|---|---|---|
| HS-00 | `docs/LEDGER.md`, `scripts/audit_evidence.py`, `docs/EVIDENCE.md` | `ea973c9`, `31a5df6` |
| HS-01 | `backend/app/evaluation/pii_mapper.py`, `test_audit_phone_redaction.py` | `56ea259` |
| HS-02 | `backend/app/services/rag_retrieval.py`, `backend/app/api/routes/ai_router.py`, `frontend/src/views/AiView.tsx`, `test_audit_rag_grounding.py` | `ab73b0c`, `531e459`, `ede3c2a` |
| HS-03 | `backend/app/domain/job_posting.py`, `test_audit_posting_reference_urls.py` | `449697d`, `05ffad3` |
| HS-04 | `backend/app/services/document_parser.py`, `uv.lock`, `test_audit_office_archive.py` | `113e4a3` |
| HS-05 | `document_parser.py`, `backend/app/api/routes/candidate_profile.py`, `frontend/src/components/EvidenceImportPanel.tsx`, `test_audit_empty_documents.py` | `3111145` |
| HS-06 | `backend/app/services/job_identity.py`, `backend/app/api/job_schemas.py`, `backend/app/api/routes/job_discovery.py`, `frontend/src/views/OpportunitiesView.tsx`, `test_audit_cross_source_reposts.py` | `f64fa88` |
| HS-07 and HS-18 | `scripts/evaluate_candidate_retrieval.py`, `scripts/evaluate-engineering-retrieval.py` | `7065cf3` |
| HS-08 | `test_manual_handoff_fact_gates.py`, `test_application_tracking_api.py`, `docs/application-status-transitions.md` | `db91e05` |
| HS-09 | `backend/app/services/data_portability.py`, `test_data_portability_remediation.py` | `9dd1288` |
| HS-10 | `pyproject.toml`, `uv.lock` | `65819b2`, `41fe968`, `54a415a`, `78073b3` |
| HS-11 | Existing `.github/workflows/ci.yml` and the repaired assertions in `frontend/tests/e2e` | `ede3c2a` |
| HS-12 | `scripts/verify_public_boards.py`, `docs/VERIFICATION_CHECKLIST.md` | `f3a02da` |
| HS-13 | `test_audit_untrusted_evidence.py` and the HS-01 sanitizer | `996ed3e` |
| HS-14 | `backend/app/domain/candidate_evidence.py`, `test_audit_fact_suggestions.py` | `b34a60d` |
| HS-15 | Prior `pdf_extraction_worker.py` failure path and the HS-05 UI message | `3111145` for UI only |
| HS-16 | `test_modern_pdf_extraction.py`, `test_service_compatibility_imports.py` | `9cb3d7b` |
| HS-17 | `test_compensation_mutation_boundaries.py`, `test_application_tracking.py` | `e84c604` |
| HS-19 | `scripts/audit_evidence.py`, `docs/EVIDENCE.md`, `README.md`, `TEST_READY.md` | `ea973c9`, `b447ff8` |
| HS-20 | `.gitignore`, local preservation and inventory | See HS-20 |

## HS-17 — Mutation testing

- Cosmic Ray 8.9.0 in a disposable clone generated 257 compensation mutations using the pure domain regression suite. It killed 209 and left 48 survivors. This suite differs from the auditor's, so the two initial percentages are separate measurements. A broader two-file baseline timed out at 20 seconds under concurrent load. The direct run passed 71 tests. The isolated pure-domain command ran with a 120-second worker timeout.
- Replayed all 48 survivors against the old tests plus 16 new boundary cases. Twenty-two failed assertions and 26 survived. This accounts for 231/257 killed across the same mutation set. New cases check money precision and finiteness, valid and missing bounds, exact limits, period eligibility, range normalization and overflow. The business policy is unchanged.
- Isolated `validate_status_transition` produced 33 mutations. Eight were killed, 22 survivors changed only postponed type annotations, and equality versus identity was equivalent for members of the same enum. The new raw-status error assertion killed the two previously surviving input-normalization mutations.
- The locked focused project run passed 52 with exit 0. An initial sandboxed run reached 52 passes, then exited 1 because Windows denied cleanup of the test's temporary directory. The rerun allowed that directory cleanup. No assertions changed.
- The copied exact-packet approval predicate killed 43/57 mutations against synthetic bindings. The copied duplicate-delivery hold query killed 31/65 query mutations with SQLite-backed synthetic records and a stubbed identity scope. These samples cover the specified predicates. Full-service mutation coverage and the remaining survivors stay open.

## Verification passes and release gate

- Functional runtime candidate `78073b3`: generated Windows report measured 2,346 passes, one POSIX-only skip, 157 deselected PostgreSQL or Redis cases, 87.32% line coverage and 133 Vitest passes. TypeScript, Vite, compilation and lock validation passed. The advisory command exited 1 with the remaining upstream findings in HS-10. Hosted [50994336596](https://github.com/faais-k/Hire-Steward/actions/runs/50994336596) passed 2,481 Python tests with 23 skips, 577 Chromium, 14 browser contracts, two loopback delivery scenarios, four Chrome contracts and Compose recovery.
- Reviewed the audit diff for path boundaries, no approval or compensation changes, schema and API/UI wiring, rerun behavior, and staged secrets. Import restore phases retain the pre-existing order, savepoint and collision behavior. The candidate leaves the complexity, OCR, owner-labeled retrieval and external requirements listed above open.
- Clean room: a fresh clone installed committed dependencies and migrated isolated PostgreSQL. Local and hosted Chromium exposed two unsupported question fixtures. After repair, both relevant local browser workflows passed and the fresh hosted check passed the full suite. The separate clean-room live receipt, authorized provider calls and any employer sandbox dispatch remain blocked pending owner details.
- Remaining owner inputs are an exact test inbox and recipient for one reviewed-packet delivery and readback, an owner-controlled Lever requisition and local sandbox access, allowed hosted provider models and per-call cost caps, and at least 50 query labels over an approved local corpus. No mailbox was accessed and no employer submission or billable inference ran in this audit.

### Final source verification

- Tested source `e84c60496a0bdc3aa7add9d65ec6c9a2a8219e31`. The [generated report](EVIDENCE.md) records exact local commands and exits. Windows offline rose from 1,812 to 2,363 passes, from 86.99% to 87.32% coverage, and from 130 to 133 Vitest passes. The final offline selection had one POSIX-only skip, 157 PostgreSQL or Redis deselections, and eight dependency warnings. The report generator exits 1 because pip-audit found the known remaining advisory IDs. All other checks exited 0.
- [Hosted CI 50996628647](https://github.com/faais-k/Hire-Steward/actions/runs/50996628647) completed successfully for the same commit. Python 2,498 passed, 23 skipped and 10 warnings. Vitest 133 passed, Chromium 577 passed. The browser rehearsal had 14 passes, the loopback receipt group had two, and the extension contracts had four. Authenticated Compose recovery passed. Linux skipped 20 Windows-specific checks and three SQLite variants of native PostgreSQL cases.
- A second Windows clean-room clone installed the committed uv lock and ran offline npm ci for the frontend. The production build passed. Against fresh PostgreSQL 18.4, Chromium passed 89 selected full-stack tests, including the 26-step journey and independent bundle integrity and restore. The native suite exited 1 with 146 passes, eight skips and one failure. Five Redis cases required a local Redis URL and ran in hosted CI. Three SQLite variants were inapplicable to the PostgreSQL selection.
- The full Windows native run returned `BROWSER_EXECUTOR_UNAVAILABLE` in the interactive revocation case, which expected `CANDIDATE_PLAN_APPROVAL_REQUIRED`. It recorded a rejected attempt, and read-only inspection of the isolated receiver database showed zero receipts. The exact single case passed on a separate PostgreSQL 18.4 cluster. The cause of the intermittent executor unavailability remains unconfirmed. Keep this failure in the release record even though hosted native PostgreSQL and the single-case rerun passed.
- Alembic head `0037_browser_question_reviews`. The audit range adds no migrations. Both clean-room test databases used the committed graph.
- The primary checkout remains at `2b930b4` on `codex/real-world-primary`, with zero tracked modifications and 18 preserved untracked paths. Evidence files, database state and the owner workspace were outside test execution.

**NOT PRODUCTION READY.** The Windows clean-room discrepancy and the exact external test dispatch gate remain open. No merge into the primary branch was performed.

## Audit follow-up

### HS-17 — Mutation denominator and test selection

The prior 209/257 measurement came from commit `9dd1288cc08360b7c50157d87c0de8d20d818bcd` with Cosmic Ray 8.9.0, Python 3.12.13 and pytest 8.4.2. The exact configuration was:

```toml
[cosmic-ray]
module-path = "backend/app/domain/compensation.py"
timeout = 120
excluded-modules = []
test-command = '.venv/Scripts/python.exe -m pytest -q backend/tests/unit/test_compensation_policy.py'
[cosmic-ray.distributor]
name = "local"
```

A fresh detached clone of audit baseline `76141ab679c6de11ccecbea279c72f88df889704` installed its committed lock offline. Cosmic Ray baseline, init and exec exited 0. The rerun killed 209/257 and left 48 survivors with zero worker errors. Git showed identical compensation source and selected tests at the two revisions. The independent audit gives 225/257 without its exact test command. The 16-count difference cannot be attributed to the audited commit. A second configuration appended `backend/tests/unit/test_adversarial_compensation_cooldown.py` to the same test command. Its unmutated baseline passed. Replaying the 48 surviving mutations killed 16 more, yielding 225/257 with 32 survivors and zero worker errors. This exactly reproduces the independent count through test selection. The audit's own command is still unavailable.

### HS-11 — Windows native revocation traces

Captured one run of 20 isolated cases and 20 native suite-prefix runs at `e84c604`. Each ordered pytest subprocess executed the first 35 native cases in collection order through `postgres-interactive-revoked`. Each isolated subprocess executed just the target. All variants used disposable schemas and a loopback receiver against PostgreSQL 18.4 on Windows. Host process counts include existing unrelated services, and other local checks ran concurrently during part of the series.

| Mode | Revocation passes | Free RAM at executor start | Total processes | Chrome/Edge | Node | Chrome launch ready |
|---|---:|---:|---:|---:|---:|---:|
| Isolated | 20/20 | 693–1,905 MiB | 368–392 | 62–63 | 5 | 374–1,102 ms |
| Ordered | 18/20 | 603–1,655 MiB | 360–390 | 62 | 5–6 | 337–1,545 ms |

Ordered runs 2 and 6 returned `BROWSER_EXECUTOR_UNAVAILABLE` in `read_ready` with `process_io_failed` and exit code 1. Chrome had reported ready after 1,545 ms and 685 ms. Free RAM at these executor starts was 1,164 MiB and 1,256 MiB. The failures occurred after successful launch, with pre-permit Action Needed. Six more ordered runs passed with additional tracing. Fault injection in the source runner showed that a pipe read error before authorization and a scratch cleanup error after authorization denial both produce the observed category, stage and fallback. The actual failing operation remains unresolved. A startup retry or health check would not address the observed phase. The replays keep the original failures in the record.

### HS-04 and HS-09 — Bounded intake and restore characterization

The bounded Office subprocess test supplies an inert DOCTYPE with no entities. The worker uses the existing 384 MiB process memory fence and an eight-second parent timeout. It checks `INVALID_DOCX_XML`. The entity-expansion attack fixture remains unrun. The default CI Python run includes this test.

PostgreSQL characterization reproduced a foreign-key error restoring discovery history into an empty migrated schema. The restore staged scalar foreign keys without ORM relationships. SQLAlchemy flushed a dependent discovery run before its subscription during the audit-sequence lock. The restore now flushes dependency groups within the original transaction. Source and destination use separate, independently migrated disposable schemas. The tests cover all represented archive entities, matching record counts after re-export, a changed bundle rejected using its stale checksum, omission of a synthetic subscription lease token, and preservation of original profile and Answer Bank rows after a failure triggered after both SQL writes. The focused SQLite and PostgreSQL selection passed 19 tests. The existing CI job runs both dialects. `radon cc -n F -s backend/app` still reports the 22 functions listed in HS-09. `commit_import_dataset` stays at CC 8.

### HS-02 and HS-06 — Evaluation splits

HS-02 used development questions to revise lexical support. The numerical minimum coverage stayed at 0.80. The original development and evaluation questions had separate labels but shared an indexed corpus and IDF statistics. The follow-up isolates development and regression corpora and adds a new held-out corpus. With unchanged application code, it grounded 60/60 supported questions and abstained on 60/60 unsupported questions in the new test partition.

HS-06 introduced 0.80 and its original fixtures in the same commit. Independent threshold selection on the original sample is unproven, so the original 30 positives and 50 negatives are development data. A fresh test partition uses different descriptions and transformations. With the frozen 0.80 threshold, it detected 30/30 reposts with zero false positives among 50 negatives. These are synthetic datasets. The combined grounding, repost and Office selection passed 288 checks.

### HS-12 and HS-20 — Opt-in network activity and publication review

The original ATS smoke ran through `scripts.verify_public_boards --confirm-public-read`, with explicit board handles. Repeating the CLI without the flag exited 2. The flag is checked before constructing the HTTP client. The script aggregates status and counts in memory, and writes no listing payload. Git changes record board handles and counts. The audit added no fetched listing payloads or candidate personal data from this smoke. Default CI disables live discovery and does not invoke the smoke script.

The GitHub repository metadata returned `visibility: public` and `private: false`. The all-history scan exited 1 for four occurrences of two known test-only fixtures. Values remain redacted.

| File and line | Commit | Classification |
|---|---|---|
| `backend/tests/unit/test_ai_gateway.py:612` | `bdd2d760fd03515dab142d59685ebd23a1ca42b7` | Synthetic environment placeholder for a denied-provider unit test |
| `backend/tests/unit/test_ai_gateway.py:548` | `475f875b1d8d24866f661cecb5a30c0c0fb24714` | The same placeholder at an earlier revision |
| `backend/tests/unit/test_challenger_m4_adversarial.py:540` | `bdd2d760fd03515dab142d59685ebd23a1ca42b7` | Synthetic request idempotency key for an offline replay unit test |
| `backend/tests/unit/test_challenger_m4_adversarial.py:516` | `475f875b1d8d24866f661cecb5a30c0c0fb24714` | The same idempotency key at an earlier revision |

### Hosted verification

Tested source `d0c9eaee4eab29d4a35e5c9de9675adf6bb08e96`. The PostgreSQL restore repair is `15b9be3`. Corpus isolation is `395a61b`, and the bounded DTD check is `d0c9eae`. Hosted Python passed 2,629 tests with 23 skips. Vitest passed 133 and Chromium passed 577. Compose recovery and the loopback and Chrome contracts passed. The audit added no migrations or dependency changes. [Hosted CI](https://github.com/faais-k/Hire-Steward/actions/runs/51051761047).

**NOT PRODUCTION READY.** The Windows post-launch failure and the previously recorded external release gates remain open.
