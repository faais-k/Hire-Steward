import { useEffect, useId, useState } from 'react';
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
  const [pending, setPending] = useState<Record<string, string>>({});
  const headingId = useId();

  useEffect(() => {
    let active = true;
    void api.getGreenhouseQuestionReview(postingId).then(saved => {
      if (active) setResult(previous => previous ?? saved);
    }).catch(() => {});
    return () => { active = false; };
  }, [postingId]);

  const load = async () => {
    setBusy(true);
    setError('');
    setResult(undefined);
    try {
      setResult(await api.loadGreenhouseApplicationQuestions(postingId));
      setPending({});
    } catch (failure) {
      const code = failure instanceof Error ? failure.message : '';
      setError(SOURCE_ERRORS[code] ?? 'Could not verify the employer’s current form. Review it during manual handoff.');
    } finally {
      setBusy(false);
    }
  };

  async function save(index: number) {
    if (!result?.form_sha256 || !result.revision) return;
    setBusy(true);
    setError('');
    try {
      setResult(await api.saveGreenhouseQuestion(postingId, {
        form_sha256: result.form_sha256, revision: result.revision, index,
        answer: pending[index] ?? result.answers?.[index] ?? '',
      }));
    } catch (failure) {
      setError(failure instanceof Error && failure.message.includes('QUESTION_ANSWER_NOT_OFFERED')
        ? 'Choose one of the employer’s current options.'
        : 'That answer could not be saved. Load the current employer form before resuming review.');
    } finally {
      setBusy(false);
    }
  }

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
          {result.status === 'STALE' && <p role="status">Load the current employer form to resume saved question review.</p>}
          {result.status === 'NEEDS_ACTION' && <p role="status">Needs Action · Check the remaining questions and employer terms.</p>}
          {result.status === 'READY_FOR_HANDOFF' && <p role="status">Ready to review on the official site. Submit there yourself.</p>}
          {result.data_consent_review_required && <p>Review the employer’s data consent terms separately.</p>}
          {result.questions.length === 0 && <p>The employer returned no application questions.</p>}
          <ul>
            {result.questions.map((question, index) => {
              const editable = result.writable_questions?.includes(index);
              const choices = editable && question.fields[0]?.kind === 'multi_value_single_select'
                ? question.fields[0].options : undefined;
              const id = `${headingId}-${index}`;
              const value = pending[index] ?? result.answers?.[index] ?? '';
              const change = (answer: string) => setPending(previous => ({ ...previous, [index]: answer }));
              return (
              <li key={index} style={{ overflowWrap: 'anywhere' }}>
                <strong>{question.label}</strong>{question.required ? ' · Required' : ' · Optional'}
                {question.review_required && ' · Review before sharing'}
                {!choices && question.fields.map(field => field.options.length > 0 && <p key={field.name}>{field.options.join(', ')}</p>)}
                {editable && (
                  <div>
                    <label htmlFor={id}>Your answer for this posting</label>
                    {choices ? <select id={id} className="form-input" value={value} disabled={busy}
                      onChange={event => change(event.target.value)}>
                      <option value="">Select an answer</option>
                      {choices.map(choice => <option key={choice} value={choice}>{choice}</option>)}
                    </select> : <textarea id={id} className="form-input" maxLength={2000} disabled={busy}
                      value={value} onChange={event => change(event.target.value)} />}
                    <button type="button" className="btn-secondary" disabled={busy} onClick={() => void save(index)}>
                      Save answer locally
                    </button>
                    {result.answers?.[index] && <span> · Saved for this posting</span>}
                  </div>
                )}
              </li>
              );
            })}
          </ul>
        </div>
      )}
    </section>
  );
}
