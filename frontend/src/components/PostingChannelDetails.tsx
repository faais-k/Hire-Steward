import { useEffect, useState } from 'react';
import { api, type JobDetail } from '../api/client';
import { SourceCapabilityList } from './SourceCapabilityList';

const identityLabels = {
  VERIFIED: 'The original posting identity is verified.',
  POSSIBLE: 'Possible duplicate — review the original posting.',
  REJECTED: 'The posting identifiers conflict. Review the original source.',
  UNRESOLVED: 'This posting does not yet have a verified identity.',
};

type Result = { state: 'loading' | 'failed' } | { state: 'ready'; detail: JobDetail };

export function PostingChannelDetails({ postingId }: { postingId: string }) {
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState<Result>({ state: 'loading' });
  useEffect(() => {
    if (!request) return undefined;
    const controller = new AbortController();
    api.getJob(postingId, controller.signal).then(detail => {
      if (!controller.signal.aborted) setResult({ state: 'ready', detail });
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ state: 'failed' });
    });
    return () => controller.abort();
  }, [postingId, request]);

  const load = () => {
    setResult({ state: 'loading' });
    setRequest(previous => previous + 1);
  };
  const identity = result.state === 'ready' ? result.detail.job_identity : undefined;
  return (
    <section className="section-card" aria-label="Source and channel details">
      <button type="button" className="btn-secondary" aria-expanded={request > 0} aria-controls="prep-channel-details"
        disabled={request > 0 && result.state === 'loading'} onClick={load}>
        {request === 0 ? 'Show source and channel details' : 'Refresh source and channel details'}
      </button>
      <div id="prep-channel-details" hidden={request === 0}>
        {result.state === 'loading' && request > 0 && <p role="status">Loading source and channel details…</p>}
        {result.state === 'failed' && <p role="alert">Could not check the source and channels. Refresh to try again.</p>}
        {result.state === 'ready' && (
          <>
            <p>{identity ? identityLabels[identity.state] : 'Posting identity details are unavailable.'}</p>
            {identity?.state === 'VERIFIED' && <p>{identity.provider} / {identity.region} / {identity.tenant} / {identity.native_posting_id}</p>}
            {identity?.verified_match_id && <p>A verified source observation matches the supplied link. Review both posting records.</p>}
            {result.detail.capabilities?.length
              ? <SourceCapabilityList items={result.detail.capabilities} />
              : <p>Channel details are unavailable for this posting.</p>}
          </>
        )}
      </div>
    </section>
  );
}
