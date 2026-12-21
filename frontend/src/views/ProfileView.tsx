import React, { useState, useEffect } from 'react';
import { api } from '../api/client';
import type {
  CandidateProfile,
  CandidateExperience,
  CandidateEducation,
  CandidateProject,
  CandidateCertification,
} from '../types';

interface ProfileViewProps {
  onProfileUpdated: (pct: number, profile?: CandidateProfile) => void;
}

const textValue = (value: unknown) => typeof value === 'string' ? value : '';
const splitList = (value: string) => value.split(',').map((item) => item.trim()).filter(Boolean);

function profileFields(profile: CandidateProfile) {
  const contact = profile.contact_info ?? {};
  const skills = Array.isArray(profile.skills) ? profile.skills : [];
  const languages = contact.languages ?? profile.languages;
  const employment = profile.employment ?? profile.experiences;
  const education = profile.education ?? profile.educations;
  return {
    name: textValue(profile.name ?? profile.full_name),
    headline: textValue(profile.headline),
    summary: textValue(profile.summary),
    email: textValue(contact.email ?? profile.contact_email ?? profile.email),
    phone: textValue(contact.phone ?? profile.phone),
    location: textValue(contact.location ?? profile.location),
    linkedin_url: textValue(contact.linkedin ?? profile.linkedin_url),
    github_url: textValue(contact.github ?? profile.github_url),
    portfolio_url: textValue(contact.portfolio ?? profile.portfolio_url),
    skills: skills.map((item) => textValue(typeof item === 'string' ? item : item?.name)).filter(Boolean).join(', '),
    languages: Array.isArray(languages) ? languages.filter((item) => typeof item === 'string').join(', ') : '',
    employment: Array.isArray(employment) ? employment : [],
    education: Array.isArray(education) ? education : [],
    projects: Array.isArray(profile.projects) ? profile.projects : [],
    certifications: Array.isArray(profile.certifications) ? profile.certifications : [],
  };
}

type ProfileFields = ReturnType<typeof profileFields>;

