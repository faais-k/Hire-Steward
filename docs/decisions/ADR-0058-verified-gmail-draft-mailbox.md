# ADR-0058 · Verify the Gmail draft mailbox and reviewed content

**Status** · Accepted

A Google draft grant must belong to the mailbox configured for the workspace. The Desktop OAuth client requests `gmail.compose` for draft operations and `openid email` for verification of that mailbox at Google's userinfo endpoint. A different or unverified email fails before tokens are stored. Old draft grants need a new consent flow. The existing encrypted token store and grant-specific delivery fence remain in use.

The candidate reviews the verified mailbox, the published application recipient, the exact message, and both document hashes. The review digest covers the active grant and released content. Reconnection requires a new review. A readback fetches only the saved draft ID in raw format and compares the recipient, subject, text, and attachment fingerprints. Only the comparison outcome is stored. A changed, missing, or ambiguous draft retains the existing duplicate hold and requires candidate reconciliation. The draft path leaves sending to the candidate in Gmail.
