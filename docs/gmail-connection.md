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

## Confirmed application email

Launch with `-EnableGmailSend` and set `HIRE_STEWARD_GMAIL_RECIPIENTS` to an exact comma-separated list of operator-approved addresses in the private launcher shell. Set `HIRE_STEWARD_GMAIL_DAILY_CAP` to a whole number from 1 to 20 if the default of 5 is unsuitable. Omit `-EnableGmailSend` during verification, restore, or ordinary operation that does not require external mail.

Connect a dedicated account. The app refreshes an expired or nearly expired access token before sending. The current authorized employer board must support a recent server-observed posting that explicitly instructs candidates to apply to the selected email address. Instructions to use a website or uncertainty about the email channel leave the manual handoff workflow available.

In an approved packet’s **Manual Application Handoff**, use **Review application email** for the verified address. Inspect the exact recipient, subject, reviewed cover-letter body and resume attachment. **Confirm and send application email** authorizes one dispatch. The database retains one record per posting and counts the attempt toward the daily cap. Gmail acceptance gives the provider message ID. Record employer confirmation separately.

If a response times out or a process stops across dispatch, the delivery view reports an uncertain outcome and keeps the record. Use **Refresh email delivery** and check Gmail Sent. The app does not resend the posting. If a previous workspace backup is restored, review Gmail Sent against the restored delivery ledger before enabling sending again. The narrow OAuth scope does not let the app search the inbox or Sent folder. Unsolicited recruiter outreach remains draft-only.