export const ProfileView: React.FC<ProfileViewProps> = ({ onProfileUpdated }) => {
  const [draft, setDraft] = useState(() => profileFields({}));
  const [baseline, setBaseline] = useState(draft);
  const { name, headline, summary, email, phone, location, linkedin_url: linkedin, github_url: github,
    portfolio_url: portfolio, skills, languages, employment: experiences, education: educations, projects, certifications } = draft;

  function editField<K extends keyof ProfileFields>(key: K, value: ProfileFields[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  const [completenessPct, setCompletenessPct] = useState<number>(0);
  const [isSaving, setIsSaving] = useState(false);
  const [statusMessage, setStatusMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const [loadedProfile, setLoadedProfile] = useState<CandidateProfile | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const hasUnsavedChanges = draft !== baseline;

  useEffect(() => {
    if (!hasUnsavedChanges) return;
    const warnBeforeLeaving = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', warnBeforeLeaving);
    return () => window.removeEventListener('beforeunload', warnBeforeLeaving);
  }, [hasUnsavedChanges]);

  useEffect(() => {
    let active = true;
    setLoadError(false);
    api.getProfile().then((profile) => {
      if (!active) return;
      const fields = profileFields(profile);
      setDraft(fields);
      setBaseline(fields);
      const percentage = profile.completeness?.percentage ?? 0;
      setCompletenessPct(percentage);
      onProfileUpdated(percentage, profile);
      setLoadedProfile(profile);
    }).catch(() => {
      if (active) setLoadError(true);
    });
    return () => { active = false; };
  }, [onProfileUpdated, loadAttempt]);

  const handleAddExp = () => {
    editField('employment', [
      ...experiences,
      {
        company: '',
        role: '',
        location: '',
        start_date: '',
        end_date: '',
        description: '',
      },
    ]);
  };

  const handleUpdateExp = (index: number, field: keyof CandidateExperience, value: string) => {
    editField('employment', experiences.map((entry, i) => i === index ? { ...entry, [field]: value } : entry));
  };

  const handleRemoveExp = (index: number) => {
    editField('employment', experiences.filter((_, i) => i !== index));
  };

  const handleAddEdu = () => {
    editField('education', [
      ...educations,
      {
        institution: '',
        degree: '',
        field_of_study: '',
        start_year: '',
        end_year: '',
      },
    ]);
  };

  const handleUpdateEdu = (index: number, field: keyof CandidateEducation, value: string) => {
    editField('education', educations.map((entry, i) => i === index ? { ...entry, [field]: value } : entry));
  };

  const handleRemoveEdu = (index: number) => {
    editField('education', educations.filter((_, i) => i !== index));
  };

  const handleAddProj = () => {
    editField('projects', [
      ...projects,
      {
        title: '',
        role: '',
        url: '',
        description: '',
      },
    ]);
  };

  const handleUpdateProj = (index: number, field: keyof CandidateProject, value: string) => {
    editField('projects', projects.map((entry, i) => i === index ? { ...entry, [field]: value } : entry));
  };

  const handleRemoveProj = (index: number) => {
    editField('projects', projects.filter((_, i) => i !== index));
  };

  const handleAddCert = () => {
    editField('certifications', [
      ...certifications,
      {
        name: '',
        issuer: '',
        issue_date: '',
      },
    ]);
  };

  const handleUpdateCert = (index: number, field: keyof CandidateCertification, value: string) => {
    editField('certifications', certifications.map((entry, i) => i === index ? { ...entry, [field]: value } : entry));
  };

  const handleRemoveCert = (index: number) => {
    editField('certifications', certifications.filter((_, i) => i !== index));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loadedProfile || isSaving) return;
    setIsSaving(true);
    setStatusMessage(null);
    try {
      const changes: Partial<CandidateProfile> = {};
      for (const key of ['name', 'headline', 'summary', 'email', 'phone', 'location', 'linkedin_url', 'github_url', 'portfolio_url'] as const) {
        if (draft[key] !== baseline[key]) changes[key] = draft[key];
      }
      if (experiences !== baseline.employment) changes.employment = experiences;
      if (educations !== baseline.education) changes.education = educations;
      if (projects !== baseline.projects) changes.projects = projects;
      if (certifications !== baseline.certifications) changes.certifications = certifications;
      if (languages !== baseline.languages) changes.languages = splitList(languages);
      if (skills !== baseline.skills) {
        const existing = Array.isArray(loadedProfile.skills) ? loadedProfile.skills : [];
        changes.skills = splitList(skills).map((name) => {
          const match = existing.find((entry) => typeof entry === 'object' && entry?.name === name);
          return typeof match === 'object' && match !== null ? match : { name };
        });
      }
      const updated = await api.updateProfile(changes);
      setBaseline(draft);
      setLoadedProfile(updated);
      if (updated.completeness?.percentage !== undefined) {
        setCompletenessPct(updated.completeness.percentage);
        onProfileUpdated(updated.completeness.percentage, updated);
      }
      setStatusMessage({ type: 'success', text: 'Candidate profile saved.' });
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : 'Unknown error';
      const detail = errMsg.includes('PROFILE_DATE_RANGE_INVALID')
        ? 'Check that each end date is on or after its start date.'
        : errMsg.includes('INVALID_PROFILE_DATE')
          ? 'Use YYYY, YYYY-MM, or YYYY-MM-DD. An employment end date may be Present.'
          : errMsg.includes('INVALID_PROFILE_LINK')
            ? 'Use a full HTTP or HTTPS link without a username or password.'
            : errMsg;
      setStatusMessage({
        type: 'error',
        text: `Could not save your profile. ${detail} Your edits are still here.`,
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <main className="view-container" id="profile-view" tabIndex={-1}>
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Your profile</h2>
            <div className="state-desc">
              Keep your professional details current. Review supporting claims in the Evidence Library.
            </div>
          </div>
          <div className="profile-coverage">
            <span id="profile-completeness-badge">
              {completenessPct}% field coverage
            </span>
            <div className="completeness-bar" aria-hidden="true">
              <div
                className="completeness-fill"
                id="profile-completeness-fill"
                style={{ width: `${completenessPct}%` }}
              />
            </div>
            <small>Based on filled profile fields. Evidence is reviewed separately.</small>
          </div>
        </div>

        {statusMessage && (
          <div
            role={statusMessage.type === 'error' ? 'alert' : 'status'}
            id="profile-status-alert"
            className={`alert ${statusMessage.type === 'success' ? 'alert-info' : 'alert-danger'}`}
            style={{
              marginTop: '16px',
              padding: '12px 16px',
              borderRadius: '6px',
              border: statusMessage.type === 'success' ? '1px solid #86efac' : '1px solid #fca5a5',
              backgroundColor: statusMessage.type === 'success' ? '#f0fdf4' : '#fef2f2',
              color: statusMessage.type === 'success' ? '#166534' : '#991b1b',
              fontWeight: 500,
            }}
          >
            {statusMessage.text}
          </div>
        )}

        {loadError && <div role="alert" className="alert alert-danger">
          Could not load your profile. <button type="button" className="btn-secondary" onClick={() => setLoadAttempt((value) => value + 1)}>Retry</button>
        </div>}
        {!loadedProfile && !loadError && <p role="status">Loading profile…</p>}
        {loadedProfile && <form id="candidate-profile-form" onSubmit={handleSubmit}>
          <nav aria-label="Profile sections" className="desk-section-links">
            <a href="#profile-section-identity">Identity</a>
            <a href="#profile-section-contact">Contact</a>
            <a href="#profile-section-experience">Experience</a>
            <a href="#profile-section-education">Education</a>
            <a href="#profile-section-projects">Projects</a>
            <a href="#profile-section-certifications">Certifications</a>
            <a href="#profile-section-skills">Skills</a>
          </nav>
          <div className="form-section-title" id="profile-section-identity">Identity &amp; Summary</div>
          <div className="profile-field-grid">
            <div className="form-group" style={{ flex: 1 }}>
              <label htmlFor="prof-name" className="form-label">Full Name *</label>
              <input
                id="prof-name"
                className="form-input"
                value={name}
                onChange={(e) => editField('name', e.target.value)}
                placeholder="Jane Doe"
              />
            </div>
            <div className="form-group" style={{ flex: 2 }}>
              <label htmlFor="prof-headline" className="form-label">Professional Headline *</label>
              <input
                id="prof-headline"
                className="form-input"
                value={headline}
                onChange={(e) => editField('headline', e.target.value)}
                placeholder="Principal Software Architect &amp; Distributed Systems Lead"
              />
            </div>
          </div>

          <div className="form-group">
            <label htmlFor="prof-summary" className="form-label">Executive Summary</label>
            <textarea
              id="prof-summary"
              className="form-input form-textarea"
              rows={3}
              value={summary}
              onChange={(e) => editField('summary', e.target.value)}
              placeholder="Over 10 years of experience designing high-scale backends..."
            />
          </div>

          <div className="form-section-title" id="profile-section-contact">Contact &amp; Links</div>
          <div className="profile-field-grid">
            <div className="form-group">
              <label htmlFor="prof-email" className="form-label">Email</label>
              <input
                id="prof-email"
                type="email"
                className="form-input"
                value={email}
                onChange={(e) => editField('email', e.target.value)}
                placeholder="user@example.com"
              />
            </div>
            <div className="form-group">
              <label htmlFor="prof-phone" className="form-label">Phone</label>
              <input
                id="prof-phone"
                className="form-input"
                value={phone}
                onChange={(e) => editField('phone', e.target.value)}
                placeholder="+1-555-0100"
              />
            </div>
            <div className="form-group">
              <label htmlFor="prof-location" className="form-label">Location</label>
              <input
                id="prof-location"
                className="form-input"
                value={location}
                onChange={(e) => editField('location', e.target.value)}
                placeholder="San Francisco, CA / Remote"
              />
            </div>
          </div>

          <div className="profile-field-grid profile-field-grid-followup">
            <div className="form-group">
              <label htmlFor="prof-linkedin" className="form-label">LinkedIn URL</label>
              <input
                id="prof-linkedin"
                className="form-input"
                value={linkedin}
                onChange={(e) => editField('linkedin_url', e.target.value)}
                placeholder="https://linkedin.com/in/..."
              />
            </div>
            <div className="form-group">
              <label htmlFor="prof-github" className="form-label">GitHub URL</label>
              <input
                id="prof-github"
                className="form-input"
                value={github}
                onChange={(e) => editField('github_url', e.target.value)}
                placeholder="https://github.com/..."
              />
            </div>
            <div className="form-group">
              <label htmlFor="prof-portfolio" className="form-label">Portfolio URL</label>
              <input
                id="prof-portfolio"
                className="form-input"
                value={portfolio}
                onChange={(e) => editField('portfolio_url', e.target.value)}
                placeholder="https://portfolio.example.com"
              />
            </div>
          </div>

          {/* Employment History */}
          <div className="form-section-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '24px' }}>
            <div className="form-section-title" id="profile-section-experience" style={{ margin: 0 }}>Employment History</div>
            <button
              type="button"
              id="prof-add-exp-btn"
              className="btn-secondary"
              style={{ fontSize: '12px', padding: '4px 10px' }}
              onClick={handleAddExp}
            >
              + Add Experience
            </button>
          </div>
          <div id="prof-exp-container" className="prof-exp-list" style={{ marginTop: '10px' }}>
            {experiences.map((exp, idx) => (
              <div key={idx} className="prof-exp-item" style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px', marginBottom: '10px' }}>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-exp-company"
                    aria-label="Company"
                    placeholder="Company *"
                    value={textValue(exp?.company)}
                    onChange={(e) => handleUpdateExp(idx, 'company', e.target.value)}
                  />
                  <input
                    className="form-input prof-exp-role"
                    aria-label="Role"
                    placeholder="Role *"
                    value={textValue(exp?.role)}
                    onChange={(e) => handleUpdateExp(idx, 'role', e.target.value)}
                  />
                  <input
                    className="form-input prof-exp-loc"
                    aria-label="Location"
                    placeholder="Location"
                    value={textValue(exp?.location)}
                    onChange={(e) => handleUpdateExp(idx, 'location', e.target.value)}
                  />
                </div>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-exp-start"
                    aria-label="Start Date"
                    placeholder="Start Date (e.g. 2020-01)"
                    value={textValue(exp?.start_date)}
                    onChange={(e) => handleUpdateExp(idx, 'start_date', e.target.value)}
                  />
                  <input
                    className="form-input prof-exp-end"
                    aria-label="End Date"
                    placeholder="End Date (e.g. Present)"
                    value={textValue(exp?.end_date)}
                    onChange={(e) => handleUpdateExp(idx, 'end_date', e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ fontSize: '11px', padding: '4px 8px', color: '#b91c1c' }}
                    onClick={() => handleRemoveExp(idx)}
                    title="Remove experience"
                  >
                    Remove
                  </button>
                </div>
                <textarea
                  className="form-input form-textarea prof-exp-desc"
                  rows={2}
                  style={{ marginTop: '6px' }}
                  aria-label="Key achievements and technologies"
                    placeholder="Key achievements and technologies..."
                  value={textValue(exp?.description)}
                  onChange={(e) => handleUpdateExp(idx, 'description', e.target.value)}
                />
              </div>
            ))}
          </div>

          {/* Education */}
          <div className="form-section-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '20px' }}>
            <div className="form-section-title" id="profile-section-education" style={{ margin: 0 }}>Education</div>
            <button
              type="button"
              id="prof-add-edu-btn"
              className="btn-secondary"
              style={{ fontSize: '12px', padding: '4px 10px' }}
              onClick={handleAddEdu}
            >
              + Add Education
            </button>
          </div>
          <div id="prof-edu-container" className="prof-edu-list" style={{ marginTop: '10px' }}>
            {educations.map((edu, idx) => (
              <div key={idx} className="prof-edu-item" style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px', marginBottom: '10px' }}>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-edu-inst"
                    aria-label="Institution"
                    placeholder="Institution *"
                    value={textValue(edu?.institution)}
                    onChange={(e) => handleUpdateEdu(idx, 'institution', e.target.value)}
                  />
                  <input
                    className="form-input prof-edu-deg"
                    aria-label="Degree"
                    placeholder="Degree *"
                    value={textValue(edu?.degree)}
                    onChange={(e) => handleUpdateEdu(idx, 'degree', e.target.value)}
                  />
                  <input
                    className="form-input prof-edu-field"
                    aria-label="Field of Study"
                    placeholder="Field of Study"
                    value={textValue(edu?.field_of_study)}
                    onChange={(e) => handleUpdateEdu(idx, 'field_of_study', e.target.value)}
                  />
                </div>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-edu-start"
                    aria-label="Start Year"
                    placeholder="Start Year"
                    value={textValue(edu?.start_year)}
                    onChange={(e) => handleUpdateEdu(idx, 'start_year', e.target.value)}
                  />
                  <input
                    className="form-input prof-edu-end"
                    aria-label="End Year"
                    placeholder="End Year"
                    value={textValue(edu?.end_year)}
                    onChange={(e) => handleUpdateEdu(idx, 'end_year', e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ fontSize: '11px', padding: '4px 8px', color: '#b91c1c' }}
                    onClick={() => handleRemoveEdu(idx)}
                    title="Remove education"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Projects */}
          <div className="form-section-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '20px' }}>
            <div className="form-section-title" id="profile-section-projects" style={{ margin: 0 }}>Projects</div>
            <button
              type="button"
              id="prof-add-proj-btn"
              className="btn-secondary"
              style={{ fontSize: '12px', padding: '4px 10px' }}
              onClick={handleAddProj}
            >
              + Add Project
            </button>
          </div>
          <div id="prof-proj-container" className="prof-proj-list" style={{ marginTop: '10px' }}>
            {projects.map((proj, idx) => (
              <div key={idx} className="prof-proj-item" style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px', marginBottom: '10px' }}>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-proj-title"
                    aria-label="Project Title"
                    placeholder="Project Title *"
                    value={textValue(proj?.title)}
                    onChange={(e) => handleUpdateProj(idx, 'title', e.target.value)}
                  />
                  <input
                    className="form-input prof-proj-role"
                    aria-label="Your Role"
                    placeholder="Your Role"
                    value={textValue(proj?.role)}
                    onChange={(e) => handleUpdateProj(idx, 'role', e.target.value)}
                  />
                  <input
                    className="form-input prof-proj-url"
                    aria-label="Project URL"
                    placeholder="Project URL"
                    value={textValue(proj?.url)}
                    onChange={(e) => handleUpdateProj(idx, 'url', e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ fontSize: '11px', padding: '4px 8px', color: '#b91c1c' }}
                    onClick={() => handleRemoveProj(idx)}
                    title="Remove project"
                  >
                    Remove
                  </button>
                </div>
                <textarea
                  className="form-input form-textarea prof-proj-desc"
                  rows={2}
                  style={{ marginTop: '6px' }}
                  aria-label="Project description"
                    placeholder="Project description..."
                  value={textValue(proj?.description)}
                  onChange={(e) => handleUpdateProj(idx, 'description', e.target.value)}
                />
              </div>
            ))}
          </div>

          {/* Certifications */}
          <div className="form-section-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '20px' }}>
            <div className="form-section-title" id="profile-section-certifications" style={{ margin: 0 }}>Certifications</div>
            <button
              type="button"
              id="prof-add-cert-btn"
              className="btn-secondary"
              style={{ fontSize: '12px', padding: '4px 10px' }}
              onClick={handleAddCert}
            >
              + Add Certification
            </button>
          </div>
          <div id="prof-cert-container" className="prof-cert-list" style={{ marginTop: '10px' }}>
            {certifications.map((cert, idx) => (
              <div key={idx} className="prof-cert-item" style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px', marginBottom: '10px' }}>
                <div className="profile-record-fields">
                  <input
                    className="form-input prof-cert-name"
                    aria-label="Certification Name"
                    placeholder="Certification Name *"
                    value={textValue(cert?.name)}
                    onChange={(e) => handleUpdateCert(idx, 'name', e.target.value)}
                  />
                  <input
                    className="form-input prof-cert-issuer"
                    aria-label="Issuer"
                    placeholder="Issuer"
                    value={textValue(cert?.issuer)}
                    onChange={(e) => handleUpdateCert(idx, 'issuer', e.target.value)}
                  />
                  <input
                    className="form-input prof-cert-date"
                    aria-label="Issue Date"
                    placeholder="Issue Date"
                    value={textValue(cert?.issue_date)}
                    onChange={(e) => handleUpdateCert(idx, 'issue_date', e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ fontSize: '11px', padding: '4px 8px', color: '#b91c1c' }}
                    onClick={() => handleRemoveCert(idx)}
                    title="Remove certification"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Skills & Languages */}
          <div className="form-section-title" id="profile-section-skills" style={{ marginTop: '20px' }}>Skills &amp; Languages</div>
          <div className="form-group">
            <label htmlFor="prof-skills" className="form-label">Technical &amp; Domain Skills (comma-separated)</label>
            <input
              id="prof-skills"
              className="form-input"
              value={skills}
              onChange={(e) => editField('skills', e.target.value)}
              placeholder="Python, PostgreSQL, FastAPI, Docker, Distributed Systems"
            />
          </div>
          <div className="form-group">
            <label htmlFor="prof-languages" className="form-label">Languages (comma-separated)</label>
            <input
              id="prof-languages"
              className="form-input"
              value={languages}
              onChange={(e) => editField('languages', e.target.value)}
              placeholder="English (Fluent), Spanish (Conversational)"
            />
          </div>

          <div className="profile-save-row">
            <button
              type="submit"
              id="save-profile-btn"
              className="btn-primary"
              disabled={isSaving}
              style={{ minWidth: '160px' }}
            >
              {isSaving ? 'Saving Profile...' : 'Save profile'}
            </button>
            {hasUnsavedChanges && !isSaving && <span role="status">Unsaved changes</span>}
          </div>
        </form>}
      </div>
    </main>
  );
};
