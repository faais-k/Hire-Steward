import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { api, type JobDetail } from '../api/client';
import type { JobPosting, TrackedApplication } from '../types';

const fitTiers: Record<string, string> = {
  Strong: 'STRONG_MATCH',
  Partial: 'PARTIAL_MATCH',
  Weak: 'WEAK_MATCH',
  'Insufficient evidence': 'INSUFFICIENT_DATA',
  Blocked: 'BLOCKED_OR_CONTRADICTED',
};

function tierLabel(tier?: string): string | undefined {
  return Object.keys(fitTiers).find((label) => fitTiers[label] === tier)
    ?? (tier === 'INSUFFICIENT_DATA' ? 'Insufficient data' : tier);
}

interface OpportunitiesViewProps {
  jobs: JobPosting[];
  trackedApplications: TrackedApplication[];
  selectedJobId: string | null;
  onSelectJob: (id: string) => void;
  onTrackJob: (jobId: string) => Promise<void>;
  searchQuery: string;
  candidateMode?: boolean;
  finder?: React.ReactNode;
  onPrepare?: (id: string) => void;
}

export const OpportunitiesView: React.FC<OpportunitiesViewProps> = ({
  jobs,
  trackedApplications,
  selectedJobId,
  onSelectJob,
  onTrackJob,
  searchQuery,
  candidateMode,
  finder,
  onPrepare,
}) => {
  const [selectedTier, setSelectedTier] = useState<string>('all');
  const [workplaceFilter, setWorkplaceFilter] = useState<string>('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [careerStage, setCareerStage] = useState('');
  const [targetOnly, setTargetOnly] = useState(false);
  const [page, setPage] = useState({ key: '', index: 0 });
  const [sortBy, setSortBy] = useState('');
  const [activeTab, setActiveTab] = useState<'assessment' | 'requirements' | 'description'>('assessment');
  const [isTracking, setIsTracking] = useState(false);
  const [searchResult, setSearchResult] = useState<{ key: string; items: JobPosting[]; total: number; error?: boolean }>();
  const [jobDetail, setJobDetail] = useState<{ id: string; detail?: JobDetail }>();
  const [mobileDetailOpen, setMobileDetailOpen] = useState(false);
  const backButton = useRef<HTMLButtonElement>(null);
  const lastResult = useRef<HTMLDivElement | null>(null);
  const returningToResults = useRef(false);

  const query = searchQuery.trim();
  const sortOrder = sortBy || (query ? 'relevance' : 'observed_desc');
  const filterKey = JSON.stringify([query, workplaceFilter, selectedTier, sortBy, sourceFilter, careerStage, targetOnly]);
  const pageIndex = page.key === filterKey ? page.index : 0;
  const searchKey = JSON.stringify([filterKey, pageIndex]);
  const currentSearch = searchResult?.key === searchKey ? searchResult : undefined;
  const serverResults = Boolean(query || candidateMode);

  useEffect(() => {
    if (!serverResults) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(async () => {
      try {
        const { items, total } = await api.getJobs({
          search: query,
          workplace: workplaceFilter,
          tier: fitTiers[selectedTier],
          sort: sortBy,
          includeFiltered: candidateMode && !targetOnly,
          source: sourceFilter,
          careerStage,
          activeOnly: candidateMode,
          offset: candidateMode ? pageIndex * 50 : undefined,
          signal: controller.signal,
        });
        if (!controller.signal.aborted) setSearchResult({ key: searchKey, items, total });
      } catch {
        if (!controller.signal.aborted) setSearchResult({ key: searchKey, items: [], total: 0, error: true });
      }
    }, 150);
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [query, workplaceFilter, selectedTier, sortBy, searchKey, jobs, candidateMode, serverResults, targetOnly, sourceFilter, careerStage, pageIndex]);

  const trackedJobIds = useMemo(() => {
    return new Set(trackedApplications.map((a) => a.job_posting_id));
  }, [trackedApplications]);

  const filteredJobs = useMemo(() => {
    if (serverResults) return currentSearch?.items ?? [];
    return jobs.filter((job) => {
      return (selectedTier === 'all' || tierLabel(job.match_tier) === selectedTier)
        && (!workplaceFilter || job.workplace_type === workplaceFilter);
    }).sort((a, b) => {
      if (sortOrder === 'observed_asc') return new Date(a.observed_at).getTime() - new Date(b.observed_at).getTime();
      if (sortOrder === 'score_desc') return (b.match_score ?? -1) - (a.match_score ?? -1);
      if (sortOrder === 'score_asc') return (a.match_score ?? 2) - (b.match_score ?? 2);
      return new Date(b.observed_at).getTime() - new Date(a.observed_at).getTime();
    });
  }, [jobs, serverResults, currentSearch, selectedTier, workplaceFilter, sortOrder]);

  const selectedJob = filteredJobs.find((job) => job.id === selectedJobId) ?? filteredJobs[0];
  const detailId = selectedJob?.id;
  const currentDetail = jobDetail?.id === detailId ? jobDetail : undefined;
  const assessment = currentDetail?.detail?.assessment;
  const gaps = assessment ? [...assessment.qualification_gaps, ...assessment.uncertainties] : [];
  const requirements = assessment
    ? [...assessment.required_evaluations, ...assessment.preferred_evaluations, ...assessment.structural_evaluations]
    : [];
  const postingUrl = currentDetail?.detail?.snapshot.canonical_url ?? selectedJob?.url;
  const officialApplication = currentDetail?.detail?.candidate_application_url;

  useEffect(() => {
    setMobileDetailOpen(false);
  }, [searchKey]);

  useLayoutEffect(() => {
    if (mobileDetailOpen) {
      backButton.current?.focus();
    } else if (returningToResults.current) {
      returningToResults.current = false;
      lastResult.current?.focus();
    }
  }, [mobileDetailOpen]);

  const openResult = (id: string, option: HTMLDivElement) => {
    onSelectJob(id);
    if (window.matchMedia?.('(max-width: 900px)').matches) {
      lastResult.current = option;
      setMobileDetailOpen(true);
    }
  };

  const handleResultKey = (event: React.KeyboardEvent<HTMLDivElement>, id: string, index: number) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      openResult(id, event.currentTarget);
      return;
    }
    const moves: Record<string, number> = {
      ArrowDown: Math.min(index + 1, filteredJobs.length - 1),
      ArrowUp: Math.max(index - 1, 0),
      Home: 0,
      End: filteredJobs.length - 1,
    };
    const nextIndex = moves[event.key];
    if (typeof nextIndex !== 'number') return;
    event.preventDefault();
    onSelectJob(filteredJobs[nextIndex].id);
    event.currentTarget.parentElement?.querySelectorAll<HTMLElement>('[role="option"]')[nextIndex]?.focus();
  };

  useEffect(() => {
    if (!detailId) return;
    const controller = new AbortController();
    async function loadDetail(id: string) {
      try {
        const detail = await api.getJob(id, controller.signal);
        if (!controller.signal.aborted) setJobDetail({ id, detail });
      } catch {
        if (!controller.signal.aborted) setJobDetail({ id });
      }
    }
    void loadDetail(detailId);
    return () => controller.abort();
  }, [detailId, jobs]);

  const isCurrentJobTracked = selectedJob ? trackedJobIds.has(selectedJob.id) : false;

  const handleTrackClick = async () => {
    if (!selectedJob || isCurrentJobTracked || isTracking) return;
    setIsTracking(true);
    try {
      await onTrackJob(selectedJob.id);
    } finally {
      setIsTracking(false);
    }
  };

  return (
    <main className={`workbench${mobileDetailOpen && selectedJob ? ' workbench-detail-open' : ''}`} id="workbench-view">
      <section className="jobs-pane" aria-label="Opportunities list">
        {finder}
        <div className="jobs-pane-header">
          <div className="jobs-count">
            <span id="total-visible" className="num">{currentSearch?.total ?? filteredJobs.length}</span> opportunities
          </div>
          <div className="tier-pills" role="group" aria-label="Filter by match tier">
            <button
              type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'all' ? 'active' : ''}`}
              data-tier="all"
              aria-pressed={selectedTier === 'all'}
              onClick={() => setSelectedTier('all')}
            >
              All
            </button>
            <button
              type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'Strong' ? 'active' : ''}`}
              data-tier="Strong"
              aria-pressed={selectedTier === 'Strong'}
              onClick={() => setSelectedTier(selectedTier === 'Strong' ? 'all' : 'Strong')}
            >
              Strong
            </button>
            <button
              type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'Partial' ? 'active' : ''}`}
              data-tier="Partial"
              aria-pressed={selectedTier === 'Partial'}
              onClick={() => setSelectedTier(selectedTier === 'Partial' ? 'all' : 'Partial')}
            >
              Partial
            </button>
            <button
              type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'Weak' ? 'active' : ''}`}
              data-tier="Weak"
              aria-pressed={selectedTier === 'Weak'}
              onClick={() => setSelectedTier(selectedTier === 'Weak' ? 'all' : 'Weak')}
            >
              Weak
            </button>
            <button
              type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'Blocked' ? 'active' : ''}`}
              data-tier="Blocked"
              aria-pressed={selectedTier === 'Blocked'}
              onClick={() => setSelectedTier(selectedTier === 'Blocked' ? 'all' : 'Blocked')}
            >
              Blocked
            </button>
            {candidateMode && <button type="button"
              className={`pill-btn tier-filter-pill ${selectedTier === 'Insufficient evidence' ? 'active' : ''}`}
              aria-pressed={selectedTier === 'Insufficient evidence'}
              onClick={() => setSelectedTier(selectedTier === 'Insufficient evidence' ? 'all' : 'Insufficient evidence')}>
              Insufficient evidence
            </button>}
          </div>
          <div className="jobs-filters-bar desk-filters">
            <select
              id="workplace-filter"
              className="form-input"
              style={{ padding: '4px 8px', fontSize: '12px', height: 'auto', width: 'auto' }}
              aria-label="Filter by workplace type"
              value={workplaceFilter}
              onChange={(e) => setWorkplaceFilter(e.target.value)}
            >
              <option value="">All Workplace Types</option>
              <option value="remote">Remote</option>
              <option value="hybrid">Hybrid</option>
              <option value="on_site">On-Site</option>
            </select>
            {candidateMode && <>
              <select className="form-input" aria-label="Filter by source" value={sourceFilter}
                onChange={event => setSourceFilter(event.target.value)}>
                <option value="">All sources</option>
                <option value="greenhouse">Greenhouse</option>
                <option value="ashby">Ashby</option>
                <option value="lever">Lever</option>
                <option value="manual_intake">Pasted postings</option>
              </select>
              <select className="form-input" aria-label="Filter by career stage" value={careerStage}
                onChange={event => setCareerStage(event.target.value)}>
                <option value="">All career stages</option>
                <option value="early">Early-career titles</option>
                <option value="experienced">Experienced titles</option>
                <option value="unspecified">Level unspecified</option>
              </select>
              <label><input type="checkbox" checked={targetOnly} onChange={event => setTargetOnly(event.target.checked)} /> Target roles only</label>
            </>}
            <select
              id="sort-select"
              className="form-input"
              style={{ padding: '4px 8px', fontSize: '12px', height: 'auto', width: 'auto' }}
              aria-label="Sort opportunities"
              value={sortOrder}
              onChange={(e) => setSortBy(e.target.value === 'relevance' ? '' : e.target.value)}
            >
              {query && <option value="relevance">Relevance</option>}
              <option value="observed_desc">Newest First</option>
              <option value="observed_asc">Oldest First</option>
              <option value="score_desc">Highest Match</option>
              <option value="score_asc">Lowest Match</option>
              {candidateMode && <>
                <option value="required_desc">Mandatory requirements covered</option>
                <option value="confidence_desc">Highest evidence confidence</option>
                <option value="published_desc">Most recently published</option>
              </>}
            </select>
          </div>
        </div>

        <div id="jobs-container" className="jobs-list" role="listbox" aria-label="Select an opportunity to review">
          {serverResults && !currentSearch ? (
            <div className="state-box" role="status">Searching opportunities…</div>
          ) : currentSearch?.error ? (
            <div className="state-box" role="alert">Search is unavailable. Try changing your query or filters.</div>
          ) : filteredJobs.length === 0 ? (
            <div className="state-box">
              <div className="state-title">No Opportunities Found</div>
              <div className="state-desc">Try adjusting your search query, clearing filters, or adding a new job listing.</div>
            </div>
          ) : (
            filteredJobs.map((job, index) => {
              const isSelected = selectedJob?.id === job.id;
              const isTracked = trackedJobIds.has(job.id);
              const tier = tierLabel(job.match_tier);

              return (
                <div
                  key={job.id}
                  className={`job-card ${isSelected ? 'selected' : ''}`}
                  data-id={job.id}
                  role="option"
                  aria-selected={isSelected}
                  tabIndex={isSelected ? 0 : -1}
                  onClick={(event) => openResult(job.id, event.currentTarget)}
                  onKeyDown={(event) => handleResultKey(event, job.id, index)}
                >
                  <div className="job-card-header">
                    <div>
                      <h3 className="job-title">{job.title}</h3>
                      <div className="job-company">{job.employer_name}</div>
                    </div>
                    <div style={{ textAlign: 'right' }}>
                      {tier && <span className={`badge tier-badge tier-${tier.toLowerCase().replaceAll(' ', '-')}`}>{tier}</span>}
                      <div className="job-score" style={{ fontSize: '11px', color: 'var(--jp-text-muted)', marginTop: '2px' }}>
                        {job.match_score === undefined ? 'Fit unavailable' : `${Math.round(job.match_score * 100)}% Fit`}
                      </div>
                    </div>
                  </div>

                  <div className="job-meta">
                    {job.location && <span>{job.location}</span>}
                    {job.workplace_type && <span>{job.workplace_type.replaceAll('_', ' ')}</span>}
                    {candidateMode && job.targeting_status === 'FILTERED_OUT' && <span>Outside saved roles</span>}
                    {isTracked && <span className="badge badge-success">Tracked</span>}
                  </div>
                </div>
              );
            })
          )}
        </div>
        {candidateMode && currentSearch && currentSearch.total > 50 && <div className="desk-filters jobs-pagination" aria-label="Results pages">
          <button type="button" className="btn-secondary" disabled={pageIndex === 0}
            onClick={() => setPage({ key: filterKey, index: pageIndex - 1 })}>Previous</button>
          <span>{pageIndex * 50 + 1}–{Math.min((pageIndex + 1) * 50, currentSearch.total)} of {currentSearch.total}</span>
          <button type="button" className="btn-secondary" disabled={(pageIndex + 1) * 50 >= currentSearch.total}
            onClick={() => setPage({ key: filterKey, index: pageIndex + 1 })}>Next</button>
        </div>}
      </section>

      <section className="detail-pane" id="detail-pane" aria-label="Opportunity details and match explanation">
        {mobileDetailOpen && <button
          type="button"
          className="btn-secondary mobile-back-btn"
          ref={backButton}
          onClick={() => {
            returningToResults.current = true;
            setMobileDetailOpen(false);
          }}
        >Back to opportunities</button>}
        {!selectedJob ? (
          <div className="state-box" style={{ marginTop: '60px' }}>
            <div className="state-title">Select an Opportunity</div>
            <div className="state-desc">Select a job posting from the list to inspect its requirements, deterministic evidence coverage, and qualification gaps.</div>
          </div>
        ) : (
          <div className="detail-content">
            <div className="detail-header">
              <div className="detail-header-info">
                <h2 className="detail-title">{selectedJob.title}</h2>
                <div className="detail-company">{selectedJob.employer_name}</div>
                <div className="detail-meta">
                  {selectedJob.location && <span>{selectedJob.location}</span>}
                  {selectedJob.workplace_type && <span>{selectedJob.workplace_type.replaceAll('_', ' ')}</span>}
                  {candidateMode && selectedJob.source_name && <span>Source: {selectedJob.source_name.replaceAll('_', ' ')}</span>}
                  {candidateMode && currentDetail?.detail?.snapshot.level && <span>{currentDetail.detail.snapshot.level}</span>}
                  {candidateMode && selectedJob.targeting_status === 'FILTERED_OUT' && <span>Outside saved role policy</span>}
                  {candidateMode && selectedJob.observed_at && <time dateTime={selectedJob.observed_at}>Observed {new Date(selectedJob.observed_at).toLocaleDateString()}</time>}
                  {postingUrl && /^https?:\/\//i.test(postingUrl) && (
                    <a href={postingUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--jp-primary)' }}>
                      Original Posting ↗
                    </a>
                  )}
                </div>
              </div>

              <div className="detail-header-actions">
                {selectedJob.match_score !== undefined && (
                  <span className="badge match-score-badge" style={{ fontSize: '14px', padding: '6px 12px' }}>
                    {Math.round(selectedJob.match_score * 100)}% {candidateMode ? 'Compatibility' : 'Match'}
                  </span>
                )}
                {candidateMode && onPrepare && <button type="button" className="btn-primary" onClick={() => onPrepare(selectedJob.id)}>
                  Prepare application
                </button>}
                {candidateMode && officialApplication && /^https:\/\//i.test(officialApplication) && (
                  <a className="btn-secondary" href={officialApplication} target="_blank" rel="noopener noreferrer">Open official application</a>
                )}
                <button
                  type="button"
                  id="detail-track-job-btn"
                  className={isCurrentJobTracked ? 'btn-secondary' : 'btn-primary'}
                  onClick={handleTrackClick}
                  disabled={isCurrentJobTracked || isTracking}
                >
                  {isCurrentJobTracked ? 'In Pipeline' : isTracking ? 'Tracking...' : 'Track Opportunity'}
                </button>
              </div>
            </div>

            <div className="detail-tabs">
              <button
                type="button"
                className={`tab-btn ${activeTab === 'assessment' ? 'active' : ''}`}
                onClick={() => setActiveTab('assessment')}
              >
                Match Assessment
              </button>
              <button
                type="button"
                className={`tab-btn ${activeTab === 'requirements' ? 'active' : ''}`}
                onClick={() => setActiveTab('requirements')}
              >
                Requirements &amp; Facts
              </button>
              <button
                type="button"
                className={`tab-btn ${activeTab === 'description' ? 'active' : ''}`}
                onClick={() => setActiveTab('description')}
              >
                Full Job Description
              </button>
            </div>

            <div className="detail-body" style={{ padding: '20px' }}>
              {!currentDetail && <p role="status">Loading opportunity details…</p>}
              {currentDetail && !currentDetail.detail && <p role="alert">Opportunity details are unavailable.</p>}
              {Boolean(currentDetail?.detail?.possible_reposts?.length) && (
                <section aria-label="Possible duplicate postings">
                  <h3>Possible repost</h3>
                  <p>Another board lists the same employer, title and location with a similar description. Check the requisitions before applying.</p>
                  <ul>
                    {currentDetail?.detail?.possible_reposts?.map(repost => (
                      <li key={repost.posting_id}>
                        {repost.source_name} · {Math.round(repost.description_similarity * 100)}% description overlap
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {activeTab === 'assessment' && assessment && (
                <div>
                  <p>{assessment.overall_explanation || 'No assessment summary is available.'}</p>
                  {assessment.heuristic_notice && <p>{assessment.heuristic_notice}</p>}
                  {candidateMode && assessment.confidence_level && <p>Evidence confidence <strong>{assessment.confidence_level.toLowerCase().replaceAll('_', ' ')}</strong>{' · '}{assessment.required_evaluations.filter(item => item.status === 'MET').length} of {assessment.required_evaluations.length} extracted mandatory requirements supported</p>}
                  {gaps.length > 0 && (
                    <>
                      <h4>Uncertainties &amp; Evidence Gaps</h4>
                      <ul style={{ paddingLeft: '20px' }}>
                        {gaps.map((gap, index) => (
                          <li key={index}>{gap}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              )}

              {activeTab === 'requirements' && assessment && (
                <div>
                  <h4>Extracted Posting Requirements</h4>
                  {requirements.length === 0 ? (
                    <p>No structured requirements were extracted from this posting.</p>
                  ) : (
                    <ul style={{ paddingLeft: '20px' }}>
                      {requirements.map((evaluation) => (
                        <li key={evaluation.requirement_id}>
                          <strong>{evaluation.text}</strong>
                          <div>{evaluation.status.toLowerCase().replaceAll('_', ' ')}</div>
                          {evaluation.explanation && <div>{evaluation.explanation}</div>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {activeTab === 'description' && currentDetail?.detail && (
                <div style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', lineHeight: '1.6', fontSize: '14px' }}>
                  {currentDetail.detail.snapshot.description_plain || 'No posting description is available.'}
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </main>
  );
};
