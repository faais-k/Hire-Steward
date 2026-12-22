import React, { useState, useEffect, useRef } from 'react';
import { api, type AiAnswer } from '../api/client';
import { ProviderVaultPanel } from '../components/ProviderVaultPanel';
import type { AiStatus, AiProviderInfo, AiSpendApprovalResponse, AiConnectionStatus, CheckableAiProvider } from '../types';

const connectionProviders = ['groq', 'gemini', 'openai', 'anthropic', 'ollama'] as const;
const connectionLabels: Record<AiConnectionStatus, string> = {
  NOT_CONFIGURED: 'Connection is not configured.',
  CONFIGURED_UNVERIFIED: 'Configured. Connection has not been checked.',
  VERIFIED: 'Metadata connection verified. Inference has not been tested.',
  UNAVAILABLE: 'Connection unavailable. Check the provider and try again.',
  AUTH_FAILED: 'Credential rejected. Check or rotate the key and try again.',
  RATE_LIMITED: 'Provider rate limited the check. Try again later.',
};

function isCheckableProvider(value: string): value is CheckableAiProvider {
  return connectionProviders.some(provider => provider === value);
}

export const AiView: React.FC<{ isActive?: boolean }> = ({ isActive = true }) => {
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [vaultAvailable, setVaultAvailable] = useState(false);
  const [providers, setProviders] = useState<AiProviderInfo[]>([]);
  const [dataError, setDataError] = useState<string | null>(null);
  const [checkingProvider, setCheckingProvider] = useState<CheckableAiProvider | null>(null);
  const [connectionResults, setConnectionResults] = useState<Partial<Record<CheckableAiProvider, AiConnectionStatus>>>({});

  // Spend approval modal state
  const [isSpendModalOpen, setIsSpendModalOpen] = useState(false);
  const [spendTask, setSpendTask] = useState('Tailor Application Draft');
  const [spendProvider, setSpendProvider] = useState('groq');
  const [spendAmount, setSpendAmount] = useState('0.05');
  const [isAuthorizing, setIsAuthorizing] = useState(false);
  const [approvalResult, setApprovalResult] = useState<AiSpendApprovalResponse | null>(null);
  const [approvalError, setApprovalError] = useState<string | null>(null);

  // Grounded Q&A state
  const [question, setQuestion] = useState('');
  const [answer, setAnswer] = useState<AiAnswer | null>(null);
  const [isAsking, setIsAsking] = useState(false);
  const [answerError, setAnswerError] = useState<string | null>(null);
  const [indexCounts, setIndexCounts] = useState<{ facts: number; jobs: number } | null>(null);
  const [indexError, setIndexError] = useState<string | null>(null);
  const [indexBusy, setIndexBusy] = useState<'loading' | 'rebuilding' | null>('loading');
  const [indexRebuilt, setIndexRebuilt] = useState(false);
  const rebuildingIndex = useRef(false);

  const loadData = async () => {
    setDataError(null);
    try {
      const [nextStatus, nextProviders] = await Promise.all([api.getAiStatus(), api.getAiProviders()]);
      setStatus(nextStatus);
      setProviders(nextProviders);
    } catch {
      setStatus(null);
      setProviders([]);
      setDataError('AI status and provider availability could not be loaded.');
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const checkConnection = async (provider: CheckableAiProvider) => {
    if (checkingProvider) return;
    setCheckingProvider(provider);
    try {
      const result = await api.checkAiProvider(provider);
      setConnectionResults(previous => ({ ...previous, [provider]: result.connection_status }));
    } catch {
      setConnectionResults(previous => ({ ...previous, [provider]: 'UNAVAILABLE' }));
    } finally {
      setCheckingProvider(null);
    }
  };

  useEffect(() => {
    if (!isActive || rebuildingIndex.current) return;
    let current = true;
    setIndexBusy('loading');
    setIndexCounts(null);
    setIndexError(null);
    setIndexRebuilt(false);
    api.getSearchIndexStatus().then((result) => {
      if (!Number.isSafeInteger(result.vector_count) || !Number.isSafeInteger(result.job_vector_count)) {
        throw new Error('Invalid search index status');
      }
      if (current) setIndexCounts({ facts: result.vector_count, jobs: result.job_vector_count });
    }).catch(() => {
      if (current) setIndexError('Search index unavailable. Rebuild it to restore semantic search.');
    }).finally(() => {
      if (current) setIndexBusy(null);
    });
    return () => { current = false; };
  }, [isActive]);

  const handleRebuildIndex = async () => {
    if (rebuildingIndex.current) return;
    rebuildingIndex.current = true;
    setIndexBusy('rebuilding');
    setIndexError(null);
    setIndexRebuilt(false);
    try {
      const result = await api.rebuildSearchIndex();
      setIndexCounts({ facts: result.indexed_facts, jobs: result.indexed_jobs });
      setIndexRebuilt(true);
    } catch {
      setIndexCounts(null);
      setIndexError('Rebuild failed. Check local storage and database health, then try again.');
    } finally {
      rebuildingIndex.current = false;
      setIndexBusy(null);
    }
  };

  const handleAuthorizeSpend = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsAuthorizing(true);
    setApprovalError(null);
    setApprovalResult(null);
    try {
      const res = await api.approveAiSpend({
        task: spendTask,
        provider: spendProvider,
        estimated_cost_usd: parseFloat(spendAmount) || 0.05,
      });
      setApprovalResult(res);
      await loadData();
    } catch (err: unknown) {
      setApprovalError(err instanceof Error ? err.message : 'Spend authorization failed.');
    } finally {
      setIsAuthorizing(false);
    }
  };

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question) return;
    setIsAsking(true);
    setAnswer(null);
    setAnswerError(null);
    try {
      const res = await api.askAi(question);
      setAnswer(res);
    } catch (err: unknown) {
      setAnswerError(err instanceof Error ? err.message : 'Could not retrieve a grounded answer.');
    } finally {
      setIsAsking(false);
    }
  };

  const budgetCap = status?.budget_cap_usd ?? 0;
  const committedSpend = status?.committed_spend_usd ?? 0;
  const activeRes = status?.active_reservations_usd ?? 0;
  const paidInferenceEnabled = status?.paid_ai_enabled === true && status.live_inference_authorized === true;
  const budgetAvailable = Number.isFinite(status?.budget_cap_usd)
    && Number.isFinite(status?.committed_spend_usd);
  const spentPct = budgetCap > 0
    ? Math.min(100, Math.max(0, ((committedSpend + activeRes) / budgetCap) * 100))
    : 0;

  return (
    <main className="view-container" id="ai-view" style={{ padding: '24px', maxWidth: '1200px', margin: '0 auto' }}>
      {dataError && <p role="alert">{dataError}</p>}
      {status?.provider_configuration_error && <p role="alert">The provider configuration file could not be read or validated. Check its path, permissions and JSON settings.</p>}
      {/* Overview Card with Spend Progress Bar */}
      <div className="section-card" style={{ marginBottom: '20px' }}>
        <div className="section-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
          <div>
            <h1 className="section-title" style={{ fontSize: '20px', marginBottom: '4px' }}>
              🤖 Multi-Provider AI Gateway &amp; Budget Controls
            </h1>
            <div className="state-desc" style={{ color: 'var(--color-text-secondary, #64748b)', fontSize: '13px' }}>
              Multi-model capability routing, hard pre-socket budget fence ($5.00 default), zero-spend billing protection, and per-provider circuit breakers.
            </div>
          </div>
          {paidInferenceEnabled && <button
            type="button"
            id="ai-authorize-spend-btn"
            className="btn-primary"
            onClick={() => {
              setIsSpendModalOpen(true);
              setApprovalResult(null);
              setApprovalError(null);
            }}
            style={{ padding: '8px 16px', fontSize: '13px', display: 'flex', alignItems: 'center', gap: '6px' }}
          >
            💳 Authorize Paid AI Spend
          </button>}
          {status && !paidInferenceEnabled && <span>{status.hosted_drafting_available
            ? 'Groq ranking is available in Preparation with approval for each request.'
            : 'Hosted AI requests are disabled.'}</span>}
        </div>

        {/* Visual Budget Meter */}
        {budgetAvailable && <div style={{ marginTop: '20px', padding: '16px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', borderRadius: '8px', border: '1px solid var(--color-border, #e2e8f0)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '6px', marginBottom: '8px', fontSize: '13px' }}>
            <span style={{ fontWeight: 600 }}>
              Pre-Socket Budget Consumption: ${(committedSpend + activeRes).toFixed(4)} of ${budgetCap.toFixed(2)}
            </span>
            <span style={{ color: spentPct > 80 ? 'var(--negative-ink)' : 'var(--positive-ink)', fontWeight: 600 }}>
              ${Math.max(0, budgetCap - (committedSpend + activeRes)).toFixed(2)} Headroom Left ({spentPct.toFixed(1)}% spent)
            </span>
          </div>
          <div style={{ width: '100%', height: '12px', backgroundColor: '#e2e8f0', borderRadius: '6px', overflow: 'hidden' }}>
            <div
              style={{
                width: `${spentPct}%`,
                height: '100%',
                backgroundColor: spentPct > 90 ? '#ef4444' : spentPct > 60 ? '#f59e0b' : '#10b981',
                borderRadius: '6px',
                transition: 'width 0.4s ease',
              }}
            />
          </div>
        </div>}

        {/* 4 KPI Summary Cards */}
        <div className="dashboard-kpi-grid" style={{ marginTop: '16px', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '14px' }}>
          <div className="kpi-card" style={{ padding: '14px', borderRadius: '6px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', border: '1px solid var(--color-border, #e2e8f0)' }}>
            <span className="kpi-label" style={{ fontSize: '11px', color: '#64748b', textTransform: 'uppercase' }}>Configured Provider Mode</span>
            <span className="kpi-val" style={{ display: 'block', fontSize: '18px', fontWeight: 700, margin: '4px 0' }}>
              {(status?.active_mode ?? status?.provider_mode) === 'OFFLINE_MOCK' ? 'Deterministic local drafting'
                : status?.active_mode ?? status?.provider_mode ?? 'Unavailable'}
            </span>
          </div>

          <div className="kpi-card" style={{ padding: '14px', borderRadius: '6px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', border: '1px solid var(--color-border, #e2e8f0)' }}>
            <span className="kpi-label" style={{ fontSize: '11px', color: '#64748b', textTransform: 'uppercase' }}>Committed Spend</span>
            <span className="kpi-val" style={{ display: 'block', fontSize: '18px', fontWeight: 700, margin: '4px 0', color: 'var(--positive-ink)' }}>
              {budgetAvailable ? `$${committedSpend.toFixed(4)}` : 'Unavailable'}
            </span>
            <span className="kpi-sub" style={{ fontSize: '11px', color: '#64748b' }}>Reconciled external spend</span>
          </div>

          <div className="kpi-card" style={{ padding: '14px', borderRadius: '6px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', border: '1px solid var(--color-border, #e2e8f0)' }}>
            <span className="kpi-label" style={{ fontSize: '11px', color: '#64748b', textTransform: 'uppercase' }}>Active Reservations</span>
            <span className="kpi-val" style={{ display: 'block', fontSize: '18px', fontWeight: 700, margin: '4px 0' }}>
              {budgetAvailable ? `$${activeRes.toFixed(4)}` : 'Unavailable'}
            </span>
            <span className="kpi-sub" style={{ fontSize: '11px', color: '#64748b' }}>Reserved pre-dispatch tokens</span>
          </div>

          <div className="kpi-card" style={{ padding: '14px', borderRadius: '6px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', border: '1px solid var(--color-border, #e2e8f0)' }}>
            <span className="kpi-label" style={{ fontSize: '11px', color: '#64748b', textTransform: 'uppercase' }}>Hard Budget Cap</span>
            <span className="kpi-val" style={{ display: 'block', fontSize: '18px', fontWeight: 700, margin: '4px 0' }}>
              {budgetAvailable ? `$${budgetCap.toFixed(2)}` : 'Unavailable'}
            </span>
            <span className="kpi-sub" style={{ fontSize: '11px', color: '#64748b' }}>Pre-socket hard limit</span>
          </div>
        </div>
      </div>

      {/* Multi-Provider Status Cards Grid */}
      <div className="section-card" style={{ marginBottom: '20px' }}>
        <div className="section-header" style={{ marginBottom: '16px' }}>
          <h2 className="section-title" style={{ fontSize: '16px', fontWeight: 600 }}>
            Provider connections
          </h2>
          <span style={{ fontSize: '12px', color: '#64748b' }}>
            Connection checks read model metadata without sending prompts or using inference credits.
          </span>
        </div>

        <details style={{ marginBottom: '16px', overflowWrap: 'anywhere' }}>
          <summary onClick={() => { void api.getProviderVault().then(result => setVaultAvailable(result.available)).catch(() => setVaultAvailable(false)); }}>Configure AI providers</summary>
          {vaultAvailable ? <ProviderVaultPanel onSaved={async () => { setConnectionResults({}); await loadData(); }} />
            : <p>To save encrypted settings here, configure a private provider vault and launch Manual mode with <code>-EnableAiConfiguration</code>.</p>}
          <ol>
            <li>Set the key for your provider in your local, ignored <code>.env</code>.</li>
            <li>Restart with <code>./start-workspace.ps1 -ImportProviderKeysFromDotEnv</code>.</li>
            <li>Select <strong>Check connection</strong> below. Inference needs separate authorization.</li>
          </ol>
          <ul>
            <li>Groq <code>HIRE_STEWARD_GROQ_API_KEY</code></li>
            <li>Gemini <code>HIRE_STEWARD_GEMINI_API_KEY</code></li>
            <li>OpenAI <code>HIRE_STEWARD_OPENAI_API_KEY</code></li>
            <li>Anthropic <code>HIRE_STEWARD_ANTHROPIC_API_KEY</code></li>
          </ul>
          <p>For a private JSON file, launch with <code>-ProviderConfigFile</code> and its absolute path. For Ollama, set <code>HIRE_STEWARD_OLLAMA_MODEL</code> to your installed local tag and disable cloud access in Ollama.</p>
        </details>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))', gap: '16px' }}>
          {providers.map((p) => {
            const isReady = p.status === 'READY' || p.status === 'ACTIVE_DEFAULT';
            const isBreakerOpen = p.circuit_state === 'OPEN';
            const checkable = isCheckableProvider(p.provider_id) ? p.provider_id : null;
            const connectionStatus = checkable ? connectionResults[checkable] ?? p.connection_status : undefined;
            return (
              <div
                key={p.provider_id}
                className="provider-card"
                style={{
                  padding: '16px',
                  borderRadius: '8px',
                  backgroundColor: 'var(--color-bg-card, #ffffff)',
                  border: `1px solid ${isBreakerOpen ? '#fca5a5' : isReady ? '#86efac' : '#e2e8f0'}`,
                  boxShadow: '0 1px 3px rgba(0,0,0,0.05)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '6px', marginBottom: '8px' }}>
                  <h3 style={{ margin: 0, fontSize: '15px', fontWeight: 600 }}>{p.name}</h3>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                    <span
                      className="badge"
                      style={{
                        fontSize: '10px',
                        padding: '3px 6px',
                        borderRadius: '4px',
                        backgroundColor: p.circuit_state === 'CLOSED' ? '#dcfce7' : p.circuit_state === 'OPEN' ? '#fee2e2' : '#fef3c7',
                        color: p.circuit_state === 'CLOSED' ? '#166534' : p.circuit_state === 'OPEN' ? '#991b1b' : '#92400e',
                        fontWeight: 600,
                      }}
                    >
                      Breaker: {p.circuit_state}
                    </span>
                    <span
                      className="badge"
                      style={{
                        fontSize: '10px',
                        padding: '3px 6px',
                        borderRadius: '4px',
                        backgroundColor: isReady ? 'var(--partial-bg)' : '#f1f5f9',
                        color: isReady ? 'var(--partial-ink)' : '#64748b',
                        fontWeight: 600,
                      }}
                    >
                      {p.status}
                    </span>
                  </div>
                </div>

                <p style={{ fontSize: '12px', color: '#64748b', margin: '0 0 10px 0', lineHeight: '1.4' }}>
                  {p.description}
                </p>

                {p.models && p.models.length > 0 && (
                  <div style={{ marginBottom: '10px' }}>
                    <span style={{ fontSize: '11px', color: '#64748b', display: 'block', marginBottom: '4px' }}>
                      Configured model options
                    </span>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '4px' }}>
                      {p.models.map((m) => (
                        <span key={m} style={{ fontSize: '10px', padding: '2px 6px', backgroundColor: '#f1f5f9', borderRadius: '4px', color: '#334155' }}>
                          {m}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '11px', color: '#64748b', paddingTop: '8px', borderTop: '1px solid #f1f5f9' }}>
                  <span>Cost: {p.cost_per_evaluation_usd !== undefined ? `$${p.cost_per_evaluation_usd.toFixed(2)}` : 'Usage based'}</span>
                  <span>Key Required: {p.requires_key ? (p.has_key ? '✅ Configured' : '❌ Not Configured') : 'None (Zero cost)'}</span>
                </div>
                {checkable && p.connection_status && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '8px', marginTop: '12px' }}>
                    <button type="button" className="btn-secondary" aria-label={`Check connection to ${p.name}`}
                      disabled={checkingProvider !== null || p.connection_status === 'NOT_CONFIGURED'}
                      onClick={() => void checkConnection(checkable)}>
                      {checkingProvider === checkable ? 'Checking…' : 'Check connection'}
                    </button>
                    <span role="status">{checkingProvider === checkable ? 'Checking provider metadata.' : connectionStatus && connectionLabels[connectionStatus]}</span>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Spend Approval Modal */}
      {paidInferenceEnabled && isSpendModalOpen && (
        <div
          id="ai-spend-approval-modal"
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            backgroundColor: 'rgba(0,0,0,0.5)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            zIndex: 9999,
            padding: '16px',
          }}
        >
          <div
            style={{
              backgroundColor: 'var(--color-bg-card, #ffffff)',
              borderRadius: '8px',
              maxWidth: '480px',
              width: '100%',
              padding: '24px',
              boxShadow: '0 10px 25px rgba(0,0,0,0.2)',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px' }}>
              <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 600 }}>Pre-Socket AI Spend Approval</h2>
              <button
                type="button"
                onClick={() => setIsSpendModalOpen(false)}
                style={{ background: 'none', border: 'none', fontSize: '16px', cursor: 'pointer', color: '#64748b' }}
              >
                ✕
              </button>
            </div>

            <p style={{ fontSize: '13px', color: '#64748b', margin: '0 0 16px 0', lineHeight: '1.5' }}>
              In accordance with pre-socket budget fencing, paid AI model requests require explicit candidate authorization before tokens are dispatched over external networks.
            </p>

            {approvalError && (
              <div style={{ padding: '10px', backgroundColor: '#fee2e2', color: '#991b1b', borderRadius: '6px', fontSize: '12px', marginBottom: '12px' }}>
                ⚠️ {approvalError}
              </div>
            )}

            {approvalResult ? (
              <div style={{ padding: '14px', backgroundColor: '#dcfce7', color: '#166534', borderRadius: '6px', fontSize: '13px', marginBottom: '16px' }}>
                <span style={{ fontWeight: 600, display: 'block', marginBottom: '4px' }}>
                  ✅ Spend Authorized Successfully!
                </span>
                <div>Reservation Token: <code style={{ backgroundColor: '#ffffff', padding: '2px 4px', borderRadius: '4px' }}>{approvalResult.reservation_token}</code></div>
                {approvalResult.expires_at && <div style={{ fontSize: '11px', marginTop: '4px' }}>Expires: {new Date(approvalResult.expires_at).toLocaleTimeString()}</div>}
              </div>
            ) : (
              <form onSubmit={handleAuthorizeSpend}>
                <div style={{ marginBottom: '12px' }}>
                  <label htmlFor="spend-task-input" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '4px' }}>
                    Task Name
                  </label>
                  <input
                    id="spend-task-input"
                    className="form-control"
                    value={spendTask}
                    onChange={(e) => setSpendTask(e.target.value)}
                    style={{ width: '100%', padding: '8px', fontSize: '13px', borderRadius: '6px', border: '1px solid #cbd5e1' }}
                  />
                </div>

                <div style={{ marginBottom: '12px' }}>
                  <label htmlFor="spend-provider-select" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '4px' }}>
                    AI Provider
                  </label>
                  <select
                    id="spend-provider-select"
                    className="form-control"
                    value={spendProvider}
                    onChange={(e) => setSpendProvider(e.target.value)}
                    style={{ width: '100%', padding: '8px', fontSize: '13px', borderRadius: '6px', border: '1px solid #cbd5e1' }}
                  >
                    <option value="groq">Groq (Ultra-fast open weights)</option>
                    <option value="gemini">Google Gemini (Multimodal &amp; reasoning)</option>
                    <option value="anthropic">Anthropic Claude (High-precision JSON)</option>
                    <option value="openai">OpenAI GPT (Structured output)</option>
                  </select>
                </div>

                <div style={{ marginBottom: '16px' }}>
                  <label htmlFor="spend-amount-input" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '4px' }}>
                    Estimated Cost Ceiling (USD)
                  </label>
                  <div style={{ display: 'flex', alignItems: 'center' }}>
                    <span style={{ padding: '8px 12px', backgroundColor: '#f1f5f9', border: '1px solid #cbd5e1', borderRight: 'none', borderRadius: '6px 0 0 6px', fontSize: '13px' }}>
                      $
                    </span>
                    <input
                      id="spend-amount-input"
                      type="number"
                      step="0.01"
                      min="0.01"
                      max="5.00"
                      className="form-control"
                      value={spendAmount}
                      onChange={(e) => setSpendAmount(e.target.value)}
                      style={{ flex: 1, padding: '8px', borderRadius: '0 6px 6px 0', border: '1px solid #cbd5e1' }}
                    />
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => setIsSpendModalOpen(false)}
                    style={{ padding: '8px 16px', fontSize: '13px' }}
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    id="confirm-approve-spend-btn"
                    className="btn-primary"
                    disabled={isAuthorizing}
                    style={{ padding: '8px 16px', fontSize: '13px', fontWeight: 600 }}
                  >
                    {isAuthorizing ? 'Authorizing...' : 'Approve Spend'}
                  </button>
                </div>
              </form>
            )}

            {approvalResult && (
              <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: '12px' }}>
                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => setIsSpendModalOpen(false)}
                  style={{ padding: '8px 16px', fontSize: '13px' }}
                >
                  Close Dialog
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      <section className="section-card" aria-labelledby="search-index-heading" aria-busy={indexBusy !== null}>
        <div className="section-header" style={{ flexWrap: 'wrap', gap: '12px' }}>
          <div>
            <h2 className="section-title" id="search-index-heading">Local search index</h2>
            <div className="state-desc">Search verified evidence and saved job descriptions.</div>
          </div>
          <button type="button" className="btn-secondary" onClick={handleRebuildIndex} disabled={indexBusy !== null}>
            Rebuild search index
          </button>
        </div>
        {indexBusy && <p role="status">{indexBusy === 'rebuilding' ? 'Rebuilding search index…' : 'Loading search index…'}</p>}
        {indexError && <p role="alert">{indexError}</p>}
        {indexRebuilt && <p role="status">Search index rebuilt.</p>}
        {indexCounts && <p>{indexCounts.facts} evidence facts and {indexCounts.jobs} job descriptions indexed.</p>}
      </section>

      {/* Grounded Evidence Q&A Section */}
      <div className="section-card">
        <div className="section-header" style={{ marginBottom: '12px' }}>
          <h2 className="section-title" style={{ fontSize: '16px', fontWeight: 600 }}>
            🔍 Grounded Candidate Evidence Q&amp;A
          </h2>
          <span className="badge badge-info" style={{ fontSize: '11px', padding: '3px 8px' }}>
            Evidence-Bounded (Candidate-Truth-Protected)
          </span>
        </div>
        <p style={{ color: 'var(--color-text-secondary, #64748b)', fontSize: '13px', margin: '0 0 14px 0' }}>
          Ask questions about the candidate facts and evidence stored in this workspace.
        </p>

        <form onSubmit={handleAsk}>
          <div style={{ display: 'flex', gap: '8px' }}>
            <input
              id="ai-qa-input"
              className="form-control"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. What database technologies and architectures are verified in my candidate facts?"
              style={{ flex: 1, padding: '8px 12px', fontSize: '13px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
            />
            <button
              type="submit"
              id="ai-qa-submit-btn"
              className="btn-primary"
              disabled={isAsking || !question.trim()}
              style={{ padding: '8px 18px', fontSize: '13px', fontWeight: 600 }}
            >
              {isAsking ? 'Querying...' : 'Ask Grounded Q&A'}
            </button>
          </div>
        </form>

        {answerError && <p role="alert">{answerError}</p>}
        {answer && (
          <div style={{ marginTop: '16px', padding: '14px', background: '#f8fafc', border: '1px solid var(--color-border, #e2e8f0)', borderRadius: '6px' }}>
            <h3 style={{ fontSize: '13px', fontWeight: 600, margin: '0 0 6px 0' }}>
              {answer.source === 'ANSWER_BANK' ? 'Answer Bank response' : 'Suggested answer'}
            </h3>
            <div style={{ fontSize: '13px', lineHeight: '1.6', color: '#1e293b' }}>
              {answer.answer || 'No answer is supported by the available evidence.'}
            </div>
            {answer.verification_warning && <p role="status">{answer.verification_warning}</p>}
            {Boolean(answer.evidence_gaps?.length) && (
              <ul aria-label="Evidence gaps">
                {answer.evidence_gaps?.map(gap => <li key={gap}>{gap}</li>)}
              </ul>
            )}
            {answer.provenance.length > 0 && (
              <details>
                <summary>Evidence references ({answer.provenance.length})</summary>
                <ul>
                  {answer.provenance.map((item) => (
                    <li key={`${item.fact_id}:${item.document_version_id}:${item.byte_start}:${item.byte_end}`}>
                      Document version {item.document_version_id}, bytes {item.byte_start} to {item.byte_end}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </div>
    </main>
  );
};
