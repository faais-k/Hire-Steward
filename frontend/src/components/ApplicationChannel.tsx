import type { ApplicationRoute } from '../types';

const labels: Record<ApplicationRoute['channel'], string> = {
  MANAGED_BROWSER: 'Managed browser',
  CHROME_ASSISTED: 'Chrome-assisted application',
  GMAIL_DRAFT: 'Gmail draft',
  AUTHORIZED_ATS_API: 'Authorized employer API',
  MANUAL_HANDOFF: 'Apply on the official site',
  UNSUPPORTED: 'Application channel unavailable',
};

const descriptions: Record<string, string> = {
  CONTROLLED_FORM_REVIEW_REQUIRED: 'Inspect the controlled test form before rehearsal.',
  EXACT_FORM_REVIEW_REQUIRED: 'Inspect the current form and approve the exact submission.',
  CANDIDATE_TAB_REVIEW_REQUIRED: 'Review and fill the current tab yourself. Finish attachments and submit on the employer site.',
  PUBLISHED_APPLICATION_ADDRESS: 'Review the recipient and attachments, then open the draft in Gmail to send personally.',
  GMAIL_CONNECTION_REQUIRED: 'The posting publishes an application address. Connect Gmail to create a reviewed hosted draft.',
  EMPLOYER_CONTRACT_REVIEW_REQUIRED: 'Review the exact requisition and application packet before any employer API action.',
  OFFICIAL_FORM_REQUIRES_CANDIDATE: 'Complete the employer form personally with the reviewed materials.',
  DELIVERY_RECONCILIATION_REQUIRED: 'Check the existing delivery outcome before taking another action.',
  APPLICATION_DESTINATION_UNAVAILABLE: 'Open the posting details to verify its application instructions.',
};

export function ApplicationChannel({ route }: { route: ApplicationRoute }) {
  return <p><strong>{labels[route.channel]}</strong> · {descriptions[route.reason] ?? 'Review the current application requirements.'}</p>;
}
