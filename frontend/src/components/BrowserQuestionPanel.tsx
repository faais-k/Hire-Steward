import { useEffect, useId, useState } from 'react';
import { api } from '../api/client';
import type { BrowserQuestionReview } from '../types';

function QuestionAnswer({ planId, review, onSaved }: {
  planId: string; review: BrowserQuestionReview; onSaved: (review: BrowserQuestionReview) => void;
}) {
  const id = useId();
  const [answer, setAnswer] = useState(review.answer ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function save() {
    setBusy(true);
    setError('');
    try {
      const { channel, form_sha256, revision } = review;
      onSaved(await api.saveBrowserQuestion(planId, { channel, form_sha256, revision, answer }));
    } catch {
      setError('Reinspect the current employer form before saving this answer. Check that the packet permission is still active.');
    } finally {
      setBusy(false);
    }
  }

  return <fieldset>
    <legend>{review.channel === 'MANAGED_BROWSER' ? 'Managed browser' : 'Chrome assistant'}</legend>
    <p style={{ overflowWrap: 'anywhere' }}>{review.question}</p>
    {review.editable ? <>
      <label htmlFor={id}>Your answer for this application</label>
      <textarea id={id} className="form-input" value={answer} maxLength={2000} disabled={busy}
        onChange={event => setAnswer(event.target.value)} />
      <button type="button" className="btn-secondary" disabled={busy || answer === (review.answer ?? '')}
        onClick={() => void save()}>Save browser answer locally</button>
      {review.answer && <p role="status">Saved for this form. Check the current official form before transferring your answer.</p>}
    </> : <p>Review and answer this question yourself on the employer site.</p>}
    {error && <p role="alert">{error}</p>}
  </fieldset>;
}

export function BrowserQuestionPanel({ planId, refresh }: { planId: string; refresh: number }) {
  const heading = useId();
  const [reviews, setReviews] = useState<BrowserQuestionReview[]>([]);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const delivery = await api.getBrowserDelivery(planId);
        if (active) {
          setReviews(delivery.question_reviews ?? []);
          setError(false);
        }
      } catch {
        if (active) setError(true);
      }
    })();
    return () => { active = false; };
  }, [planId, refresh]);

  if (!reviews.length && !error) return null;
  return <section aria-labelledby={heading}>
    <h3 id={heading}>Employer questions · Needs Action</h3>
    <p>Use the Answer Bank separately if you want to consent to reuse. Approve a fresh packet before a browser can release that answer.</p>
    {error && <p role="alert">Could not refresh the saved employer questions. Reopen Handoff to check the current form.</p>}
    {reviews.map(review => <QuestionAnswer key={`${review.channel}:${review.form_sha256}:${review.revision}`}
      planId={planId} review={review} onSaved={saved => setReviews(previous =>
        previous.map(item => item.channel === saved.channel ? saved : item))} />)}
  </section>;
}
