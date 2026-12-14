import type { CandidateProfile } from '../types';

export function CandidateSetup({ profile, verifiedFacts, onNavigate }: {
  profile: CandidateProfile | undefined;
  verifiedFacts: number;
  onNavigate: (view: string) => void;
}) {
  const hasName = Boolean((profile?.name ?? profile?.full_name)?.trim());
  const hasEmail = Boolean((profile?.contact_info?.email ?? profile?.contact_email)?.trim());
  const hasLocation = Boolean((profile?.contact_info?.location ?? profile?.location)?.trim());
  return <section className="section-card candidate-setup" aria-labelledby="candidate-setup-heading">
    <h2 id="candidate-setup-heading">Get ready to apply</h2>
    <p>Find jobs at any time. Add the details you want Hire-Steward to use before reviewing an application.</p>
    <ol className="onboarding-steps">
      <li><div><strong>Candidate details</strong><span>{hasName && hasEmail
        ? 'Name and email saved' : 'Add a name and contact email for application materials'}</span></div>
        <button type="button" className="btn-secondary" onClick={() => onNavigate('profile')}>Edit my profile</button></li>
      <li><div><strong>Résumé and evidence</strong><span>{verifiedFacts
        ? verifiedFacts + ' verified candidate facts' : 'Upload a PDF, DOCX or supported LaTeX source. Review and verify facts individually.'}</span></div>
        <button type="button" className="btn-secondary" onClick={() => onNavigate('evidence')}>Upload or review résumé</button></li>
      <li><div><strong>Job preferences</strong><span>{hasLocation
        ? 'Review your role, workplace and salary preferences' : 'Set target roles and locations. Availability and links are optional.'}</span></div>
        <button type="button" className="btn-secondary" onClick={() => onNavigate('settings')}>Set job preferences</button></li>
    </ol>
    <p>Answer work authorization and other legal questions yourself when an employer asks.</p>
    <button type="button" className="btn-primary" onClick={() => onNavigate('opportunities')}>Find My Jobs</button>
  </section>;
}
