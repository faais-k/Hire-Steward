# Hire-Steward fix round 2

Baseline `1c2f592400e3f3413fece5fd7d5870a9d18ec182`. The audit branch worktree contains the implementation. The auditor's categories were the starting point. Neither the auditor's case contents nor scores by item entered calibration.

## Evaluation

The newly authored synthetic split has eight distinct employer groups per partition, two reposts and four non-reposts per group. Hard negatives include same-employer roles with shared wording or a distinct team. Different roles, topics and locations are used in each partition. Each RAG partition has an independent eight-fact corpus. Answerable questions cover equivalents, reordered terms and partial overlap. Unsupported questions include plausible adjacent duties and generic verbs.

Frozen dataset SHA-256 `2b68aa5355a2b2d43d3be8dfb2fd796007727bf20b35c4335862d50e45ead83b`. Run the development command before the test command. The test command records a one-shot marker in the output directory.

```powershell
python -m scripts.evaluate_fix_round2 development test-results/fix-round2-reproduction
python -m scripts.evaluate_fix_round2 test test-results/fix-round2-reproduction
```

Four group-held-out folds on development selected thresholds from 0.60 through 0.95 at 0.05 intervals. Reposts optimize F1, then precision and then the higher threshold. Grounding prioritizes abstention, then correct grounded citations and then the higher threshold. Final thresholds are 0.95 for reposts and 0.75 for grounding. Repost fold thresholds were all 0.95. Grounding fold thresholds were 0.75, 0.75, 0.75 and 0.95. The held-out split was scored once after freeze.

Each interval is a 95% Wilson interval over the synthetic examples. Questions and posting pairs within a group are related.

