import { useId, useState } from 'react';
import { api } from '../api/client';
import type { EmployerApplicationQuestions } from '../types';

const SOURCE_ERRORS: Record<string, string> = {
  LIVE_DISCOVERY_DISABLED: 'Enable live discovery for this approved employer board to load its form.',
  SOURCE_BOARD_NOT_ALLOWED: 'The operator has not allowed this employer board.',
  SOURCE_POSTING_CHANGED: 'The posting changed. Open the current opportunity before loading its form again.',
  SOURCE_POSTING_NOT_OBSERVED: 'Sync the approved employer board to verify the current posting first.',
  RATE_LIMIT_EXCEEDED: 'Greenhouse is rate-limited. Try again later.',
  MANUAL_ACTION_REQUIRED: 'Greenhouse blocked automated access. Use the employer’s official portal.',
};

export function EmployerQuestionsPanel({ postingId }: { postingId: string }) {
  const [result, setResult] = useState<EmployerApplicationQuestions>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const headingId = useId();

  const load = async () => {
    setBusy(true);
    setError('');
    setResult(undefined);
    try {
      setResult(await api.loadGreenhouseApplicationQuestions(postingId));
    } catch (failure) {
      const code = failure instanceof Error ? failure.message : '';
      setError(SOURCE_ERRORS[code] ?? 'Could not verify the employer’s current form. Review it during manual handoff.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby={headingId} style={{ marginTop: '16px' }}>
      <h3 id={headingId}>Greenhouse application form</h3>
      <p className="state-desc">Read the employer’s current questions before manual handoff.</p>
      <button className="btn-secondary" type="button" disabled={busy} onClick={() => { void load(); }}>
        {busy ? 'Loading employer questions…' : 'Load employer questions'}
      </button>
      {error && <p role="alert">{error}</p>}
      {result && (
        <div>
          <p role="status">Observed {new Date(result.observed_at).toLocaleString()}. {result.review_required ? 'Review required.' : 'No questions flagged for review.'}</p>
          {result.data_consent_review_required && <p>Review the employer’s data consent terms separately.</p>}
          {result.questions.length === 0 && <p>The employer returned no application questions.</p>}
          <ul>
            {result.questions.map((question, index) => (
              <li key={index} style={{ overflowWrap: 'anywhere' }}>
                <strong>{question.label}</strong>{question.required ? ' · Required' : ' · Optional'}
                {question.review_required && ' · Review before sharing'}
                {question.fields.map(field => field.options.length > 0 && <p key={field.name}>{field.options.join(', ')}</p>)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
