import React, { useState, useEffect, useMemo } from 'react';
import { api } from '../api/client';
import type { UserSettings } from '../types';

const CANONICAL_ROLES = [
  'AI Engineer',
  'AI Developer',
  'AI/backend',
  'Forward Deployed Engineer',
];

export const SettingsView: React.FC = () => {
  // Existing 3 fields
  const [cooldownDays, setCooldownDays] = useState<number>(30);
  const [dailyCap, setDailyCap] = useState<number>(5);
  const [minCompAmount, setMinCompAmount] = useState<string>('100000.00');

  // 8 Missing fields
  const [targetRoles, setTargetRoles] = useState<string[]>(CANONICAL_ROLES);
  const [newRoleInput, setNewRoleInput] = useState<string>('');
  const [targetLocations, setTargetLocations] = useState<string[]>(['Remote', 'Bengaluru', 'India']);
  const [newLocationInput, setNewLocationInput] = useState<string>('');
  const [workplaceArrangements, setWorkplaceArrangements] = useState<string[]>(['remote', 'hybrid']);
  const [sponsorshipRequirement, setSponsorshipRequirement] = useState<string>('not_required');
  const [aiProviderMode, setAiProviderMode] = useState<string>('OFFLINE_MOCK');
  const [aiBudgetLimitUsd, setAiBudgetLimitUsd] = useState<number>(5.0);
  const [autoTailorResume, setAutoTailorResume] = useState<boolean>(true);
  const [dryRunSimulationMode, setDryRunSimulationMode] = useState<boolean>(true);
  const [allowBroadenedRoles, setAllowBroadenedRoles] = useState<boolean>(false);

  // Form management & feedback state
  const [initialStateHash, setInitialStateHash] = useState<string>('');
  const [isSaving, setIsSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  // Load settings on mount
  useEffect(() => {
    api.getSettings()
      .then((s: UserSettings) => {
        if (s) {
          const cd = s.same_company_cooldown_days ?? s.application_cooldown_days ?? 30;
          const dc = s.daily_application_cap ?? s.daily_submission_cap ?? 5;
          const comp = s.minimum_compensation?.amount ?? '100000.00';
          const tr = s.target_roles && s.target_roles.length > 0 ? s.target_roles : CANONICAL_ROLES;
          const tl = s.target_locations && s.target_locations.length > 0 ? s.target_locations : ['Remote', 'Bengaluru', 'India'];
          const wa = s.workplace_arrangements && s.workplace_arrangements.length > 0 ? s.workplace_arrangements : ['remote', 'hybrid'];
          const sr = s.sponsorship_requirement ?? (typeof s.visa_sponsorship_required === 'string' ? s.visa_sponsorship_required : (s.visa_sponsorship_required ? 'required' : 'not_required'));
          const aiMode = s.ai_provider_mode ?? s.ai_operation_mode ?? 'OFFLINE_MOCK';
          const aiBudget = s.ai_budget_limit_usd ?? s.ai_budget_cap_usd ?? 5.0;
          const autoTailor = s.auto_tailor_resume ?? s.auto_tailor_enabled ?? true;
          const simMode = s.dry_run_simulation_mode ?? s.simulation_mode ?? true;
          const broadened = s.allow_broadened_roles ?? false;

          setCooldownDays(cd);
          setDailyCap(dc);
          setMinCompAmount(comp);
          setTargetRoles(tr);
          setTargetLocations(tl);
          setWorkplaceArrangements(wa);
          setSponsorshipRequirement(sr);
          setAiProviderMode(aiMode);
          setAiBudgetLimitUsd(aiBudget);
          setAutoTailorResume(autoTailor);
          setDryRunSimulationMode(simMode);
          setAllowBroadenedRoles(broadened);

          const hash = JSON.stringify({
            cd, dc, comp, tr, tl, wa, sr, aiMode, aiBudget, autoTailor, simMode, broadened,
          });
          setInitialStateHash(hash);
        }
      })
      .catch(() => {
        setFeedback({ type: 'error', message: 'Failed to load user settings from local API.' });
      });
  }, []);

  // Compute dirty state
  const isDirty = useMemo(() => {
    if (!initialStateHash) return false;
    const currentHash = JSON.stringify({
      cd: cooldownDays,
      dc: dailyCap,
      comp: minCompAmount,
      tr: targetRoles,
      tl: targetLocations,
      wa: workplaceArrangements,
      sr: sponsorshipRequirement,
      aiMode: aiProviderMode,
      aiBudget: aiBudgetLimitUsd,
      autoTailor: autoTailorResume,
      simMode: dryRunSimulationMode,
      broadened: allowBroadenedRoles,
    });
    return currentHash !== initialStateHash;
  }, [
    initialStateHash,
    cooldownDays,
    dailyCap,
    minCompAmount,
    targetRoles,
    targetLocations,
    workplaceArrangements,
    sponsorshipRequirement,
    aiProviderMode,
    aiBudgetLimitUsd,
    autoTailorResume,
    dryRunSimulationMode,
    allowBroadenedRoles,
  ]);

  // Validation
  const validationError = useMemo(() => {
    if (targetRoles.length === 0) return 'At least one target role is required.';
    if (targetLocations.length === 0) return 'At least one target location is required.';
    if (workplaceArrangements.length === 0) return 'At least one workplace arrangement must be selected.';
    if (cooldownDays < 0 || cooldownDays > 365) return 'Cooldown days must be between 0 and 365.';
    if (dailyCap < 1 || dailyCap > 100) return 'Daily application cap must be between 1 and 100.';
    if (aiBudgetLimitUsd < 0 || aiBudgetLimitUsd > 1000) return 'AI Budget cap must be between $0.00 and $1,000.00.';
    return null;
  }, [targetRoles, targetLocations, workplaceArrangements, cooldownDays, dailyCap, aiBudgetLimitUsd]);

  // Handlers for dynamic role pills
  const handleAddRole = (roleToAdd: string) => {
    const trimmed = roleToAdd.trim();
    if (!trimmed) return;
    if (!targetRoles.includes(trimmed)) {
      setTargetRoles([...targetRoles, trimmed]);
    }
    setNewRoleInput('');
  };

  const handleRemoveRole = (roleToRemove: string) => {
    setTargetRoles(targetRoles.filter((r) => r !== roleToRemove));
  };

  // Handlers for location tags
  const handleAddLocation = (locToAdd: string) => {
    const trimmed = locToAdd.trim();
    if (!trimmed) return;
    if (!targetLocations.includes(trimmed)) {
      setTargetLocations([...targetLocations, trimmed]);
    }
    setNewLocationInput('');
  };

  const handleRemoveLocation = (locToRemove: string) => {
    setTargetLocations(targetLocations.filter((l) => l !== locToRemove));
  };

  // Workplace arrangement checkbox toggle
  const handleToggleWorkplace = (arrangement: string) => {
    if (workplaceArrangements.includes(arrangement)) {
      if (workplaceArrangements.length > 1) {
        setWorkplaceArrangements(workplaceArrangements.filter((w) => w !== arrangement));
      }
    } else {
      setWorkplaceArrangements([...workplaceArrangements, arrangement]);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (validationError) return;
    setIsSaving(true);
    setFeedback(null);
    try {
      await api.updateSettings({
        target_roles: targetRoles,
        target_locations: targetLocations,
        workplace_arrangements: workplaceArrangements,
        sponsorship_requirement: sponsorshipRequirement,
        same_company_cooldown_days: cooldownDays,
        daily_application_cap: dailyCap,
        auto_tailor_resume: autoTailorResume,
        dry_run_simulation_mode: dryRunSimulationMode,
        ai_provider_mode: aiProviderMode,
        ai_budget_limit_usd: aiBudgetLimitUsd,
        allow_broadened_roles: allowBroadenedRoles,
        minimum_compensation: { amount: minCompAmount, currency: 'INR' },
      });

      const hash = JSON.stringify({
        cd: cooldownDays,
        dc: dailyCap,
        comp: minCompAmount,
        tr: targetRoles,
        tl: targetLocations,
        wa: workplaceArrangements,
        sr: sponsorshipRequirement,
        aiMode: aiProviderMode,
        aiBudget: aiBudgetLimitUsd,
        autoTailor: autoTailorResume,
        simMode: dryRunSimulationMode,
        broadened: allowBroadenedRoles,
      });
      setInitialStateHash(hash);
      setFeedback({ type: 'success', message: 'All policy and search settings saved successfully.' });
    } catch (err: unknown) {
      setFeedback({ type: 'error', message: err instanceof Error ? err.message : 'Settings update failed.' });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <main className="view-container" id="settings-view" style={{ padding: '24px', maxWidth: '960px', margin: '0 auto' }}>
      <div className="section-card" style={{ marginBottom: '20px' }}>
        <div className="section-header">
          <div>
            <h1 className="section-title" style={{ fontSize: '20px', marginBottom: '4px' }}>
              ⚙️ Settings, Matching Policies &amp; Thresholds
            </h1>
            <div className="state-desc" style={{ color: 'var(--color-text-secondary, #64748b)', fontSize: '13px' }}>
              Configure canonical target roles, search geographic scope, compensation floor, AI operation mode, and deterministic cooldowns.
            </div>
          </div>
        </div>

        {feedback && (
          <div
            className={`alert ${feedback.type === 'success' ? 'alert-info' : 'alert-danger'}`}
            style={{
              marginTop: '16px',
              padding: '12px',
              borderRadius: '6px',
              backgroundColor: feedback.type === 'success' ? '#dcfce7' : '#fee2e2',
              color: feedback.type === 'success' ? '#166534' : '#991b1b',
              border: `1px solid ${feedback.type === 'success' ? '#86efac' : '#fca5a5'}`,
              fontSize: '13px',
            }}
          >
            {feedback.message}
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ marginTop: '20px' }}>
          {/* SECTION 1: Target Role Taxonomy */}
          <div style={{ marginBottom: '24px', borderBottom: '1px solid var(--color-border, #e2e8f0)', paddingBottom: '20px' }}>
            <h3 style={{ fontSize: '15px', fontWeight: 600, marginBottom: '8px' }}>1. Target Role Taxonomy</h3>
            <p style={{ fontSize: '12px', color: 'var(--color-text-secondary, #64748b)', margin: '0 0 12px 0' }}>
              Define the AI and engineering roles you are targeting. Excluded roles (ML Engineer, Data Scientist) are filtered unless broadened roles are explicitly enabled.
            </p>

            {/* Current Active Role Pills */}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginBottom: '12px' }}>
              {targetRoles.map((role) => (
                <span
                  key={role}
                  className="badge"
                  style={{
                    backgroundColor: 'var(--color-primary-light, #e0f2fe)',
                    color: 'var(--color-primary, #0284c7)',
                    padding: '6px 12px',
                    borderRadius: '16px',
                    fontSize: '12px',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px',
                  }}
                >
                  {role}
                  <button
                    type="button"
                    onClick={() => handleRemoveRole(role)}
                    style={{ background: 'none', border: 'none', color: '#0284c7', cursor: 'pointer', padding: 0, fontSize: '12px', fontWeight: 'bold' }}
                    aria-label={`Remove role ${role}`}
                  >
                    ✕
                  </button>
                </span>
              ))}
            </div>

            {/* Quick-add Canonical Roles Buttons */}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '12px', alignItems: 'center' }}>
              <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>Quick Add:</span>
              {CANONICAL_ROLES.map((cr) => (
                <button
                  key={cr}
                  type="button"
                  className="btn-secondary"
                  disabled={targetRoles.includes(cr)}
                  onClick={() => handleAddRole(cr)}
                  style={{ fontSize: '11px', padding: '3px 8px', borderRadius: '4px' }}
                >
                  + {cr}
                </button>
              ))}
            </div>

            {/* Custom Role Input */}
            <div style={{ display: 'flex', gap: '8px', maxWidth: '400px' }}>
              <input
                type="text"
                className="form-control"
                id="settings-new-role-input"
                placeholder="Add custom target role..."
                value={newRoleInput}
                onChange={(e) => setNewRoleInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    handleAddRole(newRoleInput);
                  }
                }}
                style={{ flex: 1, padding: '7px 10px', fontSize: '12px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
              />
              <button
                type="button"
                id="settings-add-role-btn"
                className="btn-secondary"
                onClick={() => handleAddRole(newRoleInput)}
                style={{ padding: '7px 14px', fontSize: '12px' }}
              >
                Add Role
              </button>
            </div>

            {/* Broadened Roles Checkbox */}
            <div style={{ marginTop: '12px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <input
                type="checkbox"
                id="settings-allow-broadened-roles"
                checked={allowBroadenedRoles}
                onChange={(e) => setAllowBroadenedRoles(e.target.checked)}
              />
              <label htmlFor="settings-allow-broadened-roles" style={{ fontSize: '12px', color: 'var(--color-text-secondary, #475569)', cursor: 'pointer' }}>
                Allow broadened roles (permits ML Engineer, Data Scientist, Data Analyst)
              </label>
            </div>
          </div>

          {/* SECTION 2: Geographic Scope & Workplace Arrangements */}
          <div style={{ marginBottom: '24px', borderBottom: '1px solid var(--color-border, #e2e8f0)', paddingBottom: '20px' }}>
            <h3 style={{ fontSize: '15px', fontWeight: 600, marginBottom: '8px' }}>2. Geographic Scope &amp; Workplace Types</h3>

            {/* Location Tags */}
            <div style={{ marginBottom: '16px' }}>
              <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                Target Locations
              </label>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px', marginBottom: '8px' }}>
                {targetLocations.map((loc) => (
                  <span
                    key={loc}
                    className="badge"
                    style={{
                      backgroundColor: 'var(--color-bg-subtle, #f1f5f9)',
                      color: 'var(--color-text-secondary, #334155)',
                      padding: '5px 10px',
                      borderRadius: '16px',
                      fontSize: '11px',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '5px',
                    }}
                  >
                    📍 {loc}
                    <button
                      type="button"
                      onClick={() => handleRemoveLocation(loc)}
                      style={{ background: 'none', border: 'none', color: '#64748b', cursor: 'pointer', padding: 0, fontSize: '11px' }}
                    >
                      ✕
                    </button>
                  </span>
                ))}
              </div>
              <div style={{ display: 'flex', gap: '8px', maxWidth: '350px' }}>
                <input
                  type="text"
                  className="form-control"
                  id="settings-new-location-input"
                  placeholder="e.g. Remote, Bengaluru, London..."
                  value={newLocationInput}
                  onChange={(e) => setNewLocationInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      handleAddLocation(newLocationInput);
                    }
                  }}
                  style={{ flex: 1, padding: '6px 10px', fontSize: '12px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
                />
                <button
                  type="button"
                  id="settings-add-location-btn"
                  className="btn-secondary"
                  onClick={() => handleAddLocation(newLocationInput)}
                  style={{ padding: '6px 12px', fontSize: '12px' }}
                >
                  Add
                </button>
              </div>
            </div>

            {/* Workplace Arrangements */}
            <div style={{ marginBottom: '16px' }}>
              <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                Permitted Workplace Arrangements
              </label>
              <div style={{ display: 'flex', gap: '20px' }}>
                {['remote', 'hybrid', 'onsite'].map((arr) => (
                  <label key={arr} style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: '13px', textTransform: 'capitalize', cursor: 'pointer' }}>
                    <input
                      type="checkbox"
                      id={`settings-workplace-${arr}`}
                      checked={workplaceArrangements.includes(arr)}
                      onChange={() => handleToggleWorkplace(arr)}
                    />
                    {arr}
                  </label>
                ))}
              </div>
            </div>

            {/* Visa Sponsorship Requirement */}
            <div>
              <label htmlFor="settings-sponsorship-select" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                Visa Sponsorship Requirement
              </label>
              <select
                id="settings-sponsorship-select"
                className="form-control"
                value={sponsorshipRequirement}
                onChange={(e) => setSponsorshipRequirement(e.target.value)}
                style={{ width: 'min(100%, 350px)', padding: '8px', fontSize: '13px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
              >
                <option value="not_required">Not Required (Citizen / Permanent Resident / Local)</option>
                <option value="required">Sponsorship Required</option>
                <option value="will_sponsor_only">Strictly Will-Sponsor Vacancies Only</option>
              </select>
            </div>
          </div>

          {/* SECTION 3: Compensation & Submission Caps */}
          <div style={{ marginBottom: '24px', borderBottom: '1px solid var(--color-border, #e2e8f0)', paddingBottom: '20px' }}>
            <h3 style={{ fontSize: '15px', fontWeight: 600, marginBottom: '8px' }}>3. Compensation &amp; Safeguards</h3>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 260px), 1fr))', gap: '16px' }}>
              {/* Cooldown Days */}
              <div className="form-group">
                <label htmlFor="settings-cooldown" className="form-label" style={{ fontSize: '12px', fontWeight: 600 }}>
                  Employer Application Cooldown (Days)
                </label>
                <input
                  id="settings-cooldown"
                  type="number"
                  className="form-control"
                  value={cooldownDays}
                  onChange={(e) => setCooldownDays(Number(e.target.value))}
                  min={0}
                  max={365}
                  style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
                />
                <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                  Prevents duplicate applications to the exact same employer within this window (default: 30 days).
                </span>
              </div>

              {/* Daily Submission Cap */}
              <div className="form-group">
                <label htmlFor="settings-daily-cap" className="form-label" style={{ fontSize: '12px', fontWeight: 600 }}>
                  Daily Submission Cap
                </label>
                <input
                  id="settings-daily-cap"
                  type="number"
                  className="form-control"
                  value={dailyCap}
                  onChange={(e) => setDailyCap(Number(e.target.value))}
                  min={1}
                  max={100}
                  style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
                />
                <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                  Maximum tailored application plans allowed per 24-hour cycle.
                </span>
              </div>

              {/* Minimum Compensation Floor */}
              <div className="form-group">
                <label htmlFor="settings-min-comp" className="form-label" style={{ fontSize: '12px', fontWeight: 600 }}>
                  Minimum Compensation Floor (INR/year)
                </label>
                <input
                  id="settings-min-comp"
                  className="form-control"
                  value={minCompAmount}
                  onChange={(e) => setMinCompAmount(e.target.value)}
                  placeholder="e.g. 100000.00"
                  style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
                />
                <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                  Deterministic floor: jobs below this verified compensation threshold are ineligible.
                </span>
              </div>
            </div>
          </div>

          {/* SECTION 4: AI Provider & Automation Mode */}
          <div style={{ marginBottom: '24px' }}>
            <h3 style={{ fontSize: '15px', fontWeight: 600, marginBottom: '8px' }}>4. AI Provider &amp; Automation Controls</h3>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 260px), 1fr))', gap: '16px' }}>
              {/* AI Provider Mode */}
              <div>
                <label htmlFor="settings-ai-mode-select" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                  AI Provider Mode
                </label>
                <select
                  id="settings-ai-mode-select"
                  className="form-control"
                  value={aiProviderMode}
                  onChange={(e) => setAiProviderMode(e.target.value)}
                  style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
                >
                  <option value="OFFLINE_MOCK">OFFLINE_MOCK (Deterministic, Zero Egress, $0.00)</option>
                  <option value="OLLAMA">Ollama (Local evidence selection)</option>
                  <option value="ANTHROPIC">ANTHROPIC (Claude 3.5 Sonnet / Haiku)</option>
                  <option value="OPENAI">OPENAI (GPT-4o / GPT-4o-mini)</option>
                  <option value="DISABLED">DISABLED (Pure Manual Rule Matching)</option>
                </select>
              </div>

              {/* AI Budget Ceiling USD */}
              <div>
                <label htmlFor="settings-ai-budget-input" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
                  AI Monthly Budget Cap (USD)
                </label>
                <div style={{ display: 'flex', alignItems: 'center' }}>
                  <span style={{ padding: '8px 12px', backgroundColor: 'var(--color-bg-subtle, #f1f5f9)', border: '1px solid var(--color-border, #cbd5e1)', borderRight: 'none', borderRadius: '6px 0 0 6px', fontSize: '13px' }}>
                    $
                  </span>
                  <input
                    id="settings-ai-budget-input"
                    type="number"
                    step="0.50"
                    min="0"
                    max="1000"
                    className="form-control"
                    value={aiBudgetLimitUsd}
                    onChange={(e) => setAiBudgetLimitUsd(Number(e.target.value))}
                    style={{ flex: 1, padding: '8px', borderRadius: '0 6px 6px 0', border: '1px solid var(--color-border, #cbd5e1)' }}
                  />
                </div>
                <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                  Hard pre-socket budget limit (default: $5.00). Paid calls above this cap require explicit approval.
                </span>
              </div>
            </div>

            {/* Toggle Switches: Auto-tailor & Simulation Mode */}
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '24px', marginTop: '16px' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                <input
                  type="checkbox"
                  id="settings-auto-tailor-toggle"
                  checked={autoTailorResume}
                  onChange={(e) => setAutoTailorResume(e.target.checked)}
                />
                <span style={{ fontWeight: 500 }}>Auto-Tailor Resume Suggestions</span>
              </label>

              <label style={{ display: 'flex', alignItems: 'center', gap: '8px', cursor: 'pointer', fontSize: '13px' }}>
                <input
                  type="checkbox"
                  id="settings-simulation-mode-toggle"
                  checked={dryRunSimulationMode}
                  onChange={(e) => setDryRunSimulationMode(e.target.checked)}
                />
                <span style={{ fontWeight: 500 }}>Dry-Run Loopback Simulation Mode (Zero Egress)</span>
              </label>
            </div>
          </div>

          {/* Validation Notice & Save Button */}
          {validationError && (
            <div style={{ color: '#ef4444', fontSize: '12px', marginBottom: '12px' }}>
              ⚠️ {validationError}
            </div>
          )}

          <div style={{ display: 'flex', alignItems: 'center', gap: '16px', marginTop: '20px' }}>
            <button
              type="submit"
              id="settings-save-btn"
              className="btn-primary"
              disabled={isSaving || !isDirty || Boolean(validationError)}
              style={{
                padding: '10px 24px',
                fontWeight: 600,
                opacity: !isDirty || Boolean(validationError) ? 0.6 : 1,
                cursor: !isDirty || Boolean(validationError) ? 'not-allowed' : 'pointer',
              }}
            >
              {isSaving ? 'Saving Changes...' : isDirty ? 'Save Policy Changes' : 'Saved'}
            </button>
            {isDirty && (
              <span style={{ fontSize: '12px', color: '#f59e0b', fontWeight: 500 }}>
                ● Unsaved policy modifications pending
              </span>
            )}
          </div>
        </form>
      </div>
    </main>
  );
};
