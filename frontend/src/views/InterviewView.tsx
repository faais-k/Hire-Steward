import React, { useState, useEffect, useMemo, useRef } from 'react';
import { api } from '../api/client';
import type {
  JobPosting,
  InterviewQuestion,
  InterviewEvaluationResult,
  PracticeSessionRecord,
} from '../types';

interface InterviewViewProps {
  jobs: JobPosting[];
  selectedJobId?: string | null;
  onSelectJob?: (id: string) => void;
  onSaveToAnswerBank?: (item: {
    category: string;
    question: string;
    answer: string;
    reuse_consent: boolean;
  }) => Promise<void>;
}

const CANONICAL_ROLES = [
  'AI Engineer',
  'AI Developer',
  'AI/backend',
  'Forward Deployed Engineer',
];

export const InterviewView: React.FC<InterviewViewProps> = ({
  jobs,
  selectedJobId: externalJobId,
  onSelectJob,
  onSaveToAnswerBank,
}) => {
  // Session Configuration State
  const [selectedRole, setSelectedRole] = useState<string>('AI Engineer');
  const [selectedCategory, setSelectedCategory] = useState<'technical' | 'behavioral' | 'situational'>('technical');
  const [selectedJobId, setSelectedJobId] = useState<string>(externalJobId || '');
  const [questions, setQuestions] = useState<InterviewQuestion[]>([]);
  const [activeQuestionIndex, setActiveQuestionIndex] = useState<number>(0);
  const [isLoadingQuestions, setIsLoadingQuestions] = useState<boolean>(false);
  const [showTips, setShowTips] = useState<boolean>(false);

  // Rehearsal & Stopwatch State
  const [candidateAnswer, setCandidateAnswer] = useState<string>('');
  const [timerSeconds, setTimerSeconds] = useState<number>(0);
  const [isTimerRunning, setIsTimerRunning] = useState<boolean>(false);
  const timerRef = useRef<number | null>(null);

  // Evaluation & Feedback State
  const [isEvaluating, setIsEvaluating] = useState<boolean>(false);
  const [evaluation, setEvaluation] = useState<InterviewEvaluationResult | null>(null);
  const [evalError, setEvalError] = useState<string | null>(null);
  const [saveSuccessMsg, setSaveSuccessMsg] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState<boolean>(false);

  // Session History State
  const [history, setHistory] = useState<PracticeSessionRecord[]>([]);
  const [historyError, setHistoryError] = useState(false);

  // Keep internal job ID synced with external prop
  useEffect(() => {
    if (externalJobId) {
      setSelectedJobId(externalJobId);
    }
  }, [externalJobId]);

  // Stopwatch interval management
  useEffect(() => {
    if (isTimerRunning) {
      timerRef.current = window.setInterval(() => {
        setTimerSeconds((prev) => prev + 1);
      }, 1000);
    } else if (timerRef.current) {
      clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isTimerRunning]);

  // Format elapsed seconds as MM:SS
  const formattedTime = useMemo(() => {
    const mins = Math.floor(timerSeconds / 60);
    const secs = timerSeconds % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }, [timerSeconds]);

  // Word count calculation
  const wordCount = useMemo(() => {
    return candidateAnswer.trim() ? candidateAnswer.trim().split(/\s+/).length : 0;
  }, [candidateAnswer]);

  // Fetch / Generate rehearsal questions
  const handleGenerateQuestions = async () => {
    setIsLoadingQuestions(true);
    setQuestions([]);
    setEvalError(null);
    setEvaluation(null);
    setCandidateAnswer('');
    setTimerSeconds(0);
    setIsTimerRunning(false);
    try {
      const res = await api.getInterviewQuestions({
        role: selectedRole,
        job_id: selectedJobId || undefined,
        category: selectedCategory,
        count: 4,
      });
      if (res.questions && res.questions.length > 0) {
        setQuestions(res.questions);
        setActiveQuestionIndex(0);
      }
    } catch (err: unknown) {
      setEvalError(err instanceof Error ? err.message : 'Failed to generate interview questions.');
    } finally {
      setIsLoadingQuestions(false);
    }
  };

  // Initial load on component mount
  useEffect(() => {
    handleGenerateQuestions();
    let active = true;
    api.getInterviewAttempts().then((attempts) => {
      if (active) {
        setHistory((current) => [
          ...current,
          ...attempts.filter((attempt) => !current.some((item) => item.id === attempt.id)),
        ].slice(0, 30));
      }
    }).catch(() => {
      if (active) setHistoryError(true);
    });
    return () => { active = false; };
  }, []);

  const activeQuestion = questions[activeQuestionIndex] || null;

  // Evaluate candidate answer
  const handleEvaluate = async () => {
    if (!activeQuestion) return;
    if (!candidateAnswer.trim()) {
      setEvalError('Please provide an answer to evaluate.');
      return;
    }
    setIsEvaluating(true);
    setEvalError(null);
    setIsTimerRunning(false);
    try {
      const res = await api.evaluateInterviewAnswer({
        question_id: activeQuestion.id,
        question_text: activeQuestion.text,
        category: activeQuestion.category,
        candidate_answer: candidateAnswer,
        role: selectedRole,
        job_id: selectedJobId || undefined,
        duration_seconds: Math.min(timerSeconds, 86400),
      });
      setEvaluation(res);

      const newRecord: PracticeSessionRecord = {
        id: res.attempt_id,
        question: activeQuestion,
        candidate_answer: candidateAnswer,
        evaluation: res,
        duration_seconds: Math.min(timerSeconds, 86400),
        word_count: wordCount,
        timestamp: res.timestamp,
      };
      setHistory((prev) => [newRecord, ...prev].slice(0, 30));
    } catch (err: unknown) {
      setEvalError(err instanceof Error ? err.message : 'Evaluation request failed.');
    } finally {
      setIsEvaluating(false);
    }
  };

  // Save current evaluated question and response to Answer Bank
  const handleSaveToAnswerBank = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!activeQuestion || !candidateAnswer.trim()) return;
    const reuseConsent = new FormData(event.currentTarget).has('reuseConsent');
    setIsSaving(true);
    setSaveSuccessMsg(null);
    try {
      const save = onSaveToAnswerBank ?? api.createAnswer;
      await save({
        category: activeQuestion.category,
        question: activeQuestion.text,
        answer: candidateAnswer,
        reuse_consent: reuseConsent,
      });
      setSaveSuccessMsg(reuseConsent ? 'Answer saved with reuse consent.' : 'Answer saved for private reference.');
      setTimeout(() => setSaveSuccessMsg(null), 4000);
    } catch (err: unknown) {
      setEvalError(err instanceof Error ? err.message : 'Failed to save to Answer Bank.');
    } finally {
      setIsSaving(false);
    }
  };

  const getScoreColor = (score: number) => {
    if (score >= 80) return '#10b981'; // Green
    if (score >= 60) return '#f59e0b'; // Amber
    return '#ef4444'; // Red
  };

  return (
    <div id="interview-view" className="view-container" style={{ padding: '24px', maxWidth: '1200px', margin: '0 auto' }}>
      {/* Top Header Card */}
      <div className="section-card" style={{ marginBottom: '20px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
          <div>
            <h1 className="section-title" style={{ fontSize: '20px', marginBottom: '4px' }}>
              🎯 Interview Preparation & Interactive Simulator
            </h1>
            <p style={{ color: 'var(--color-text-secondary, #64748b)', fontSize: '13px', margin: 0 }}>
              Practice realistic technical, behavioral, and situational interview scenarios with objective 4-criteria rubric evaluation and zero paid AI inference costs ($0.00).
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <span className="badge" style={{ backgroundColor: 'var(--color-bg-subtle, #f1f5f9)', color: 'var(--color-text-secondary, #475569)', fontSize: '12px', padding: '4px 8px' }}>
              Mode: Deterministic Offline Mock ($0.00)
            </span>
          </div>
        </div>
      </div>

      {/* Configuration Controls Bar */}
      <div className="section-card" style={{ marginBottom: '20px', padding: '16px' }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '16px', alignItems: 'end' }}>
          {/* Target Role Selector */}
          <div>
            <label htmlFor="interview-role-select" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
              Target Role
            </label>
            <select
              id="interview-role-select"
              className="form-control"
              value={selectedRole}
              onChange={(e) => setSelectedRole(e.target.value)}
              style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
            >
              {CANONICAL_ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>

          {/* Question Category Segmented Control */}
          <div>
            <label style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
              Interview Category
            </label>
            <div style={{ display: 'flex', gap: '4px', backgroundColor: 'var(--color-bg-subtle, #f1f5f9)', padding: '3px', borderRadius: '6px' }}>
              {(['technical', 'behavioral', 'situational'] as const).map((cat) => (
                <button
                  key={cat}
                  type="button"
                  id={`interview-cat-${cat}`}
                  onClick={() => setSelectedCategory(cat)}
                  className={`btn-segmented ${selectedCategory === cat ? 'active' : ''}`}
                  style={{
                    flex: 1,
                    padding: '6px 10px',
                    fontSize: '12px',
                    borderRadius: '4px',
                    border: 'none',
                    cursor: 'pointer',
                    backgroundColor: selectedCategory === cat ? 'var(--color-bg-card, #ffffff)' : 'transparent',
                    boxShadow: selectedCategory === cat ? '0 1px 2px rgba(0,0,0,0.05)' : 'none',
                    fontWeight: selectedCategory === cat ? 600 : 400,
                    textTransform: 'capitalize',
                  }}
                >
                  {cat}
                </button>
              ))}
            </div>
          </div>

          {/* Linked Opportunity (Optional Grounding) */}
          <div>
            <label htmlFor="interview-job-select" style={{ display: 'block', fontSize: '12px', fontWeight: 600, marginBottom: '6px' }}>
              Link to Opportunity (Grounding)
            </label>
            <select
              id="interview-job-select"
              className="form-control"
              value={selectedJobId}
              onChange={(e) => {
                setSelectedJobId(e.target.value);
                if (onSelectJob) onSelectJob(e.target.value);
              }}
              style={{ width: '100%', padding: '8px', borderRadius: '6px', border: '1px solid var(--color-border, #cbd5e1)' }}
            >
              <option value="">-- General Rehearsal (No specific job) --</option>
              {jobs.map((j) => (
                <option key={j.id} value={j.id}>
                  {j.title} ({j.employer_name})
                </option>
              ))}
            </select>
          </div>

          {/* Generate Questions Button */}
          <div>
            <button
              type="button"
              id="interview-generate-questions-btn"
              className="btn-primary"
              onClick={handleGenerateQuestions}
              disabled={isLoadingQuestions || isEvaluating || isSaving}
              style={{ width: '100%', padding: '8px 16px', height: '38px', display: 'flex', justifyContent: 'center', alignItems: 'center', gap: '8px' }}
            >
              {isLoadingQuestions ? 'Generating...' : '⚡ Refresh Questions'}
            </button>
          </div>
        </div>
      </div>

      {evalError && (
        <div style={{ backgroundColor: '#fee2e2', border: '1px solid #ef4444', color: '#991b1b', padding: '12px', borderRadius: '6px', marginBottom: '16px', fontSize: '13px' }}>
          ⚠️ {evalError}
        </div>
      )}

      {saveSuccessMsg && (
        <div style={{ backgroundColor: '#dcfce7', border: '1px solid #10b981', color: '#166534', padding: '12px', borderRadius: '6px', marginBottom: '16px', fontSize: '13px' }}>
          ✅ {saveSuccessMsg}
        </div>
      )}

      {/* Main Practice Workspace Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: evaluation ? '1fr 1fr' : '1fr', gap: '20px' }}>
        {/* Left Column: Question Card & Candidate Response Editor */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Question Card */}
          <div id="interview-question-card" className="section-card" style={{ padding: '20px' }}>
            {activeQuestion ? (
              <>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' }}>
                  <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                    <span className="badge" style={{ backgroundColor: 'var(--color-primary-light, #e0f2fe)', color: 'var(--color-primary, #0284c7)', fontSize: '11px', textTransform: 'uppercase', fontWeight: 600, padding: '3px 8px' }}>
                      {activeQuestion.category}
                    </span>
                    <span style={{ fontSize: '12px', color: 'var(--color-text-secondary, #64748b)' }}>
                      Question {activeQuestionIndex + 1} of {questions.length}
                    </span>
                  </div>
                  <div style={{ display: 'flex', gap: '4px' }}>
                    <button
                      type="button"
                      id="interview-prev-question-btn"
                      className="btn-secondary"
                      disabled={activeQuestionIndex === 0 || isEvaluating || isSaving}
                      onClick={() => {
                        setActiveQuestionIndex((prev) => Math.max(0, prev - 1));
                        setEvaluation(null);
                        setCandidateAnswer('');
                        setTimerSeconds(0);
                        setIsTimerRunning(false);
                      }}
                      style={{ padding: '4px 8px', fontSize: '12px' }}
                    >
                      ← Prev
                    </button>
                    <button
                      type="button"
                      id="interview-next-question-btn"
                      className="btn-secondary"
                      disabled={activeQuestionIndex >= questions.length - 1 || isEvaluating || isSaving}
                      onClick={() => {
                        setActiveQuestionIndex((prev) => Math.min(questions.length - 1, prev + 1));
                        setEvaluation(null);
                        setCandidateAnswer('');
                        setTimerSeconds(0);
                        setIsTimerRunning(false);
                      }}
                      style={{ padding: '4px 8px', fontSize: '12px' }}
                    >
                      Next →
                    </button>
                  </div>
                </div>

                <h2 id="interview-question-text" style={{ fontSize: '16px', lineHeight: '1.5', fontWeight: 600, color: 'var(--color-text-main, #0f172a)', margin: '0 0 16px 0' }}>
                  {activeQuestion.text}
                </h2>

                {/* Rubric Criteria Badges */}
                <div style={{ marginBottom: '12px' }}>
                  <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)', marginRight: '6px' }}>
                    Grading Rubrics:
                  </span>
                  <div style={{ display: 'inline-flex', flexWrap: 'wrap', gap: '6px' }}>
                    {activeQuestion.rubric_criteria?.map((crit) => (
                      <span key={crit} className="badge" style={{ fontSize: '10px', backgroundColor: 'var(--color-bg-subtle, #f1f5f9)', color: 'var(--color-text-secondary, #334155)', padding: '2px 6px' }}>
                        {crit}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Collapsible Strategy Tips */}
                {activeQuestion.tips && activeQuestion.tips.length > 0 && (
                  <div style={{ marginTop: '12px', borderTop: '1px solid var(--color-border, #e2e8f0)', paddingTop: '10px' }}>
                    <button
                      type="button"
                      id="interview-tips-btn"
                      onClick={() => setShowTips(!showTips)}
                      style={{ background: 'none', border: 'none', color: 'var(--color-primary, #0284c7)', fontSize: '12px', cursor: 'pointer', padding: 0, display: 'flex', alignItems: 'center', gap: '4px' }}
                    >
                      💡 {showTips ? 'Hide Interview Tips & Strategy' : 'Show Interview Tips & Strategy'}
                    </button>
                    {showTips && (
                      <ul style={{ margin: '8px 0 0 0', paddingLeft: '20px', fontSize: '12px', color: 'var(--color-text-secondary, #475569)', lineHeight: '1.6' }}>
                        {activeQuestion.tips.map((tip, idx) => (
                          <li key={idx}>{tip}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </>
            ) : (
              <div style={{ textAlign: 'center', padding: '30px', color: 'var(--color-text-secondary, #64748b)' }}>
                Click "Refresh Questions" to generate rehearsal interview questions.
              </div>
            )}
          </div>

          {/* Response Editor Card */}
          <div id="interview-editor-card" className="section-card" style={{ padding: '20px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px', flexWrap: 'wrap', gap: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                <span style={{ fontSize: '13px', fontWeight: 600 }}>Candidate Response</span>
                {/* Stopwatch Controls */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '6px', backgroundColor: 'var(--color-bg-subtle, #f8fafc)', padding: '3px 8px', borderRadius: '6px', border: '1px solid var(--color-border, #e2e8f0)' }}>
                  <span id="interview-timer-display" style={{ fontFamily: 'monospace', fontSize: '13px', fontWeight: 600 }}>
                    ⏱️ {formattedTime}
                  </span>
                  <button
                    type="button"
                    id="interview-timer-toggle"
                    onClick={() => setIsTimerRunning(!isTimerRunning)}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: '11px', color: isTimerRunning ? '#ef4444' : '#0284c7', padding: '2px 4px' }}
                  >
                    {isTimerRunning ? 'Pause' : 'Start'}
                  </button>
                  <button
                    type="button"
                    id="interview-timer-reset"
                    onClick={() => {
                      setIsTimerRunning(false);
                      setTimerSeconds(0);
                    }}
                    style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: '11px', color: '#64748b', padding: '2px 4px' }}
                  >
                    Reset
                  </button>
                </div>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <span id="interview-word-count" style={{ fontSize: '12px', color: 'var(--color-text-secondary, #64748b)' }}>
                  {wordCount} words
                </span>
              </div>
            </div>

            <textarea
              id="interview-answer-textarea"
              aria-label="Your practice answer"
              disabled={isEvaluating || isSaving}
              maxLength={12000}
              rows={9}
              className="form-control"
              value={candidateAnswer}
              onChange={(e) => {
                setCandidateAnswer(e.target.value);
                setEvaluation(null);
                setSaveSuccessMsg(null);
                if (!isTimerRunning && timerSeconds === 0 && e.target.value.length === 1) {
                  setIsTimerRunning(true);
                }
              }}
              placeholder="Type your rehearsal response here. For behavioral questions, structure your answer using STAR: Situation, Task, Action, Result. For technical questions, highlight architectural trade-offs, latency, and failure handling."
              style={{
                width: '100%',
                padding: '12px',
                borderRadius: '6px',
                border: '1px solid var(--color-border, #cbd5e1)',
                fontSize: '13px',
                lineHeight: '1.6',
                fontFamily: 'inherit',
                resize: 'vertical',
                boxSizing: 'border-box',
              }}
            />

            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '16px', flexWrap: 'wrap', gap: '8px' }}>
              <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                The practice rubric scores four criteria from 0 to 100 in total.
              </span>
              <button
                type="button"
                id="interview-evaluate-btn"
                className="btn-primary"
                onClick={handleEvaluate}
                disabled={isEvaluating || !candidateAnswer.trim()}
                style={{ padding: '8px 20px', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '8px' }}
              >
                {isEvaluating ? 'Evaluating Answer...' : '📊 Evaluate Answer'}
              </button>
            </div>
          </div>
        </div>

        {/* Right Column: Objective Scorecard & Rubric Breakdown */}
        {evaluation && (
          <div id="interview-scorecard" className="section-card" style={{ padding: '20px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '16px', borderBottom: '1px solid var(--color-border, #e2e8f0)', paddingBottom: '12px' }}>
              <div>
                <h3 style={{ margin: 0, fontSize: '16px', fontWeight: 600 }}>Objective Evaluation Scorecard</h3>
                <span style={{ fontSize: '11px', color: 'var(--color-text-secondary, #64748b)' }}>
                  Evaluated at {new Date(evaluation.timestamp).toLocaleTimeString()} · {evaluation.evaluation_mode}
                  {typeof evaluation.cost_usd === 'number' && ` ($${evaluation.cost_usd.toFixed(2)})`}
                </span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <div
                  style={{
                    width: '56px',
                    height: '56px',
                    borderRadius: '50%',
                    backgroundColor: 'var(--color-bg-subtle, #f8fafc)',
                    border: `4px solid ${getScoreColor(evaluation.score)}`,
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  <span style={{ fontSize: '16px', fontWeight: 700, color: getScoreColor(evaluation.score) }}>
                    {evaluation.score}
                  </span>
                  <span style={{ fontSize: '8px', color: '#64748b', textTransform: 'uppercase' }}>/100</span>
                </div>
              </div>
            </div>

            {/* 4 Dimension Score Bars */}
            <div style={{ marginBottom: '20px' }}>
              <span style={{ fontSize: '12px', fontWeight: 600, display: 'block', marginBottom: '8px' }}>
                Rubric Dimension Breakdown
              </span>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                {[
                  { key: 'technical_depth', label: 'Technical Depth', val: evaluation.category_scores.technical_depth || 0 },
                  { key: 'clarity_structure', label: 'Clarity & Structure', val: evaluation.category_scores.clarity_structure || 0 },
                  { key: 'relevance', label: 'Relevance to Role', val: evaluation.category_scores.relevance || 0 },
                  { key: 'evidence_grounding', label: 'Evidence Grounding', val: evaluation.category_scores.evidence_grounding || 0 },
                ].map((item) => (
                  <div key={item.key}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', marginBottom: '3px' }}>
                      <span style={{ fontWeight: 500 }}>{item.label}</span>
                      <span style={{ fontWeight: 600, color: 'var(--color-text-secondary, #475569)' }}>{item.val} / 25</span>
                    </div>
                    <div style={{ width: '100%', height: '8px', backgroundColor: 'var(--color-bg-subtle, #e2e8f0)', borderRadius: '4px', overflow: 'hidden' }}>
                      <div
                        style={{
                          width: `${(item.val / 25) * 100}%`,
                          height: '100%',
                          backgroundColor: item.val >= 20 ? '#10b981' : item.val >= 14 ? '#0284c7' : '#f59e0b',
                          borderRadius: '4px',
                          transition: 'width 0.4s ease',
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Strengths */}
            <div style={{ marginBottom: '16px' }}>
              <span style={{ fontSize: '12px', fontWeight: 600, color: '#166534', display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '6px' }}>
                ✅ Key Strengths
              </span>
              <ul id="interview-strengths-list" style={{ margin: 0, paddingLeft: '20px', fontSize: '12px', color: '#1e293b', lineHeight: '1.5' }}>
                {evaluation.strengths.map((str, idx) => (
                  <li key={idx} style={{ marginBottom: '4px' }}>{str}</li>
                ))}
              </ul>
            </div>

            {/* Improvement Gaps */}
            <div style={{ marginBottom: '16px' }}>
              <span style={{ fontSize: '12px', fontWeight: 600, color: '#991b1b', display: 'flex', alignItems: 'center', gap: '6px', marginBottom: '6px' }}>
                ⚠️ Areas for Improvement
              </span>
              <ul id="interview-gaps-list" style={{ margin: 0, paddingLeft: '20px', fontSize: '12px', color: '#1e293b', lineHeight: '1.5' }}>
                {evaluation.gaps.map((gap, idx) => (
                  <li key={idx} style={{ marginBottom: '4px' }}>{gap}</li>
                ))}
              </ul>
            </div>

            {/* Suggestions Box */}
            <div id="interview-suggestions-box" style={{ backgroundColor: 'var(--color-bg-subtle, #f8fafc)', border: '1px solid var(--color-border, #e2e8f0)', borderRadius: '6px', padding: '12px', marginBottom: '16px' }}>
              <span style={{ fontSize: '12px', fontWeight: 600, color: 'var(--color-primary, #0284c7)', display: 'block', marginBottom: '4px' }}>
                💡 Actionable Recommendations:
              </span>
              <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '12px', color: '#334155', lineHeight: '1.5' }}>
                {evaluation.suggestions.map((sug, idx) => (
                  <li key={idx}>{sug}</li>
                ))}
              </ul>
            </div>

            {/* Save to Answer Bank Action */}
            <form key={evaluation.attempt_id} onSubmit={handleSaveToAnswerBank} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '10px' }}>
              <label>
                <input type="checkbox" name="reuseConsent" disabled={isSaving} /> Allow this answer to be reused in application preparation
              </label>
              <button
                type="submit"
                id="interview-save-answer-btn"
                className="btn-secondary"
                disabled={isSaving}
                style={{ padding: '8px 16px', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}
              >
                {isSaving ? 'Saving...' : '💾 Save to Answer Bank'}
              </button>
            </form>
          </div>
        )}
      </div>

      {/* Practice Session History Table */}
      {historyError && <p role="status">Could not load saved interview attempts.</p>}
      {history.length > 0 && (
        <div className="section-card" style={{ marginTop: '24px' }}>
          <h3 className="section-title" style={{ fontSize: '14px', marginBottom: '12px' }}>
            Practice Session History ({history.length})
          </h3>
          <div style={{ overflowX: 'auto' }}>
            <table id="interview-history-table" style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--color-border, #e2e8f0)', textAlign: 'left', color: '#64748b' }}>
                  <th style={{ padding: '8px 12px' }}>Time</th>
                  <th style={{ padding: '8px 12px' }}>Category</th>
                  <th style={{ padding: '8px 12px' }}>Question Prompt</th>
                  <th style={{ padding: '8px 12px' }}>Duration</th>
                  <th style={{ padding: '8px 12px' }}>Words</th>
                  <th style={{ padding: '8px 12px' }}>Score</th>
                </tr>
              </thead>
              <tbody>
                {history.map((record) => (
                  <tr key={record.id} style={{ borderBottom: '1px solid var(--color-border, #f1f5f9)' }}>
                    <td style={{ padding: '8px 12px' }}>{new Date(record.timestamp).toLocaleString()}</td>
                    <td style={{ padding: '8px 12px' }}>
                      <span className="badge" style={{ fontSize: '10px', textTransform: 'uppercase' }}>
                        {record.question.category}
                      </span>
                    </td>
                    <td style={{ padding: '8px 12px', maxWidth: '350px' }}>
                      <details>
                        <summary>{record.question.text}</summary>
                        <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{record.candidate_answer}</p>
                      </details>
                    </td>
                    <td style={{ padding: '8px 12px' }}>{Math.floor(record.duration_seconds / 60)}m {record.duration_seconds % 60}s</td>
                    <td style={{ padding: '8px 12px' }}>{record.word_count}</td>
                    <td style={{ padding: '8px 12px' }}>
                      <span style={{ fontWeight: 700, color: getScoreColor(record.evaluation.score) }}>
                        {record.evaluation.score}/100
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
