import type { DeliveryHistory as History } from '../types';

const channels = { LEVER: 'Lever', GMAIL: 'Gmail', GMAIL_DRAFT: 'Gmail draft', BROWSER: 'Browser', MANUAL: 'Manual', SIMULATION: 'Simulation' };
const states = {
  RESERVED: 'Reserved for delivery',
  WRITE_INTENT: 'Delivery in progress',
  CONFIRMATION_UNKNOWN: 'Confirmation unknown. Check the existing attempt before taking another action.',
  TRANSPORT_ACCEPTED: 'Email service accepted the message. Employer confirmation is pending.',
  CONFIRMED: 'Provider confirmed delivery.',
  DRAFT_READY: 'Needs Action · Review and send the draft in Gmail.',
  DRAFT_OUTCOME_UNKNOWN: 'Draft creation needs review. Check Gmail Drafts first.',
  ATTESTED: 'Candidate recorded submission.',
  PROVEN_NOT_SENT: 'Delivery did not occur.',
  SIMULATED: 'Simulation completed without delivery.',
};

export function DeliveryHistory({ delivery }: { delivery: History }) {
  return (
    <section aria-label="Delivery history" className="section-card">
      <h4>Delivery history</h4>
      {delivery.related_hold && <p role="status">A related posting already has a delivery record. Review that record before continuing.</p>}
      {delivery.attempts.length === 0 ? <p className="state-desc">No delivery attempts recorded.</p> : (
        <ul>{delivery.attempts.map(attempt => (
          <li key={attempt.id}>
            <strong>{channels[attempt.channel]}</strong>{' '}
            <span>{states[attempt.state]}</span>{' '}
            {attempt.channel === 'GMAIL_DRAFT' && ['DRAFT_READY', 'DRAFT_OUTCOME_UNKNOWN'].includes(attempt.state) &&
              <a href="https://mail.google.com/mail/u/0/#drafts" target="_blank" rel="noreferrer">Open Gmail Drafts</a>}{' '}
            <time dateTime={attempt.created_at}>{new Date(attempt.created_at).toLocaleString()}</time>
            {attempt.proof_sha256 && <details><summary>Evidence hash</summary><code style={{ overflowWrap: 'anywhere' }}>{attempt.proof_sha256}</code></details>}
          </li>
        ))}</ul>
      )}
    </section>
  );
}
