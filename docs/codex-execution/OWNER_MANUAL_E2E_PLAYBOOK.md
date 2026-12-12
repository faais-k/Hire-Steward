# Hire-Steward owner manual E2E playbook

Use the isolated final-product checkout for both modes. The launcher creates a separate PostgreSQL cluster for each named profile inside `%LOCALAPPDATA%\HireStewardManualE2E`. It creates dedicated evidence and Chroma paths, uses PostgreSQL task polling and binds to loopback. Installed Fieldwork has its own data and launcher.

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

```powershell
./start-manual-e2e.ps1 -Mode Manual -Workspace owner-pilot
```

This starts empty. To enable discovery, restart with one or more `-Board` values in `provider/board-slug` form. Use exact employer boards whose public-read operation you have approved. The supported providers are Greenhouse, Lever and Ashby. Board flags grant no write operation.

| Action | Expected evidence and recovery |
| --- | --- |
| Open **Candidate Profile**, **Evidence Library** and **Answer Bank** | Add the owner-approved profile and supporting documents. Review source snippets before verifying facts. Grant reuse separately for any saved answer. |
| Open **Source Registry**, choose a supported provider and configure the exact board | Record the reviewed terms reference and enable read-only discovery. Add the board and choose **Sync**. The board shows its latest observation or a safe error for missing permission, quotas or a paused connector. |
| Open **Opportunities** | Select an observed posting and inspect its original source, last observation, requirements and match explanation. For unsupported sources use **Add Job** and enter the job's own link or text. The workbench keeps candidate-supplied information unverified. |
| Use **Autopilot** for safe scan and preparation, or open **Preparation** from the opportunity | Review missing facts and compensation, edit the materials, and use **Record Packet Review** and **Approve Reviewed Packet** when the packet qualifies. Unknown facts require review. |
| Choose **Open manual handoff** for an approved packet | Inspect the exact destination and question answers and download the reviewed PDFs. Unsupported sites remain a human-controlled process. Open the official posting, answer material questions and decide whether to apply personally. |
| Open **Pipeline** and record the actual status | A candidate attestation is distinct from an ATS receipt. Keep an uncertain delivery pending while you check the destination. |
| Open **Settings & Policy → Delivery connections** | Gmail and Lever show their authorization state. The manual launcher keeps credentialed deliveries off. A separately authorized workspace can follow the private OAuth and exact-recipient instructions. Lever requires an employer-issued key for the precise board and posting. [Private Gmail configuration](../gmail-connection.md) · [Operations runbook](../operations-deployment.md). |

## Stop and restart

Use **Stop Autopilot** to disable pending campaign work before closing. Use **Ctrl+C** in the launcher terminal to stop the workbench and its dedicated cluster. Restart with the same mode and workspace name to recover the profile. Uncertain attempts require reconciliation after restart. A separate owner approval is required for installed Fieldwork migration, credential rotation or production use.
