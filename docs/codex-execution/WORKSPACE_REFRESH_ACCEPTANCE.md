# Candidate workspace refresh

## Scope

The workbench now groups navigation by career workflow and candidate knowledge, offers persistent light and dark themes, and exposes source, career-stage, targeting and pagination controls in Find Jobs. Profile, evidence, settings, applications and campaign views retain their existing operations. The campaign view distinguishes preparation from external submission.

The public board catalogue adds employer boards relevant to AI engineering in India. Catalogue entries do not grant permission to submit. Search-stage labels describe explicit title or seniority markers and do not change eligibility. Retired linked evidence is excluded from matching and answer retrieval. Questions about personal authorization, availability and salary expectations require a current candidate answer or explicitly consented exact-question memory.

## Live discovery observation

An isolated candidate workspace used the existing approved fact passages and saved targeting preferences. Public Greenhouse and Ashby board retrievals returned 139 active stored postings at the time of the check. Eight matched the saved role taxonomy. Their deterministic fit tiers were two partial, two weak and four insufficient-data results. No strong match was established. The isolated workspace did not contain complete candidate contact details, so its readiness blockers cannot establish the owner workspace's readiness. Posting availability changes over time.

The newly checked boards included Lynx Analytics, Outmarket and AiStudio. Their public endpoints returned 9, 19 and 1 postings respectively in the isolated sync. No application was submitted. The owner workspace was not modified to create these results. Public provider references are the [Greenhouse job board API](https://docs.greenhouse.io/job-board.html) and [Ashby public posting API](https://developers.ashbyhq.com/docs/public-job-posting-api).

## Candidate and Gmail boundaries

The owner workspace was previously observed through the application interface with 40 verified facts and a populated phone field. Source registrations and reusable answers were absent at that observation. The owner must confirm current sponsorship, notice and any missing application preferences before those answers are reused. The existing retrieval index uses feature-hashed lexical vectors, not a trained semantic embedding model.

The existing Gmail fixture remains test-only. Creation requires an explicit approval of the displayed mailbox, recipient, message and attachment hashes for one draft creation and one exact-ID readback. No email is sent. An ambiguous result must be reconciled without another creation. No hosted draft is claimed until the provider returns and verifies its ID.

## Verification

The Windows non-PostgreSQL run passed 1,811 tests with 3 skipped. The isolated native PostgreSQL run passed 147 tests with 8 skipped. Redis cases required a dedicated test URL that was unavailable locally. One Windows case required POSIX permissions. Three PostgreSQL cases were intentionally excluded by their backend-specific conditions. Focused final provenance tests passed 24 tests. The frontend passed 130 Vitest tests, TypeScript and the production build. The complete isolated Chromium run passed 577 tests. Lockfile and Python compilation checks passed.

The visual review covers eight screens in controlled and isolated candidate workspaces at 1366 and 1920 desktop widths and a 390 mobile width, with light and dark themes. The capture checked page errors, theme application and horizontal page overflow. The local screenshot gallery and test artifacts stay in the ignored `test-results` directory because they may contain candidate information. The owner workspace was not used for screenshot fixtures.

The local Docker engine was unavailable for Compose recovery. Hosted Compose results apply only to the corresponding pushed commit. Gmail hosted creation remains pending explicit approval of the exact preview and access to the connected workbench environment. No Gmail write, employer submission or paid inference was performed during this refresh.
