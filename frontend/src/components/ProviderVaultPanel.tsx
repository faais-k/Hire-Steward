import { useState } from 'react';
import { api } from '../api/client';
import type { CheckableAiProvider } from '../types';

export function ProviderVaultPanel({ onSaved }: { onSaved: () => Promise<void> }) {
  const [provider, setProvider] = useState<CheckableAiProvider>('ollama');
  const [key, setKey] = useState('');
  const [model, setModel] = useState('');
  const [baseUrl, setBaseUrl] = useState('http://127.0.0.1:11434');
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const local = provider === 'ollama';

  async function save(removeKey = false) {
    setBusy(true);
    setStatus('');
    setError('');
    try {
      await api.saveProviderVault(local ? { provider, base_url: baseUrl, model } : (
        removeKey ? { provider, remove_key: true } : { provider, api_key: key }
      ));
      setStatus(removeKey ? 'Saved credential cleared.' : 'Configuration saved. Check its connection below.');
      await onSaved();
    } catch {
      setError('Settings could not be saved. Check the vault setup, the selected model, and launcher overrides.');
    } finally {
      setKey('');
      setBusy(false);
    }
  }

  async function checkModel() {
    setBusy(true);
    setStatus('');
    setError('');
    try {
      const result = await api.checkOllamaInference();
      setStatus(`Local inference verified with ${result.model}.`);
    } catch {
      setError('Local inference could not be verified. Start the installed Ollama model with cloud disabled.');
    } finally {
      setBusy(false);
    }
  }

  return <form onSubmit={event => { event.preventDefault(); void save(); }}>
    <fieldset disabled={busy} className="section-card">
      <legend>Private provider settings</legend>
      <label htmlFor="vault-provider">Provider</label>
      <select id="vault-provider" className="form-input" value={provider} onChange={event => {
        setProvider(event.target.value as CheckableAiProvider);
        setKey(''); setStatus(''); setError('');
      }}>
        <option value="ollama">Ollama</option>
        <option value="groq">Groq</option>
        <option value="gemini">Gemini</option>
        <option value="openai">OpenAI</option>
        <option value="anthropic">Anthropic</option>
      </select>
      {local ? <>
        <label htmlFor="vault-endpoint">Local Ollama URL</label>
        <input className="form-input" id="vault-endpoint" required value={baseUrl} onChange={event => setBaseUrl(event.target.value)} />
        <label htmlFor="vault-model">Installed model tag</label>
        <input className="form-input" id="vault-model" required maxLength={150} value={model} onChange={event => setModel(event.target.value)} />
        <p>Use a local Ollama server with cloud disabled. The test uses a short generic prompt and no candidate data.</p>
      </> : <>
        <label htmlFor="vault-key">New API key</label>
        <input className="form-input" id="vault-key" type="password" autoComplete="new-password" required
          maxLength={1024} value={key} onChange={event => setKey(event.target.value)} />
      </>}
      <button type="submit" className="btn-primary">Save private settings</button>{' '}
      {local ? <button type="button" className="btn-secondary" onClick={() => void checkModel()}>Test saved Ollama model</button>
        : <button type="button" className="btn-secondary" onClick={() => void save(true)}>Clear saved key</button>}
      {status && <p role="status">{status}</p>}
      {error && <p role="alert">{error}</p>}
    </fieldset>
  </form>;
}
