# Live verification authorizations

Each request below is independent and single-use. Development and synthetic verification run without these grants. Keep exact employer and Gmail destination details in the local operator configuration. Credentials stay on the owner's machine.

## Stage 4 prerequisites

For browser acceptance, record the exact HTTPS form and submission URLs, provider, organization and posting ID, named sandbox owner, applicable terms or written automation permission, form version, all material disclosures, exact recipient or no-notification setting, allowed synthetic values and PDFs, and expected receipt verification. Review the scoped adapter against that contract before enabling external egress. Obtain a separate one-use grant for one POST and zero retries. A lost or ambiguous receipt requires read-only reconciliation on an independently authorized channel. Changing the destination, payload or field contract requires a new grant. Keep Gmail OAuth consent and its single destination-specific test send separate. The previous Groq grant is consumed.

### Requests to activate after prerequisites are confirmed

- **Employer submission.** “I authorize one synthetic application for **[provider, organization, sandbox tenant and posting ID]**, under written permission from **[sandbox owner and permission reference]**. Use **[channel, exact HTTPS form URL and inspected contract version]** and submit to **[exact HTTPS POST URL]** during **[time window]**. Use **[synthetic applicant name, controlled email and exact allowed field values]**. I approve **[packet SHA-256, resume PDF SHA-256, cover-letter PDF SHA-256, notification recipients or suppression, and test-record retention]**. Require **[receipt contract and identity checks]**. If the response is inconclusive, I authorize **[exact read-only reconciliation method]**. The limit is one POST and zero retries. Stop for a changed posting, form, destination, packet or permission, an unexpected disclosure or recipient, an authentication challenge, or evidence of a previous attempt.” Supply written permission for the exact channel before requesting the one-use grant. [Controlled test plan](STAGE_4_READINESS.md#one-controlled-application).
- **Gmail.** First approve only desktop OAuth consent for the exact dedicated Google account and local project using `gmail.send`. Separately approve one send from that account to **[exact controlled recipient]** with **[subject, body hash, attachment hash, time window]**. No CC, BCC, additional scope or retry. Capture the Gmail message ID and let the operator verify inbox receipt. Use the exact synthetic message in section 3 once its recipient and hashes are supplied.
- **Hosted AI.** As a new and independent proposal, authorize one synthetic-only request to `https://api.openai.com/v1/chat/completions` with `gpt-5.4-mini-2026-03-17`, the isolated evaluation adapter's strict schema, `store=false`, at most 2,000 input and 512 output tokens, an absolute USD 0.01 cap, and zero retries or failover. Use a dedicated operator-provided project credential only after the exact prompt, project privacy controls, current access and current prices are confirmed. Abort before transmission unless the preflight can enforce the ceiling. No candidate, employer or owner data. Record response shape, usage and settled cost without retaining the credential. This proposal leaves the Groq grant spent and hosted inference in Fieldwork disabled. Provider abuse-monitoring retention may still apply when `store=false`. [Model and rate reference](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [Provider data controls](https://developers.openai.com/api/docs/guides/your-data).


## 1. One Groq inference request

**Consumed on December 5.** One request returned HTTP 200 and valid structured output. The isolated ledger settled USD 0.000055 from the provider-reported usage. A further request needs a fresh authorization. [Executed evidence](EVIDENCE.md#december-5-authorized-groq-inference).

Approve one request to Groq's Chat Completions endpoint using `openai/gpt-oss-20b`, with a maximum total spend of **USD 0.01**, a 512-token completion cap and zero retries. Use the existing strict ranking response schema and the synthetic user input below with the normal public-ranking system instruction.

```json
{"role_keywords":["backend","engineer"],"requirements":[{"index":0,"category":"required","keywords":["python","sql"]},{"index":1,"category":"preferred","keywords":["redis"]}]}
```

Expect a strict JSON object containing each index once. Record the model, response-shape validation, timing and settled usage. Verify the published rates and the local pre-dispatch reservation immediately before the request. The approved payload contains only synthetic requirement vocabulary. Abort before dispatch if the request would exceed the ceiling or if the synthetic boundary cannot be enforced. [Model and price reference](https://console.groq.com/docs/model/openai/gpt-oss-20b).

## 2. One controlled employer application

Provide the exact HTTPS URL of a test posting controlled by an employer or authorized ATS sandbox. Confirm who authorized one test application there and whether the candidate-facing form or official employer API is permitted. Specify the exact accepted fields and whether the ATS may generate a recruiter notification.

Record the approved provider, board or site, posting ID, exact form URL, field list, and the receipt that counts as confirmation. Allow one submission only. A hosted form remains candidate-operated until that exact site permits a tested adapter. The offline browser rehearsal sends only to a synthetic recipient inside Chromium.

The candidate reviews and approves the frozen synthetic packet. The proposed disclosure is the applicant name **Hire-Steward Test Candidate**, an approved test inbox supplied by the operator, a synthetic PDF resume and a synthetic cover letter. Any additional mandatory question or consent needs a revised preview and approval. One real submission can create an applicant record and trigger notifications. Capture the permitted confirmation reference and record it in the isolated tracker. If the outcome is uncertain, hold the claim for reconciliation. The current Ashby and global Lever hosted-form paths use the candidate's browser without an employer API key. [Controlled form handoff](../ashby-candidate-handoff.md).

## 3. One Gmail OAuth connection and test delivery

Provide the exact recipient email address for an inbox you control, and identify the Google test account to connect. Approve Google's desktop OAuth consent for `gmail.send` and one message to that address. The connection uses your locally configured test OAuth client. Use a controlled synthetic posting that explicitly lists the approved inbox as its application channel. Confirm the exact message and attachment preview before dispatch.

Use the synthetic posting title **Hire-Steward controlled delivery test**. The application path then generates the subject **Application for Hire-Steward controlled delivery test**. The packet and attachment contain only synthetic text. No CC, BCC, forwarding, mailbox-reading scope, or automatic retry. Confirm arrival in the designated inbox and preserve the Gmail message ID locally. Gmail acceptance establishes email delivery evidence separately from any employer application result. [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Gmail runbook](../gmail-connection.md).

Approve the exact sender, recipient, subject and attachment preview for a single call to `https://gmail.googleapis.com/gmail/v1/users/me/messages/send` after the approved Google OAuth connection. The connection and sending permissions remain separate.

The employer posting and Gmail recipient have not been supplied for these requests. Record their exact approved values before running the corresponding tests.
