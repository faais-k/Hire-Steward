# Gmail connection

Hire-Steward can connect to Gmail and send a single explicitly confirmed application email for an eligible reviewed packet. The Google OAuth grant uses send-only scope. Real Google and employer delivery still require an authorized test account and recipient.

Create a Google OAuth client of type **Desktop app** and enable the Gmail API for that project. Configure the allowed Google account for the consent screen. Set these values in the operator process before starting Hire-Steward.

| Variable | Value |
| --- | --- |
| `HIRE_STEWARD_GMAIL_CLIENT_ID` | Desktop OAuth client ID |
| `HIRE_STEWARD_GMAIL_CLIENT_SECRET` | Desktop OAuth client secret |
| `HIRE_STEWARD_GMAIL_TOKEN_KEY` | Fernet key generated and retained by the operator |
| `HIRE_STEWARD_GMAIL_TOKEN_DIR` | Existing absolute local directory outside the checkout, evidence store, and ordinary backup paths |

Restrict the directory to the operating account. On Windows use a private local NTFS directory with an access control list restricted to that account. On Unix use mode 0700. Use one Hire-Steward process per Gmail token directory and retain the encryption key separately from the encrypted file. If the key is lost, revoke the grant in the Google account before reconnecting.

In **Autopilot → Gmail connection**, select **Prepare Google sign-in** and then **Open Google consent**. Use an authorized account, then select **Refresh Gmail status**. The callback listens on a temporary `127.0.0.1` port and accepts a single matching state for five minutes. It exchanges the authorization code with PKCE and accepts only the documented Gmail send scope. The same-origin API provides `POST /api/v1/integrations/gmail/connect` and `GET /api/v1/integrations/gmail/status`. Status omits all credentials and account content.

Use `POST /api/v1/integrations/gmail/revoke` to revoke the OAuth grant. If Google or the local store cannot confirm revocation, the connection reports `revocation_pending`. Retry the revoke action once the service is available. The connection reports expired access credentials separately. Revoke and reconnect when the connection expires.

## Gmail draft handoff

Enable Gmail API for a separate Google Desktop OAuth client and add the intended account as a test user when required. Keep its OAuth project separate from the send integration so revocation and scope review stay independent.

| Variable | Value |
| --- | --- |
| `HIRE_STEWARD_GMAIL_DRAFT_CLIENT_ID` | Separate Desktop OAuth client ID |
| `HIRE_STEWARD_GMAIL_DRAFT_CLIENT_SECRET` | That client's secret |
| `HIRE_STEWARD_GMAIL_DRAFT_TOKEN_KEY` | Fernet key retained in the private launch environment |
| `HIRE_STEWARD_GMAIL_DRAFT_TOKEN_DIR` | Existing absolute private directory outside the checkout and evidence store |
| `HIRE_STEWARD_GMAIL_DRAFT_MAILBOX` | Exact approved Google mailbox for this workspace |

Launch Manual mode with `-EnableGmailDrafts`. In **Settings & Policy → Delivery connections → Gmail draft handoff**, prepare sign-in, open the Google consent page, and refresh connection status. The Desktop client uses PKCE and a loopback callback. Google verifies the mailbox through OpenID Connect `openid email`, and the workbench rejects other accounts and stores the verified address with its encrypted draft grant. Reconnect legacy draft grants to verify the mailbox. Google’s `gmail.compose` grant covers draft creation and readback and also allows sending at the provider level. The draft integration exposes create, exact-ID readback, and revocation. [Google Desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app) · [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) · [Gmail scope reference](https://developers.google.com/workspace/gmail/api/auth/scopes).

In the reviewed and approved packet's Handoff, enter the exact recipient published for applications on the current official posting. Review the verified mailbox, recipient, subject, letter and two attachment hashes. The draft approval is bound to the current mailbox grant. Check the disclosure box and choose **Create Gmail draft**. The application remains **Needs Action**. **Open Gmail Drafts** opens Gmail's Drafts folder. Switch to the displayed account in Gmail if you use several accounts. Review and send manually, then record the actual outcome in **Applications**.

**Check draft in Gmail** reads just the known ID and compares the recipient, subject, text and both DOCX attachments with the reviewed message. Only the comparison result is saved. A changed draft requires candidate inspection. A missing draft could have been deleted or sent. Check Gmail Sent and use candidate confirmation when appropriate. The compose grant cannot search Sent through the Gmail messages-list API. The application keeps the hold after a lost response and does not make a second draft automatically. [Draft readback](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.drafts/get) · [Draft lifecycle](https://developers.google.com/workspace/gmail/api/guides/drafts) · [Messages list authorization](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list).

Hire-Steward saves the last successful check request's outcome with the delivery attempt so it remains visible after reload. Google may reject an expired refresh grant. When Settings shows **Reconnect the draft account**, start a fresh consent flow. Requests with unusable credentials stop before reserving a new draft attempt. Existing draft IDs and their duplicate holds remain tied to their original connection.

To switch verified mailboxes, revoke the existing draft grant in **Delivery connections** first. If the configured mailbox has already changed, Settings identifies the previous mailbox and offers revocation before another consent flow. Hire-Steward retains the old grant until you explicitly revoke it.

For a single owner, Google documents Personal mode, which limits access to the creator's account. In an External project in Testing, add the approved mailbox as a test user and expect Gmail refresh tokens to expire after seven days. Public distribution with restricted Gmail scopes has separate verification requirements. Google can require a security assessment for restricted data handled on a server. [Personal-use and testing exceptions](https://support.google.com/cloud/answer/13464323?hl=en) · [Refresh token expiration](https://developers.google.com/identity/protocols/oauth2#expiration) · [Gmail scope requirements](https://developers.google.com/workspace/gmail/api/auth/scopes).

## Confirmed application email

Launch with `-EnableGmailSend` and set `HIRE_STEWARD_GMAIL_RECIPIENTS` to an exact comma-separated list of operator-approved addresses in the private launcher shell. Set `HIRE_STEWARD_GMAIL_DAILY_CAP` to a whole number from 1 to 20 if the default of 5 is unsuitable. Omit `-EnableGmailSend` during verification, restore, or ordinary operation that does not require external mail.

Connect a dedicated account. The app refreshes an expired or nearly expired access token before sending. The current authorized employer board must support a recent server-observed posting that explicitly instructs candidates to apply to the selected email address. Instructions to use a website or uncertainty about the email channel leave the manual handoff workflow available.

In an approved packet’s **Manual Application Handoff**, use **Review application email** for the verified address. Inspect the exact recipient, subject, reviewed cover-letter body and resume attachment. **Confirm and send application email** authorizes one dispatch. The database retains one record per posting and counts the attempt toward the daily cap. Gmail acceptance gives the provider message ID. Record employer confirmation separately.

If a response times out or a process stops across dispatch, the delivery view reports an uncertain outcome and keeps the record. Use **Refresh email delivery** and check Gmail Sent. The app does not resend the posting. If a previous workspace backup is restored, review Gmail Sent against the restored delivery ledger before enabling sending again. The narrow OAuth scope does not let the app search the inbox or Sent folder. Unsolicited recruiter outreach remains draft-only.
