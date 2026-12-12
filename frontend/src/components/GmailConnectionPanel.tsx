import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { GmailConnectionStatus } from '../types';

const LABELS: Record<GmailConnectionStatus['state'], string> = {
  not_configured: 'Google OAuth configuration is missing.', unavailable: 'Gmail configuration or token storage is unavailable.',
  connecting: 'Waiting for Google consent.', disconnected: 'Gmail is disconnected.',
  connect_failed: 'Google consent did not complete.', connected: 'Gmail authorization is connected.',
  expired: 'Gmail access expired. Hire-Steward can refresh the connection before an approved send.',
  revocation_pending: 'Google revocation is pending. Try revocation again.',
};

export function GmailConnectionPanel({ active }: { active: boolean }) {
  const [connection, setConnection] = useState<GmailConnectionStatus>();
  const [authorizationUrl, setAuthorizationUrl] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const perform = async (action: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update the Gmail connection.');
    } finally {
      setBusy(false);
    }
  };

  const refresh = async () => {
    const status = await api.getGmailConnection();
    setConnection(status);
    if (status.state !== 'connecting') setAuthorizationUrl(undefined);
  };

  useEffect(() => {
    if (active) void perform(refresh);
  }, [active]);

  const begin = () => { void perform(async () => {
    const { authorization_url } = await api.beginGmailConnection();
    const url = new URL(authorization_url);
    if (url.origin !== 'https://accounts.google.com' || url.pathname !== '/o/oauth2/v2/auth' || url.username || url.password) {
      throw new Error('The workspace returned an unsupported authorization address.');
    }
    setAuthorizationUrl(url.toString());
    await refresh();
  }); };

  const revoke = () => { void perform(async () => {
    setAuthorizationUrl(undefined);
    setConnection(await api.revokeGmailConnection());
  }); };

  const canConnect = connection?.state === 'disconnected' || connection?.state === 'connect_failed';
  const canRevoke = connection?.state === 'connected' || connection?.state === 'expired' || connection?.state === 'revocation_pending';
  return (
    <section className="section-card" aria-labelledby="gmail-connection-heading">
      <h2 className="section-title" id="gmail-connection-heading">Gmail connection</h2>
      <p className="state-desc">{connection?.send_available
        ? 'Application email requires a verified recipient and a separate message confirmation.'
        : 'Google consent connects the local app. The operator can enable application email separately.'}</p>
      <p role="status">{connection ? LABELS[connection.state] : 'Checking connection status…'}</p>
      {connection?.state === 'not_configured' && <p className="state-desc">Configure a Google OAuth desktop client in the operator’s private settings, then restart the workspace. Review and approve an exact recipient and message before sending.</p>}
      {error && <p role="alert">{error}</p>}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center' }}>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => { void perform(refresh); }}>Refresh Gmail status</button>
        {canConnect && <button type="button" className="btn-secondary" disabled={busy} onClick={begin}>Prepare Google sign-in</button>}
        {authorizationUrl && <a href={authorizationUrl} rel="noopener noreferrer" target="_blank">Open Google consent</a>}
        {canRevoke && <button type="button" className="btn-secondary" disabled={busy} onClick={revoke}>Revoke Gmail access</button>}
      </div>
    </section>
  );
}
