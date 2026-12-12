import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { DeliveryConnection } from '../types';

const names = { GMAIL: 'Gmail', LEVER: 'Lever' };
const stateLabels: Record<DeliveryConnection['state'], string> = {
  AVAILABLE: 'Available for individually approved deliveries.',
  NOT_CONFIGURED: 'Set up the provider before enabling delivery.',
  REVOKED: 'Delivery paused in this workspace.',
  CONFIGURATION_CHANGED: 'Connection changed. Review its configuration before enabling delivery.',
};

export function DeliveryConnections() {
  const [rows, setRows] = useState<DeliveryConnection[]>();
  const [pending, setPending] = useState<DeliveryConnection>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    setError('');
    try {
      setRows(await api.getDeliveryConnections());
    } catch {
      setError('Could not load delivery connections.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, []);

  async function confirm() {
    if (!pending) return;
    const enabled = pending.state !== 'AVAILABLE';
    setLoading(true);
    setError('');
    try {
      const updated = await api.updateDeliveryConnection(pending, enabled);
      setRows(current => current?.map(row => row.provider === updated.provider ? updated : row));
      setPending(undefined);
    } catch {
      setError('Could not change delivery access. Refresh the connection status before trying again.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="section-card" aria-labelledby="delivery-connections-heading" aria-busy={loading}>
      <h2 className="section-title" id="delivery-connections-heading">Delivery connections</h2>
      {loading && !rows && <p role="status">Checking delivery connections…</p>}
      {error && <p role="alert">{error}</p>}
      {error && !loading && <button type="button" className="btn-secondary"
        onClick={() => { setPending(undefined); void load(); }}>
        Refresh delivery connections
      </button>}
      {rows?.map(row => {
        const name = names[row.provider];
        return (
          <div key={row.provider} style={{ marginBottom: '16px' }}>
            <h3>{name} {row.ownership === 'EMPLOYER' ? 'employer submission' : 'application email'}</h3>
            <p className="state-desc" role="status">{stateLabels[row.state]}</p>
            {row.provider === 'LEVER' && <p className="state-desc">An employer-issued credential must cover the exact site and posting. Review that scope in the submission preview.</p>}
            {row.state !== 'NOT_CONFIGURED' && (
              <button type="button" className="btn-secondary" disabled={loading || Boolean(pending)}
                onClick={() => setPending(row)}>
                {row.state === 'AVAILABLE' ? 'Pause' : 'Enable'} {name} delivery
              </button>
            )}
          </div>
        );
      })}
      {pending && <div role="group" aria-label="Confirm delivery access change">
        <p>{pending.state === 'AVAILABLE'
          ? 'Pause new deliveries from this workspace. Review any uncertain deliveries in Pipeline.'
          : 'Enable this connection for future individually approved deliveries.'}</p>
        <button type="button" className="btn-primary" disabled={loading} onClick={() => { void confirm(); }}>
          Confirm {pending.state === 'AVAILABLE' ? 'pause' : 'enable'}
        </button>{' '}
        <button type="button" className="btn-secondary" disabled={loading} onClick={() => setPending(undefined)}>
          Cancel connection change
        </button>
      </div>}
    </section>
  );
}
