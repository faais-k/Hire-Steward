import { useEffect, useState, type FormEvent } from 'react';
import { api, type StandingLeverAuthority, type StandingLeverStatus } from '../api/client';

export function StandingLeverPanel() {
  const [status, setStatus] = useState<StandingLeverStatus>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [site, setSite] = useState('');
  const [cap, setCap] = useState('5');
  const [fit, setFit] = useState('80');
  const [days, setDays] = useState('7');
  const [consent, setConsent] = useState(false);

  async function refresh() {
    setStatus(await api.getStandingLever());
  }

  useEffect(() => {
    void refresh().catch(() => setError('Standing authorization status could not be loaded.'));
  }, []);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await action();
      await refresh();
    } catch (failure) {
      const detail = failure instanceof Error ? failure.message : 'Request failed.';
      setError(`${detail} Refresh the authorization before trying again.`);
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!consent || !status?.enabled || !status.configured) return;
    void perform(async () => {
      await api.configureStandingLever({
        site, expected_revision: status.authorities.find(row => row.site === site)?.revision ?? 0,
        daily_cap: Number(cap), minimum_fit: Number(fit) / 100, days: Number(days),
      });
      setConsent(false);
    });
  }

  const change = (row: StandingLeverAuthority, state: StandingLeverAuthority['state']) => {
    void perform(async () => { await api.changeStandingLever(row, state); });
  };

  return (
    <details className="section-card">
      <summary>Standing authorization for Lever</summary>
      <p>Allows automatic Lever delivery after you approve a matching campaign packet. The posting must have an employer-authorized API contract.</p>
      {error && <p role="alert">{error}</p>}
      {!status && !error && <p role="status">Loading standing authorization…</p>}
      {status && (!status.enabled || !status.configured) && (
        <p role="status">Standing delivery requires an enabled workstation and an authorized Lever site and posting contract.</p>
      )}
      <button type="button" className="btn-secondary" disabled={busy} onClick={() => void perform(async () => {})}>
        Refresh standing authorization
      </button>
      {status?.authorities.map(row => {
        const expires = new Date(row.expires_at);
        const expired = expires.getTime() <= Date.now();
        return (
          <section key={row.id} aria-label={`Lever authorization for ${row.site}`}>
            <p><b>{row.site}</b> · {expired ? 'Expired' : row.state.toLowerCase()} · {row.used_today}/{row.daily_cap} reservations today</p>
            <p>Minimum fit {Math.round(row.minimum_fit * 100)}%. Expires {expires.toLocaleString()}.</p>
            {row.state === 'ACTIVE' && <button type="button" disabled={busy} onClick={() => change(row, 'PAUSED')}>Pause authorization</button>}
            {row.state === 'PAUSED' && !expired && status.enabled && (
              <button type="button" disabled={busy} onClick={() => change(row, 'ACTIVE')}>Resume authorization</button>
            )}
            {row.state !== 'REVOKED' && <button type="button" disabled={busy} onClick={() => change(row, 'REVOKED')}>Revoke authorization</button>}
          </section>
        );
      })}
      {status?.enabled && status.configured && (
        <form onSubmit={save} onChange={() => { if (consent) setConsent(false); }}>
          <label>Approved Lever site <input required pattern="[a-z0-9][a-z0-9_-]{0,127}" value={site} onChange={event => setSite(event.target.value)} /></label>
          <label>Daily limit <input type="number" required min="1" max="25" value={cap} onChange={event => setCap(event.target.value)} /></label>
          <label>Minimum job fit (%) <input type="number" required min="0" max="100" value={fit} onChange={event => setFit(event.target.value)} /></label>
          <label>Duration in days <input type="number" required min="1" max="30" value={days} onChange={event => setDays(event.target.value)} /></label>
          <p>The request sends your name, email, reviewed résumé PDF, and reviewed cover letter to api.lever.co for this site. Questions and legal declarations require handoff.</p>
          <label onChange={event => event.stopPropagation()}>
            <input type="checkbox" checked={consent} onChange={event => setConsent(event.target.checked)} />
            Authorize these disclosures and automatic delivery for matching approved packets
          </label>
          <button type="submit" className="btn-primary" disabled={busy || !consent}>Save standing authorization</button>
        </form>
      )}
    </details>
  );
}
