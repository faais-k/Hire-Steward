# Hire-Steward owner manual E2E playbook

Use the primary repository checkout on `codex/real-world-primary` for both modes. The launcher creates a separate PostgreSQL cluster for each named profile inside `%LOCALAPPDATA%\HireStewardManualE2E`. It creates dedicated evidence and Chroma paths, uses PostgreSQL task polling and binds to loopback. Installed Fieldwork has its own data and launcher.

## Start and diagnose

Install Python 3.12, uv, Node.js and a supported native PostgreSQL distribution. Install Google Chrome for the managed Controlled form. Point `-PostgresBin` to the PostgreSQL `bin` folder if the installation path is custom. Redis and Docker are optional for these manual profiles.

From the isolated checkout, run:

```powershell
./start-manual-e2e.ps1 -Mode Controlled -Workspace owner-demo -Setup
```

Setup installs existing locked dependencies, builds the workbench and packages the unpacked extension in `extension/dist`. Omit `-Setup` on subsequent starts. Use `-CheckOnly` separately for the prerequisite and port check. Controlled opens [the synthetic workbench](http://127.0.0.1:8796/) and prints the synthetic employer receipt counter URL. Manual opens [the candidate workbench](http://127.0.0.1:8797/).

Open **System Health**. Expect a ready database, an active worker and an active scheduler. Review the launcher terminal and the named profile's `postgres-tools.log` and `postgres.log` if readiness fails. Leave those logs in the profile. In Manual mode, choose a free `-Port` if the default port is busy. Controlled mode keeps port 8796 for extension pairing. Each workspace name selects separate storage and can be open only once.

## Mode A · Controlled journey

| Action | Expected evidence and recovery |
| --- | --- |
| Open **Candidate Profile** and **Evidence Library** | The synthetic candidate and a verified Python fact backed by the uploaded sample text are present. Keep personal information outside this profile. |
| Open **Opportunities** and select **AI Engineer (Synthetic employer)** | See the synthetic provenance label, Python requirement and match explanation. The listing is available for a local rehearsal. |
| Open **Autopilot**, choose **Enable local Autopilot**, then **Queue today’s scan** | The worker drives the stored posting through matching, policy and preparation. **Draft ready for review** appears under Recent opportunities. Check System Health and the candidate's reason if it stops. |
| Choose **Read local draft**, **Open Preparation**, then **Load frozen Autopilot packet** | The résumé and cover letter appear in the editors. Review the requirements and evidence. A material edit requires a current packet and fresh review. |
| Choose **Record Packet Review**, then **Approve Reviewed Packet** | Approval follows review of the exact packet. If the compensation, facts, employer posting or policy is stale, the workbench asks for correction before approval. |
| Choose **Open manual handoff**, then **Inspect employer form** | Verify the synthetic employer, loopback URL, applicant and two attachment hashes. The description explains the local side effect. |
| Check the test-form approval box and choose **Send to employer test form** | The worker fills a real local HTML form and submits two PDFs. Refresh browser delivery if needed. Expect `synthetic-hire-steward-001` and one entry on the receipt counter. |
| Reload the workbench and open **Pipeline** | The synthetic application is **Applied** and the recorded proof remains visible. The Activity Log records reservation, write intent, settlement and confirmation. If the result is uncertain, check the employer receiver and reconcile before considering any alternative. |
| Verify Stop using a fresh named Controlled profile | Enable and queue a scan. For a guaranteed pre-dispatch check, open System Health and pause the worker before queuing the approved test form. Stop Autopilot, then resume the worker. Expect zero accepted submissions for that profile. Enable Autopilot again and queue a new revision if you want to resume. Review approvals again for that revision. |

Use a different named profile for a fresh managed submission. A receiver protects its posting from duplicate acceptance. Restarting a named profile preserves its prior receipt, tracking and permission state.

## Chrome assistant in Mode A

1. In a **separate Chrome test profile**, open `chrome://extensions`, enable Developer mode, choose **Load unpacked**, and select `extension/dist`. If necessary, run `node scripts/build-extension.mjs` from the checkout first.
2. In a fresh Controlled workspace, open the approved browser review. Expand **Fill the synthetic form with Chrome**.
3. Open **Hire-Steward Controlled Assistant**. Generate and copy its one-time pairing code. Paste it into the workbench and choose **Pair with Chrome extension**. A refreshed form and a valid exact packet are required.
4. Open the reviewed synthetic employer tab from the extension. Invoke the extension on that tab, and choose **Fill this tab**. Check the synthetic name and email. Download the reviewed PDFs from Preparation and select them yourself in the employer form.
5. Keep the managed send and the extension-assisted manual submission as separate rehearsals. For the extension rehearsal, make the final click yourself if desired, check the isolated receiver and record the outcome in the workbench as candidate-attested. The extension never sends the form or establishes employer proof in Pipeline.
6. **Disconnect** clears the pending pairing and preview. A used or expired code requires a fresh preview. A changed or unsupported form requires manual completion.

The extension uses temporary current-tab access and accepts pairing messages from the exact Controlled workbench origin. It has no wildcard website access, background browsing or credential storage. It is distributed here as an unpacked local package. [Chrome activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) · [Chrome extension messaging](https://developer.chrome.com/docs/extensions/reference/manifest/externally-connectable).

For an exactly permitted Lever form in Manual mode, use **Use the Chrome assistant** in the approved Handoff. Open the extension on the workbench to generate its code, review the disclosure and pair. Open the official application in Chrome, inspect the current tab and review the proposed fields. Fill only after reviewing what the page receives. Return to the same Handoff and select **Save form progress** to see the intervention in Applications. Select attachments, finish unanswered fields and submit personally.

For a cooperating hosted form approved under `hosted-screening-v1`, open **Managed browser** in Handoff. Confirm the destination, choose the permission duration and allow inspection. If you want the worker to submit the reviewed contact information, screening answers and PDFs, explicitly allow those disclosures. Inspect the current form again after changing permission, then use the separate exact form approval. Use **Revoke browser permission** to stop new requests for the packet. Check Applications to reconcile a delivery already in progress. A site entry still requires an operator-reviewed terms reference and a recent source observation.

## Mode B · Owner-approved public boards and candidate handoff

Start the real-candidate profile from the primary checkout. Keep its workspace name when you restart.

```powershell
Set-Location -LiteralPath 'C:\projects\Personal\AI-ML\AI-ML\Autonomous-Job-Search-Agent'
./start-manual-e2e.ps1 -Mode Manual -Workspace owner-candidate-primary -Setup
```

Open [the candidate workbench](http://127.0.0.1:8797/) and check the **Candidate workspace** label. Omit `-Setup` after the first build. Keep the same name on restart to reopen its database and evidence. To use the existing `owner-candidate` profile, close its running launcher first and use that name instead. A new name starts with empty data.

| Action | Expected evidence and recovery |
| --- | --- |
| In **Home**, choose **Edit my profile**, **Upload or review résumé** and **Set job preferences** | Save the candidate's own contact details and import a PDF, DOCX or supported LaTeX source. Use **Download current knowledge** to save a private JSON view of approved facts, active source links and consented answers. Check each proposed fact against its source passage before verification. Record legal answers yourself and grant reuse only after review. Home shows saved identity and verified facts. |
| Choose **Find My Jobs**, then select an employer under **Public employer boards** | Read the employer and provider references. Approve periodic public reads and click **Enable and find jobs**. Results are real observations. Revoke an employer board from **Advanced Tools → Source Registry**. Its future reads stop. |
| Choose **Paste job link** | Enter a hosted Greenhouse, Lever or Ashby posting under an enabled, permitted board. The current posting opens with its match. For an unsupported or unavailable link, choose **Paste job description**. Candidate-supplied details remain unverified. |
| Select an opportunity and open **Match Assessment** and **Requirements & Facts** | Check compatibility, coverage, confidence and open questions. The **Full Job Description** tab shows the source text. Use the search and sort controls to compare results. Open the verified official application from its exact active posting. |
| Choose **Prepare application** and **Generate Tailored Draft** | Edit the grounded résumé and cover letter. Verify claims and sensitive answers. **Save to Pipeline Plan** freezes them. **Record Packet Review** records review so you can download PDF, Word or LaTeX source. Pay shown on a public listing may still need trusted proof. An approval block keeps in-app delivery disabled. |
| In **Preparation**, choose **Draft Recruiter Message** | Review the draft subject and message. The workbench shows an explicit published application address only when the current official posting supplies one. Use **Copy Message** to transfer the text yourself. Check the recipient and attachments in your mail client. |
| Use **Open official application** in Find Jobs for personal completion | Review the employer's official form, pick the reviewed files and answer the remaining questions yourself. On an exactly permitted Lever posting, the candidate-activated extension can preview and fill contact fields and supported approved screening answers after a separate disclosure confirmation. Use the candidate-assisted Lever instructions below to pair. Uploads and final submission remain manual. |
| In **Applications**, choose **Prep → Open saved packet** | The saved local packet opens after a reload or restart. Generate a fresh draft when you need to edit it. Apply only after reviewing the current posting and requirements. |
| In **Applications**, open **Handoff → Record a Past Submission** after completing a submission yourself | Record the actual date and notes. The tracking history stores candidate attestation. For an uncertain automated attempt, inspect the delivery state and use the corresponding reconciliation control. |
| In **My Job Agent**, choose **Start Auto Apply** | The worker queues discovery and prepares eligible opportunities. Configure the daily schedule in India time and inspect policy flags. Pause retains the schedule and fences queued work. Resume uses a fresh revision. Stop disables pending campaign work. |
| In **Settings & Policy → Delivery connections**, review Gmail and Lever | Use `-EnableGmailDrafts` for the separate draft OAuth grant. From an approved packet, create one reviewed draft and use **Applications → Needs Action** to find it. This launcher keeps credentialed sends off. Lever needs employer-issued authorization for the exact posting scope. [Private Gmail configuration](../gmail-connection.md) · [Operations runbook](../operations-deployment.md). |

Featured boards are preconfigured as options. For another employer, add an explicit reviewed board allowlist entry such as `-Board 'lever/your-employer-board'` when starting the workspace. In **Advanced Tools → Source Registry**, enable the source with its reviewed terms, add the exact subscription and choose **Sync**. Confirm the posting provenance before moving to Preparation.

### Candidate-assisted Lever form scope

The Manual workspace defaults to `http://127.0.0.1:8797/` and may use another permitted loopback port with `-Port`. Build the unpacked package with `node scripts/build-extension.mjs`, then load `extension/dist` from a separate Chrome test profile. Open the extension popup while the desired Hire-Steward workbench tab is active. Its one-time code binds to that exact loopback origin and expires after two minutes. In the reviewed application Handoff, confirm disclosure for the exact posting and pair.

The extension rechecks the Lever URL, visible name and email labels, and form fingerprint. It proposes those contact fields and can match exact, approved answers to supported text fields, single-select dropdowns, radio groups and individual checkboxes. Review every proposed value before choosing to fill. Use **Save form progress** in Handoff to surface unfinished work under **Applications → Needs Action**. Complete unresolved and sensitive questions, select the reviewed documents, and submit on the employer page yourself. Reinspect if the form changes and record the outcome after you complete it. The tracker labels your report as candidate attestation.

When the browser or Chrome assistant reports a specific missing question, open **Applications → Needs Action → Handoff** and look for **Employer questions**. Save an ordinary answer for the current form. Use the answer on the official site yourself, or separately grant reuse in the **Answer Bank**, freeze a new packet, and approve it before reinspecting. The local save does not share the answer or advance the submission. A changed form clears its old local answer.

Configure an exact posting only after verifying the employer's terms for the intended operation. In the private PowerShell process environment, provide a JSON array containing a record through `HIRE_STEWARD_APPLICATION_FORM_PERMISSIONS` with `channel` (`CHROME_ASSISTED` or `MANAGED_BROWSER`), `source`, exact `board`, `posting`, current `snapshot_sha256`, exact `url`, a meaningful `terms_reference`, and an ISO-8601 UTC `expires_at`. For managed screening include `"contract":"hosted-screening-v1"`. Start Manual mode with `-EnableCandidateForms`. The app requires a fresh public source observation as well as candidate approval. Keep this configuration in the private launch environment.

The managed browser supports the original `hosted-static-v1` HTML contract and the opt-in screening contract for cooperating forms. Both restrict HTTPS requests to the exact approved destination. Unsupported controls or unanswered questions require candidate action. Auto Apply queues read-only inspection. Managed submission requires separate exact form approval, while Chrome always leaves the final action to the candidate. External employer compatibility and submission still need an authorized live test.

## Keep evidence sources current

1. Open **Evidence Library → Synced evidence**. Choose **Local folder**, enter the absolute path to an approved evidence folder, and optionally list file extensions. Check the permission box and choose **Register source**. Keep confidential employer files outside registered folders.
2. Wait for the first worker scan. **Sync history** shows imported, unchanged, removed and rejected files. Open a document to review its stored passage, then explicitly verify the relevant pending fact. **Home → Download current knowledge** saves a local JSON snapshot of current verified facts and cited sources.
3. Edit or replace an approved file and wait for the next check, normally within about a minute with the worker active. **Sync now** queues an immediate scan. **Reconcile all files** also rechecks content hashes. Wait for the run to settle before reviewing new facts. Review blocks remain visible when a source cannot be read or a file is unsupported.
4. Choose **Remove source** and confirm to stop future reads. Evidence that only came from that source retires, and unsupported facts need review again. Historical documents remain for audit. Do not use source removal as an erasure control.
5. To read a standalone local Git repository choose **Local Git repository** and limit the file types to those you intend to import. The source preview shows the scanned path and observed HEAD. GitHub requires **Public GitHub repository** or **Private GitHub repository**, `owner/repository`, and one to five exact permitted paths such as `README.md, pyproject.toml`. A GitHub preview shows the commit that supplied its bytes. Inspect contributions separately before verifying them as candidate facts.
6. For a private GitHub source, provide a fine-grained token in the launch process's `EVIDENCE_GITHUB_PRIVATE_TOKEN` and set `EVIDENCE_GITHUB_PRIVATE_REPOSITORIES` to the approved repository identifiers. Grant **Contents: read** to only the approved repository and restart Manual mode with `-AllowPrivateGitHub`. Keep credentials out of chat, shell history and Git. [GitHub Git blobs permissions](https://docs.github.com/en/rest/git/blobs#get-a-blob).

**Rebuild search index** in **Advanced Tools → AI & Usage** rebuilds derived search data using PostgreSQL. **Download current knowledge** regenerates the reviewable knowledge snapshot from the current profile, approved facts and active sources.

## Enable AI in a Manual workspace

For the optional write-only credential form, create a restricted local directory outside the checkout and evidence paths. Set `HIRE_STEWARD_PROVIDER_VAULT_DIR` to that directory and supply a Fernet key as `HIRE_STEWARD_PROVIDER_VAULT_KEY` to the launcher process from your private credential store. Retain the key for future restarts. The existing environment-key and private configuration file paths remain available in their documented workspace launcher.

Add `-EnableAiConfiguration` to the Manual command. In **Advanced Tools → AI & Usage → Configure AI providers**, choose a provider and save its key or local endpoint and installed tag. **Check connection** reads model metadata without inference. **Test saved Ollama model** sends a fixed generic prompt only to the configured cloud-disabled loopback daemon. Select **Ollama (Local evidence selection)** in **Settings & Policy** to use the model for manual drafts and campaign preparation.

For native evidence retrieval, set `$env:HIRE_STEWARD_LOCAL_NATIVE_TOOLS='true'` in that terminal before running the Manual command with `-EnableAiConfiguration`. Select an installed tool-capable model such as `qwen3:1.7b`. After **Generate Tailored Draft**, the workbench reports when Ollama searched verified evidence and ranked requirements. Review the actual résumé and cover letter. If drafting reports insufficient evidence, verify relevant source-backed facts or turn off Ollama in Settings for deterministic preparation. A successful fixed-prompt connection test demonstrates local inference. Generate a draft to exercise native tools.

The hosted option additionally requires `HIRE_STEWARD_ENABLE_HOSTED_DRAFTS=true`, a configured provider and an approved cap in Settings. In **Manual Tools**, choose the ranking provider and review the exact estimate before authorizing a single public-keyword request. Private evidence stays local. The campaign does not run paid inference in the background.

Set `HIRE_STEWARD_ENABLE_HOSTED_NATIVE_TOOLS=true` as well to use the hosted native contract. The confirmation shows one spending ceiling for up to three requests. Hosted tools receive only the vocabulary-filtered public posting, and lookup uses the existing verified source observation. If usage is missing after a request, the budget retains the unresolved reservation.

## Standing Lever delivery and saved employer questions

Standing delivery needs an employer-approved global Lever Postings API key, exact site, and authorized requisition/form contract. Set `HIRE_STEWARD_LEVER_SUBMISSION_SITE`, `HIRE_STEWARD_LEVER_SUBMISSION_KEY`, and `HIRE_STEWARD_LEVER_SUBMISSION_POSTINGS` in the private launch environment and add `-EnableStandingLever` to the Manual command. The postings setting uses comma-separated `provider-posting-id:current-snapshot-sha256` entries. Obtain the exact fingerprint from the verified posting details after checking its actual form with the employer's administrator. The permitted form supports name, email, résumé PDF and cover-letter comments. Custom questions and legal declarations go through candidate handoff. [Lever API form requirements](https://github.com/Lever/postings-api)

Under **Settings & Policy → Standing authorization for Lever**, enter the approved site, fit threshold, daily cap and duration. Review the disclosures and confirm enrollment. Enable the exact employer board and start the campaign. Review and approve each frozen packet. For an in-scope packet, that approval queues the already-authorized delivery. Check **My Job Agent** and **Applications** for the resulting receipt, blocked state or unresolved delivery. Use **Pause authorization**, **Revoke authorization**, or **Stop Autopilot** to fence pending work. Inspect the provider before taking another action after an ambiguous receipt.

For a permitted Greenhouse posting, choose **Load employer questions** in Preparation. Save an ordinary text answer or select an offered choice locally for that posting. Review consent, sensitive questions, attachments and unsupported fields on the official site. Reopening the same posting restores the checkpoint. After thirty minutes, load the current form again. A different posting snapshot, option schema or consent metadata invalidates old answers. The **Answer Bank** remains a separate explicit reuse decision. This Greenhouse path prepares user-controlled handoff.

When an approved campaign packet has a verified application email, validate it in **My Job Agent** and open **Handoff**. The workbench shows the published recipient and indicates when a Gmail connection is needed. If you have an approved Gmail account and exact draft authorization, connect it through **Delivery connections** and review the mailbox and packet before creating the draft. [Gmail setup](../gmail-connection.md)

## Stop and restart

Use **Stop Autopilot** to disable pending campaign work before closing. Use **Ctrl+C** in the launcher terminal to stop the workbench and its dedicated cluster. Restart with the same mode and workspace name to recover the profile. Uncertain attempts require reconciliation after restart. A separate owner approval is required for installed Fieldwork migration, credential rotation or production use.
