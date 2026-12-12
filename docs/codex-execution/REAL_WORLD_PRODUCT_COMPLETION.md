# Hire-Steward real-world candidate workbench

**READY FOR REAL CANDIDATE-MANAGED JOB APPLICATIONS** through public discovery, local preparation and personal completion on the official site. Hosted field filling and delivery require separate external permissions and verification.

## Source and environment

December 12, 2026. Local branch `codex/real-world-hire-steward-completion` uses the primary repository's Git history. The linked checkout is in `.codex/worktrees/final-product-build/Autonomous-Job-Search-Agent` under the local user's profile. Its ancestry includes hosted baseline `c29299be95d9aafea5b7547e44bf5799b0dbc619`, local product checkpoint `86875cde096e6ce7179ea9619eec7f75dde5ca57` and its closeout `8e5fda714d4e3c1c6d20818605daa085a944c5ef`. The Alembic head remains `0029_integration_connections`. Native PostgreSQL migrated a fresh isolated named profile and reopened it across process restarts. The separate `owner-candidate` profile also started with zero jobs, facts and applications, and with all public sources inactive.

The main candidate journey uses **Home → Find Jobs → Prepare application → Applications**. The browser rehearsal and extension use the separate Controlled profile. [Owner playbook](OWNER_MANUAL_E2E_PLAYBOOK.md) · [Public-board workflow decision](../decisions/ADR-0052-candidate-public-board-workflow.md).

## Evidence and implementation status

| Capability | Status | Evidence or remaining requirement |
| --- | --- | --- |
| Real workspace and onboarding | REQUIRES USER CONFIGURATION | Candidate mode and guided setup ran on port 8797 with a private PostgreSQL cluster and active worker. Enter your own candidate information and review imported evidence in a fresh profile. The walkthrough used a fictional test identity and three verified test skills. |
| Approved public ATS discovery | WORKING WITH REAL DATA | UI enabled Greenhouse's official board and the real connector ingested 18 live listings. Board selection, throttling, provenance, observation and revocation reuse the source registry. Existing Lever and Ashby readers are available for exact reviewed boards. This walkthrough made its live read against Greenhouse. |
| Posting URL intake | WORKING WITH REAL DATA | The UI resolved Greenhouse posting `8214721` and reused its current public observation. The database still contained 18 jobs. It selected the posting UUID rather than the immutable snapshot UUID. |
| Pasted job description | WORKING IN CONTROLLED ENVIRONMENT ONLY | Existing intake and failure recovery pass targeted application tests. Unsupported URL imports direct the user to this workflow with user-supplied provenance. |
| Ranking and eligibility | WORKING WITH REAL DATA | The genuine Ontario role produced a partial match against three verified sample skills. Exact qualification headings prevent a mention of a preferred technology from changing the category of later requirements. Compatibility, mandatory coverage, evidence confidence and publication date are sortable. The full employer text stays available for manual review. Salary comparison across currencies and experience-level filtering remain incomplete. |
| Tailoring, edits and downloads | WORKING WITH REAL DATA | Application preparation generated the genuine role's résumé and company-specific cover letter in deterministic mode at zero model cost. Chrome froze, reviewed and downloaded both PDFs. The candidate's saved name appears in the materials. The restarted candidate process exported both reviewed DOCX files from the recovered packet. |
| Official-site handoff and tracking | WORKING WITH REAL DATA | The exact active Greenhouse application destination was shown. Applications kept the role in READY FOR REVIEW through a process restart. The saved packet reopened, with its review intact. **Record a Past Submission** was visible and was left untouched. The 409 `COMPENSATION_PROVENANCE_REQUIRED` prevented Hire-Steward authorization for this posting. The user can visit the official page and decide whether to act independently. [Genuine Ontario Software Engineer posting](https://job-boards.greenhouse.io/greenhouse/jobs/8214721). |
| Recruiter draft and verified mailbox | WORKING WITH REAL DATA | The editable local draft workflow searched the current official publication. That posting gave no unambiguous application address. Fixture checks exercised explicit instructions, ambiguous addresses and accommodation contacts. Cross-site recruiter search and Gmail-hosted drafts remain unimplemented. |
| Hosted browser and extension assistance | BLOCKED BY EXTERNAL PERMISSION | No authorized hosted disclosure and form contract was supplied. The official Greenhouse form is public, while this candidate's data stayed local. The unpacked extension and managed executor remain available in Controlled mode. |
| Gmail delivery and employer ATS submission | REQUIRES USER CONFIGURATION | Existing guarded Gmail send and Lever employer-issued scope are retained. The isolated launcher disables both. The current Gmail OAuth connection uses `gmail.send`. A Gmail-hosted draft would require a new narrowly authorized operation and compatible OAuth consent. [Google draft API](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/create). |
| Campaign and uncertain outcomes | WORKING IN CONTROLLED ENVIRONMENT ONLY | The existing scheduled worker, exact source consent, campaign Stop and receipt-ledger controls remain in place. This pass exercised the real loopback confirmed-submit test and left live sends off. A full real-source campaign-through-preparation run was outside this focused walkthrough. |
| Broad job-search and extraction vendors | NOT IMPLEMENTED | The UI searches stored permitted boards or ingests candidate-supplied information. There is no general internet-search provider, external crawl or authenticated job-board session in this build. |

## Verification

- Native Chrome exercised candidate navigation, board review, real discovery, exact URL import, match explanation, stored job tracking, deterministic documents, both reviewed PDFs, local recruiter draft and official handoff. The restarted isolated process reopened the frozen packet. The known compensation block and prior-submission form were both visible.
- Focused Python includes source permissions, public URL and mailbox negatives, exact matching, document preparation, the mounted API inventory and actual Playwright employer-loopback confirmation. No schema changes were required.
- The focused Python result was 130 passed, one approved PostgreSQL deselection and exit 0. Locked dependencies, Python compilation, Alembic head and the real browser-loopback case passed.
- Frontend typecheck, production build and 43 focused Vitest tests passed. After the final import-filter correction, a fresh production build and its eight focused frontend tests passed. Native Chrome repeated the genuine link import twice with an excluding filter and kept the same 18 stored jobs. Full regression, Docker recovery and exact-candidate hosted CI remain separate QA work.
- The isolated walkthrough used no owner documents, employer credentials, applicant transmissions, sent email or paid inference. The candidate runtime remains loopback-only. No checkpoint was rewritten or published.

## Run locally

Use a fresh named profile for personal data. Preserve the workspace name for restart.

```powershell
./start-manual-e2e.ps1 -Mode Manual -Workspace owner-candidate -Setup
```

Open [the candidate workbench](http://127.0.0.1:8797/). Add your own profile and evidence, then choose **Find My Jobs**. When your employer board is outside the default catalogue, review its public access contract and add the exact board in the launcher and Advanced Tools. [Full owner walkthrough](OWNER_MANUAL_E2E_PLAYBOOK.md#mode-b--owner-approved-public-boards-and-candidate-handoff).

The next live step for the owner is to complete an application personally on an official destination they choose and then record the actual outcome in Applications. A live extension or managed submit requires an exact permitted employer form, approved fields and disclosures, and a receipt contract. A future cloud draft test requires the user's OAuth consent and approval of the exact synthetic draft and mailbox operation.
