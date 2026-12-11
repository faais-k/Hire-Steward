# Stage 3 acceptance scenarios

## Stage 3B interactive browser

The local findings below passed on `a557d94ab542` or byte-identical runtime and fault-probe inputs. Hosted browser contracts, shared credential sessions and whole-host load faults remain outside the declared local contract. [Final verification](EVIDENCE.md#final-stage-3b-verification).

| Boundary | Relevant scenario and acceptance |
| --- | --- |
| Form contract | Node and mounted cases exercise server-loaded documents, semantic selection controls, a conditional PDF field and changed disclosures. Unexpected legal answers, frames, script widgets and unknown controls stop safely. |
| Candidate action | LOGIN and SESSION_EXPIRED markers exercised against the local employer. The human assistance URL is pinned to the same isolated draft. A fresh approval is needed and the superseded token cannot start another attempt. OTP, MFA and CAPTCHA share the marker boundary. Live authentication, credential reuse and CAPTCHA bypass are outside the contract. |
| POST authorization | The relay checks actual multipart field and attachment contents before requesting a permit. Cancellation, revoked approval and expired lease during form loading each stopped before POST in the mounted SQLite and PostgreSQL cases. |
| Crash and reconciliation | Expired lease without intent settles a known pre-POST stop. Lost receipt and database settlement failure preserve the no-retry boundary. The Windows Job Object test checks cleanup of a killed executor's descendant. |
| Local resource failure | Private scratch creation failure is tested without altering real disk capacity. The Windows job has a total committed-memory limit. Genuine whole-host disk-full and low-memory conditions remain unrun. |
| Network and privacy | Only fixed literal-loopback step GETs and one exact POST are available. DNS resolution and external browser egress are outside this adapter. Attachments are the generated PDF bytes, independent of browser-visible paths. |

## Stage 3 baseline contract

Final acceptance for `ee16f78b685d` covers the isolated native HTML form contract. Interactive form families, authenticated human resume and unrun risk scenarios below remain open for broader deployment. [Executed verification](EVIDENCE.md#december-11-final-frozen-acceptance).

| Boundary | Scenario | Check or release disposition |
| --- | --- | --- |
| Source and consent | Wrong posting, stale packet, revoked authorization, changed disclosure | Exact source and packet revalidation in the mounted workflow. Revocation before enqueue and changed materials after enqueue passed in SQLite and native PostgreSQL. Changed disclosure in `browser-executor.node.mjs`. |
| Browser destination | Scheme, redirects, off-origin requests, WebSockets, iframe fields | Only the exact literal loopback endpoint is relayed. Disallowed URL and redirect in `browser-executor.node.mjs`. External DNS and hosted site behavior require a separate adapter acceptance run. |
| Browser data | Hidden fields, wrong attachments, candidate identity, file paths | Hidden field case and byte checks in the browser suite. Uploads use in-memory, generated PDFs and fixed names. Existing output or local file paths are outside the contract. |
| Form family | Shadow DOM, frames, conditional or multistep controls, login/OTP/CAPTCHA and legal terms | The supported native multipart form accepts the exact reviewed identity fields and two generated PDFs. Browser cases exercise rejection of changed disclosures, frames and unexpected dialogs. Interactive form handling and an authenticated human-resume path remain open. |
| Dispatch | Duplicate or cross-channel attempt, ambiguous outcome, stale approval | Persisted posting claim with exact replay. Two native PostgreSQL workers competed for one approved queue item. The accepted attempt produced one employer POST. A conflicting Lever attempt was blocked before transport. |
| Settlement | Application ID, frozen snapshots, atomic history | The queued worker test checks actual employer storage, exact PDF hashes, persisted receipt, Applied in the Pipeline API and dispatch audit events. Unknown receipt retains the claim. |
| Recovery | Database failure after POST, deadlock, worker lease or duplicate queue message | Injecting a settlement failure after the employer's receipt preserves the claim as unknown and blocks replay. Encrypted PostgreSQL restore retained the unresolved browser claim. Extended deadlock, split-brain and property tests remain unrun. |
| Resource use | Oversized responses, browser device limits, disk-full and low-memory failures | Relay limits HTML body and attachment bytes, disables side traffic and bounds process time. PDF limits are enforced in a child. Browser-specific low-memory, disk-full and process termination acceptance is open. |
| Worker boundary | Permission or packet changes after scheduling, cancellation and a second worker | The application worker obtains the durable claim, revalidates the current source and approved material, checks the lease and consent lifetime, and enters the browser only if those checks pass. Browser form validation runs again before the relay permits a POST. The native race, cancelled request and changed packet checks passed. |
| Credentials and artifacts | Browser profile leakage, private paths in the diff, and inherited secrets | The executor opens a fresh context, blocks unrelated requests, and uses in-memory generated attachments. The redacted source audit found no private configuration matches. Hard process termination and browser profile remnants require further stress verification. |
| Evidence | Private or quarantined file, stale version, wrong commit, malformed PDF | Exact GitHub tree allowlist, symlink and changed-byte checks, separate per-fact review, latest-version provenance checks and PDF fixture tests. No confidential data or live GitHub import used. |

Employer and Gmail outcomes require separate exact-destination authorization. Resume approved browser work on the published operator-approved test contract with one explicit synthetic POST, a known receipt or safe reconciliation path and consent covering any generated notifications. Keep candidate sessions and owner data outside verification.