| Reposts | Baseline precision | Baseline recall | New precision | New recall |
|---|---:|---:|---:|---:|
| Development fit | 0/8 [0.0–32.4%] | 0/16 [0.0–19.4%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |
| Held-out test | 0/8 [0.0–32.4%] | 0/16 [0.0–19.4%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |

Out-of-fold development repost precision and recall were both 16/16. False positives decreased from 8/32 to 0/32 on each split.

| RAG | Mode | Baseline cited answers | New cited answers | Baseline abstention | New abstention |
|---|---|---:|---:|---:|---:|
| Development fit | default hybrid | 6/18 [16.3–56.3%] | 17/18 [74.2–99.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |
| Development fit | lexical only | 6/18 [16.3–56.3%] | 17/18 [74.2–99.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |
| Held-out test | default hybrid | 2/16 [3.5–36.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |
| Held-out test | lexical only | 2/16 [3.5–36.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] | 16/16 [80.6–100.0%] |

Out-of-fold development lexical grounding was 16/18 with 16/16 abstentions. Hybrid used the default local Chroma feature-hashed embedder. The results measure the wording patterns and role contrasts in these splits. They do not establish performance on the auditor's blind sets or real postings.

## Behavior and preservation

- Repost cues remain advisory and do not merge canonical jobs or affect authorization. Candidates with incompatible declared role metadata are suppressed. Nearly identical descriptions with absent differentiating metadata can still yield hints for distinct roles.
- Grounding normalizes selected wording equivalents and retains rare-term, negation and verified-evidence gates.
- Scratch cleanup logs exception type, errno, Windows error code and the scratch category. The injected Windows-style failure preserves the denial and calls the permit function once. The intermittent original Windows failure was not independently traced to scratch cleanup.
- Bare undelimited numerals embedded in prose require a contact cue. An isolated phone field and international or formatted numbers retain parsing.
- XLSX recovery requires both workbook metadata parts to be absent and exactly one conventional worksheet. Empty text remains rejected because it has no content to ingest.
- Export, manual handoff and simulation sequencing used the same characterization tests before and after extraction. Radon CC changed from 76 to 4 for export, 57 to 35 for handoff, and 120 to 95 for simulation. Simulation remains rank F.
- Four local paths were replaced in tracked documentation. Public GitHub attribution links and intentional test addresses remain. The two current synthetic placeholders were renamed. The four historical matches have exact fingerprint exceptions.

## Targeted verification

- Before the refactors, 97 export, handoff and rehearsal characterization cases passed and seven PostgreSQL cases were deselected. The final focused selection including those areas passed 668 with seven deselected.
- Against the original runner, the injected scratch failure returned `BROWSER_EXECUTOR_UNAVAILABLE`. The fixed test returns `CANDIDATE_PLAN_APPROVAL_REQUIRED` after one authorization call and records the cleanup error category.
- New phone cases went from three false positives to zero. All three contact-cued variants were masked before and after. A one-sheet metadata-free workbook changed from `INVALID_XLSX` to parsed. The ambiguous two-sheet workbook stayed rejected. Empty and whitespace-only text stayed rejected.
- The redacted history and added-content gitleaks scans exited zero. The tracked-files grep found no owner name or mailbox match. The remaining local-path pattern matches were four Gmail API URLs containing `/users/`.
- The lockfile, backend compilation and Git whitespace check passed. There are no new dependencies or migrations. No external service or paid provider calls were made.
- The Windows offline suite finished with 2,496 passed, one POSIX-only skip, 164 PostgreSQL or Redis cases deselected and eight warnings. The final focused rerun covered the two fixture renames made after full-suite collection.

## Frozen-threshold follow-up

The follow-up used the thresholds selected in round 2. The new repost split has eight fictional job families, with 24 positive pairs and 40 hard or control negatives. Every description uses shared recruiting boilerplate. The pairwise ablation removes candidate preselection and result caps to isolate individual signals.

The score is Jaccard similarity over distinct normalized description terms, with equal weight per term. Normalization removes common glue and selected application-only copy and groups a small set of equivalent verbs. Title, location and employer are binary gates. Title uses sorted normalized tokens and selected aliases. Location and employer use exact normalized tokens. Conflicting team, department, level, commitment or workplace type rejects a hint when both values are known. These gates grant no identity or submission authority.

Run `python -m scripts.evaluate_round2_followup <new-output-directory>`. The measured run recorded the Windows source digest `b8d742d5989ad069b41d9003eca89689d73236f7b421e0d39f46d5d976fa7543`. The canonical input digest is `0dd3d74a596c8160fe159141ac0e0803f5bcae16a3fa8ac2abf3522552476ee6`.

| Cumulative repost signal | Precision, 95% Wilson CI | Recall, 95% Wilson CI | False positives |
|---|---:|---:|---:|
| description | 16/54 [19.1–42.8%] | 16/24 [46.7–82.0%] | 38 |
| plus title | 16/46 [22.7–49.2%] | 16/24 [46.7–82.0%] | 30 |
| plus location | 8/30 [14.2–44.4%] | 8/24 [18.0–53.3%] | 22 |
| plus company | 8/22 [19.7–57.0%] | 8/24 [18.0–53.3%] | 14 |
| plus role metadata | 8/14 [32.6–78.6%] | 8/24 [18.0–53.3%] | 6 |

All eight title synonyms or reorderings were signaled. None of the eight location aliases or eight low-overlap rewrites was signaled. Six of eight near-identical sibling roles without distinguishing metadata produced false hints. All eight known role-metadata conflicts suppressed the hint.

Generic-verb RAG abstention was 12/12 in each split for each mode, both against the baseline and with Round 2 at coverage 0.80 or 0.75. This includes prompts using designed, built, led, used, worked and pipelines. No new unsupported answer was observed in these patterns. Aliases and limited plural normalization can resolve a rare term when it is another supported spelling. A truly absent rare anchor still blocks the answer. The default hybrid feature-hashed vectors rank eligible facts and cannot supply an absent fact. The new set does not establish the absence of other leak patterns.

### Regression details

- The resume header test masks all 16 mobile cases across leading digits six through nine and bare, delimited, international and pipe-separated forms. The prose numeric-string set produced zero false positives among 50 cases.
- A metadata-free XLSX still has a 10 MiB input cap, a 20 MiB declared expansion budget, at most 4,096 archive entries, a 500:1 ratio limit for entries at or above 64 KiB, and capped per-entry reads. It requires a single conventional worksheet entry. The worksheet parser rejects malformed XML, invalid roots and nesting past 64 levels. It still applies row, column and cell bounds. Archives are read in place.
- Worksheet parsing uses `SafeET.iterparse(..., forbid_dtd=True, forbid_entities=True, forbid_external=True)`. DOCX uses `SafeET.fromstring(xml_content, forbid_dtd=True, forbid_entities=True, forbid_external=True)`. An unused literal entity declaration is rejected as `INVALID_DOCX_XML` in a local subprocess with a 384 MiB cap and an 8-second parent timeout. It has no references or external identifier.
- Byte snapshots capture the empty and populated profile/source API export bytes produced by the pre-refactor source. The fixed-clock comparisons use full bytes, including record ordering and checksum manifest, with no normalization.

| Extraction helper | Cyclomatic complexity |
|---|---:|
| `_export_profile_and_sources` | 21 (D) |
| `_export_application_history` | 21 (D) |
| `_export_candidate_evidence` | 19 (C) |
| `_export_compensation` | 15 (C) |
| `_review_handoff_materials` | 13 (C) |
| `_handoff_materials` | 11 (C) |
| `_simulation_answer_failure` | 21 (D) |
| `_simulation_posting_hashes` | 6 (B) |

The Windows follow-up selection passed 552 tests with seven PostgreSQL cases deselected and one dependency warning.
