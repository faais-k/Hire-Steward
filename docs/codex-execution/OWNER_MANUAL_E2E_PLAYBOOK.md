# Hire-Steward owner manual E2E playbook

Use the `codex/real-world-hire-steward-completion` checkout for both modes. The launcher creates a separate PostgreSQL cluster for each named profile inside `%LOCALAPPDATA%\HireStewardManualE2E`. It creates dedicated evidence and Chroma paths, uses PostgreSQL task polling and binds to loopback. Installed Fieldwork has its own data and launcher.

## Start and diagnose

Install Python 3.12, uv, Node.js and a supported native PostgreSQL distribution. Install Google Chrome for the managed Controlled form. Point `-PostgresBin` to the PostgreSQL `bin` folder if the installation path is custom. Redis and Docker are optional for these manual profiles.

From the isolated checkout, run:

```powershell
./start-manual-e2e.ps1 -Mode Controlled -Workspace owner-demo -Setup
```

Setup installs existing locked dependencies, builds the workbench and packages the unpacked extension in `extension/dist`. Omit `-Setup` on subsequent starts. Use `-CheckOnly` separately for the prerequisite and port check. Controlled opens [the synthetic workbench](http://127.0.0.1:8796/) and prints the synthetic employer receipt counter URL. Manual opens [the candidate workbench](http://127.0.0.1:8797/).

Open **System Health**. Expect a ready database, an active worker and an active scheduler. Review the launcher terminal and the named profile's `postgres-tools.log` and `postgres.log` if readiness fails. Leave those logs in the profile. A port conflict requires closing the other instance of that mode. Keep unidentified processes and database paths intact. Entering another workspace name creates separate empty storage.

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

## Mode B · Owner-approved public boards and candidate handoff

Start the real-candidate profile from the linked checkout. Use a fresh profile name for personal data.

```powershell
Set-Location -LiteralPath (Join-Path $env:USERPROFILE '.codex\worktrees\final-product-build\Autonomous-Job-Search-Agent')
./start-manual-e2e.ps1 -Mode Manual -Workspace owner-candidate -Setup
```

Open [the candidate workbench](http://127.0.0.1:8797/) and check the **Candidate workspace** label. Omit `-Setup` after the first build. Prefer the same name on restart to keep the named database and evidence.

| Action | Expected evidence and recovery |
| --- | --- |
| In **Home**, choose **Edit my profile**, **Upload or review résumé** and **Set job preferences** | Save the candidate's own contact details and import a PDF or DOCX. Check each proposed fact against its source passage before verification. Record legal answers yourself and grant reuse only after review. Home shows saved identity and verified facts. |
| Choose **Find My Jobs**, then select an employer under **Public employer boards** | Read the employer and provider references. Approve periodic public reads and click **Enable and find jobs**. Results are real observations. Revoke an employer board from **Advanced Tools → Source Registry**. Its future reads stop. |
| Choose **Paste job link** | Enter a hosted Greenhouse, Lever or Ashby posting under an enabled, permitted board. The current posting opens with its match. For an unsupported or unavailable link, choose **Paste job description**. Candidate-supplied details remain unverified. |
| Select an opportunity and open **Match Assessment** and **Requirements & Facts** | Check compatibility, coverage, confidence and open questions. The **Full Job Description** tab shows the source text. Use the search and sort controls to compare results. Open the verified official application from its exact active posting. |
| Choose **Prepare application** and **Generate Tailored Draft** | Edit the grounded résumé and cover letter. Verify claims and sensitive answers. **Save to Pipeline Plan** freezes them. **Record Packet Review** records review so you can download PDF or Word versions. Pay shown on a public listing may still need trusted proof. An approval block keeps in-app delivery disabled. |
| In **Preparation**, choose **Draft Recruiter Message** | Review the draft subject and message. The workbench shows an explicit published application address only when the current official posting supplies one. Use **Copy Message** to transfer the text yourself. Check the recipient and attachments in your mail client. |
| Use **Open official application** in Find Jobs for personal completion | Review the employer's official form, pick the reviewed files and answer the remaining questions yourself. The local extension is for Controlled form rehearsal. The real workspace does not fill or submit hosted forms automatically. |
| In **Applications**, choose **Prep → Open saved packet** | The saved local packet opens after a reload or restart. Generate a fresh draft when you need to edit it. Apply only after reviewing the current posting and requirements. |
| In **Applications**, open **Handoff → Record a Past Submission** after completing a submission yourself | Record the actual date and notes. The tracking history stores candidate attestation. For an uncertain automated attempt, inspect the delivery state and use the corresponding reconciliation control. |
| In **My Job Agent**, enable local Autopilot and select a scan or schedule | Review progress and address policy flags. **Stop Autopilot** disables pending campaign work. Enable it again only when you want a fresh campaign revision. |
| In **Settings & Policy → Delivery connections**, review Gmail and Lever | This launcher keeps credentialed sends off. The existing Gmail OAuth flow is configured in a separately authorized workspace. Lever needs an employer-issued key for the exact posting scope. [Private Gmail configuration](../gmail-connection.md) · [Operations runbook](../operations-deployment.md). |

Featured boards are preconfigured as options. For another employer, add an explicit reviewed board allowlist entry such as `-Board 'lever/your-employer-board'` when starting the workspace. In **Advanced Tools → Source Registry**, enable the source with its reviewed terms, add the exact subscription and choose **Sync**. Confirm the posting provenance before moving to Preparation.

## Stop and restart

Use **Stop Autopilot** to disable pending campaign work before closing. Use **Ctrl+C** in the launcher terminal to stop the workbench and its dedicated cluster. Restart with the same mode and workspace name to recover the profile. Uncertain attempts require reconciliation after restart. A separate owner approval is required for installed Fieldwork migration, credential rotation or production use.
