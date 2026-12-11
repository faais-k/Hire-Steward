import type { ProviderOperation, SourceCapability } from '../types';

const operations: Record<ProviderOperation, string> = {
  DISCOVER_LIST: 'Public posting discovery', DISCOVER_HIRING_POST: 'Hiring-post discovery',
  CHECK_LIVENESS: 'Individual posting check', INSPECT_FORM: 'Hosted form inspection',
  READ_QUESTIONS: 'Application question preview', UPLOAD: 'External attachment upload',
  API_SUBMIT: 'Employer API submission', EXTENSION_SUBMIT: 'Extension submission',
  MANAGED_BROWSER_SUBMIT: 'Managed browser submission', EMAIL_SUBMIT: 'Email submission',
  LOOKUP_RECEIPT: 'Employer receipt lookup', HUMAN_ASSIST: 'Assisted form filling',
  MANUAL_HANDOFF: 'Manual application handoff', PLATFORM_NATIVE: 'Platform-owned automation',
};

const reasons: Record<string, string> = {
  POSTING_NOT_ACTIVE: 'This posting is no longer active.',
  RECENT_POSTING_OBSERVATION_REQUIRED: 'An exact, recently observed posting is required.',
  SOURCE_REVIEW_REQUIRED: 'Review the source terms before enabling this operation.',
  SOURCE_DISABLED: 'This source is disabled.',
  LIVE_DISCOVERY_DISABLED: 'Live discovery is switched off.',
  EXACT_BOARD_REQUIRED: 'Select an employer board to check permission.',
  BOARD_DISABLED: 'This employer board is disabled.',
  SOURCE_BOARD_NOT_ALLOWED: 'The operator has not allowed this employer board.',
  BOARD_REQUIRES_REVIEW: 'This board is paused after discovery failures.',
  SOURCE_OPERATION_NOT_ALLOWED: 'The recorded permission does not match this operation.',
  SOURCE_OPERATION_REVOKED: 'Permission was revoked for this operation.',
  SOURCE_OPERATION_EXPIRED: 'This operation’s permission has expired.',
  EMPLOYER_AUTHORITY_REQUIRED: 'Requires an employer credential and separate approval for the exact posting.',
  NO_SUBMISSION_CONNECTOR: 'There is no approved submission channel for this source.',
  NO_APPROVED_SOURCE_CONTRACT: 'There is no approved contract for this operation.',
  CANDIDATE_CONTROLS_FINAL_ACTION: 'The candidate completes the application.',
  APPROVED_PUBLIC_READ: 'Approved public read. No candidate information is sent.',
};

const tiers = {
  1: 'Verified API submission', 2: 'Permitted browser submission', 3: 'Candidate-assisted',
  4: 'Public read or manual handoff', 5: 'Unavailable for automation',
};

function OperationRows({ items }: { items: SourceCapability[] }) {
  return <ul>{items.map(item => (
    <li key={item.operation}>
      <strong>{operations[item.operation]}</strong>
      <p className="state-desc">{reasons[item.reason] ?? 'Check the current authorization before using this operation.'}</p>
      <small>{tiers[item.tier]}</small>
      {item.expires_at && <small>Review expires {new Date(item.expires_at).toLocaleDateString()}.</small>}
    </li>
  ))}</ul>;
}

export function SourceCapabilityList({ items }: { items: SourceCapability[] }) {
  const current = items.filter(item => item.reason !== 'NO_APPROVED_SOURCE_CONTRACT');
  const future = items.filter(item => item.reason === 'NO_APPROVED_SOURCE_CONTRACT');
  return (
    <div aria-label="Source and channel permissions">
      {current.length > 0 && <OperationRows items={current} />}
      {future.length > 0 && <details><summary>Other operations</summary><OperationRows items={future} /></details>}
    </div>
  );
}
