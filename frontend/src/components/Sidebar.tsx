import React from 'react';

interface SidebarProps {
  currentView: string;
  onSelectView: (view: string) => void;
  isOpen: boolean;
  onClose: () => void;
  opportunitiesCount: number;
  pipelineCount: number;
  evidenceCount: number;
  profileScore: number;
  answersCount: number;
  workspaceMode?: 'controlled' | 'candidate';
}

export const Sidebar: React.FC<SidebarProps> = ({
  currentView,
  onSelectView,
  isOpen,
  onClose,
  opportunitiesCount,
  pipelineCount,
  evidenceCount,
  profileScore,
  answersCount,
  workspaceMode,
}) => {
  const candidateMode = workspaceMode === 'candidate';
  return (
    <>
      <aside
        className={`sidebar ${isOpen ? 'sidebar-open open' : ''}`}
        id="app-sidebar"
        aria-label="Application navigation"
        role={isOpen ? 'dialog' : undefined}
        aria-modal={isOpen || undefined}
        onKeyDown={(event) => {
          if (!isOpen || event.key !== 'Tab') return;
          const buttons = event.currentTarget.querySelectorAll('button');
          const first = buttons[0];
          const last = buttons[buttons.length - 1];
          if (event.shiftKey && event.target === first) {
            event.preventDefault();
            last?.focus();
          } else if (!event.shiftKey && event.target === last) {
            event.preventDefault();
            first?.focus();
          }
        }}
      >
        <div className="brand">
          <div className="brand-icon" aria-hidden="true">H</div>
          <div className="brand-name">Hire-Steward</div>
          <span className="scope-badge">{workspaceMode === 'controlled' ? 'Synthetic' : 'Local'}</span>
          {isOpen && (
            <button type="button" className="mobile-menu-btn" id="sidebar-close-btn" aria-label="Close navigation" onClick={onClose}>
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
                <path d="m4 4 8 8m0-8-8 8" />
              </svg>
            </button>
          )}
        </div>

        <nav className="sidebar-nav">
          <button
            type="button"
            className={`nav-item ${currentView === 'overview' ? 'active' : ''}`}
            id="nav-overview-btn"
            data-view="overview"
            aria-current={currentView === 'overview' ? 'page' : undefined}
            onClick={() => onSelectView('overview')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <rect x="2" y="2" width="5" height="5" rx="1" strokeWidth="1.5" />
              <rect x="9" y="2" width="5" height="5" rx="1" strokeWidth="1.5" />
              <rect x="2" y="9" width="5" height="5" rx="1" strokeWidth="1.5" />
              <rect x="9" y="9" width="5" height="5" rx="1" strokeWidth="1.5" />
            </svg>
            <span>Overview</span>
          </button>

          <div className="sidebar-section-title">Career workflow</div>
          <button
            type="button"
            className={`nav-item ${currentView === 'opportunities' ? 'active' : ''}`}
            id="nav-opportunities-btn"
            data-view="opportunities"
            aria-current={currentView === 'opportunities' ? 'page' : undefined}
            onClick={() => onSelectView('opportunities')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <rect x="2" y="3" width="12" height="10" rx="1.5" strokeWidth="1.5" />
              <path d="M5 6h6M5 9h4" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>{candidateMode ? 'Find Jobs' : 'Opportunities'}</span>
            <span className="nav-count num" id="sidebar-count">{opportunitiesCount}</span>
          </button>

          <button type="button" className={`nav-item ${currentView === 'autopilot' ? 'active' : ''}`}
            id="nav-autopilot-btn" data-view="autopilot" aria-current={currentView === 'autopilot' ? 'page' : undefined}
            onClick={() => onSelectView('autopilot')}>
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M2.5 4h11M2.5 8h8M2.5 12h5m4-1 1.5 1.5 2.5-3" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>{candidateMode ? 'Auto Apply' : 'Autopilot'}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'pipeline' ? 'active' : ''}`}
            id="nav-pipeline-btn"
            data-view="pipeline"
            aria-current={currentView === 'pipeline' ? 'page' : undefined}
            onClick={() => onSelectView('pipeline')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M2 4h12M2 8h12M2 12h12" strokeWidth="1.5" strokeLinecap="round" />
              <circle cx="5" cy="4" r="1.5" fill="currentColor" />
              <circle cx="9" cy="8" r="1.5" fill="currentColor" />
              <circle cx="13" cy="12" r="1.5" fill="currentColor" />
            </svg>
            <span>{candidateMode ? 'Applications' : 'Pipeline'}</span>
            <span className="nav-count num" id="pipeline-count">{pipelineCount}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'preparation' ? 'active' : ''}`}
            id="nav-preparation-btn"
            data-view="preparation"
            aria-current={currentView === 'preparation' ? 'page' : undefined}
            onClick={() => onSelectView('preparation')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M11 2H4a1 1 0 00-1 1v10a1 1 0 001 1h8a1 1 0 001-1V5l-2-3z" strokeWidth="1.5" />
              <path d="M11 2v3h2M5 8h6M5 11h4" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>{candidateMode ? 'Manual Tools' : 'Preparation'}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'interview' ? 'active' : ''}`}
            id="nav-interview-btn"
            data-view="interview"
            aria-current={currentView === 'interview' ? 'page' : undefined}
            onClick={() => onSelectView('interview')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M2 3h12a1 1 0 011 1v7a1 1 0 01-1 1H5l-3 3V4a1 1 0 011-1z" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M5 6.5h6M5 9h4" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>Interview Prep</span>
          </button>

          <div className="sidebar-section-title">Candidate knowledge</div>
          <button
            type="button"
            className={`nav-item ${currentView === 'profile' ? 'active' : ''}`}
            id="nav-profile-btn"
            data-view="profile"
            aria-current={currentView === 'profile' ? 'page' : undefined}
            onClick={() => onSelectView('profile')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <circle cx="8" cy="5" r="3" strokeWidth="1.5" />
              <path d="M3 14c0-2.5 2.2-4 5-4s5 1.5 5 4" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>{candidateMode ? 'My Profile' : 'Candidate Profile'}</span>
            <span className="nav-count num" id="profile-score-indicator">{profileScore}%</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'evidence' ? 'active' : ''}`}
            id="nav-evidence-btn"
            data-view="evidence"
            aria-current={currentView === 'evidence' ? 'page' : undefined}
            onClick={() => onSelectView('evidence')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M3 3h10v10H3z" strokeWidth="1.5" />
              <path d="M6 7l2 2 3-4" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>{candidateMode ? 'Evidence' : 'Evidence Library'}</span>
            <span className="nav-count num" id="candidate-facts-count">{evidenceCount}</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'answers' ? 'active' : ''}`}
            id="nav-answers-btn"
            data-view="answers"
            aria-current={currentView === 'answers' ? 'page' : undefined}
            onClick={() => onSelectView('answers')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M2 3h12v7a1 1 0 01-1 1H5l-3 3V3z" strokeWidth="1.5" />
              <circle cx="5" cy="7" r="0.8" fill="currentColor" />
              <circle cx="8" cy="7" r="0.8" fill="currentColor" />
              <circle cx="11" cy="7" r="0.8" fill="currentColor" />
            </svg>
            <span>Answer Bank</span>
            <span className="nav-count num" id="answers-count">{answersCount}</span>
          </button>

          <div className="sidebar-section-title">Workspace</div>
          <button
            type="button"
            className={`nav-item ${currentView === 'settings' ? 'active' : ''}`}
            id="nav-settings-btn"
            data-view="settings"
            aria-current={currentView === 'settings' ? 'page' : undefined}
            onClick={() => onSelectView('settings')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <circle cx="8" cy="8" r="2.5" strokeWidth="1.5" />
              <path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>{candidateMode ? 'Settings' : 'Settings & Policy'}</span>
          </button>

          <details className="candidate-tools" open={!candidateMode || ['sources', 'ai', 'portability', 'activity', 'system'].includes(currentView)}>
            <summary className="sidebar-section-title">{candidateMode ? 'Advanced Tools' : 'Management & Tools'}</summary>
          <button
            type="button"
            className={`nav-item ${currentView === 'sources' ? 'active' : ''}`}
            id="nav-sources-btn"
            data-view="sources"
            aria-current={currentView === 'sources' ? 'page' : undefined}
            onClick={() => onSelectView('sources')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <circle cx="8" cy="8" r="6" strokeWidth="1.5" />
              <path d="M2 8h12M8 2a10 10 0 010 12M8 2a10 10 0 000 12" strokeWidth="1.2" />
            </svg>
            <span>Source Registry</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'ai' ? 'active' : ''}`}
            id="nav-ai-btn"
            data-view="ai"
            aria-current={currentView === 'ai' ? 'page' : undefined}
            onClick={() => onSelectView('ai')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M8 1v3M8 12v3M1 8h3M12 8h3M3.5 3.5l2 2M10.5 10.5l2 2M3.5 12.5l2-2M10.5 5.5l2-2" strokeWidth="1.5" strokeLinecap="round" />
              <circle cx="8" cy="8" r="2.5" fill="currentColor" />
            </svg>
            <span>AI &amp; Usage</span>
          </button>



          <button
            type="button"
            className={`nav-item ${currentView === 'portability' ? 'active' : ''}`}
            id="nav-portability-btn"
            data-view="portability"
            aria-current={currentView === 'portability' ? 'page' : undefined}
            onClick={() => onSelectView('portability')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <path d="M8 2v8M4 7l4 4 4-4M2 13h12" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <span>Export &amp; Import</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'activity' ? 'active' : ''}`}
            id="nav-activity-btn"
            data-view="activity"
            aria-current={currentView === 'activity' ? 'page' : undefined}
            onClick={() => onSelectView('activity')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <circle cx="8" cy="8" r="6" strokeWidth="1.5" />
              <path d="M8 4.5V8l2.5 1.5" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>Activity Log</span>
          </button>

          <button
            type="button"
            className={`nav-item ${currentView === 'system' ? 'active' : ''}`}
            id="nav-system-btn"
            data-view="system"
            aria-current={currentView === 'system' ? 'page' : undefined}
            onClick={() => onSelectView('system')}
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" width="16" height="16" aria-hidden="true">
              <rect x="2" y="3" width="12" height="7" rx="1" strokeWidth="1.5" />
              <path d="M5 13h6M8 10v3" strokeWidth="1.5" strokeLinecap="round" />
            </svg>
            <span>System Health</span>
          </button>
          </details>
        </nav>

        <div className="sidebar-bottom">
          <div className="fixture-notice">
            <strong>{workspaceMode === 'controlled' ? 'Synthetic workspace' : candidateMode ? 'Candidate workspace' : 'Local workspace'}</strong><br />
            {workspaceMode === 'controlled' ? 'Use sample data only.' : 'Review permissions before enabling a source.'}
          </div>
        </div>
      </aside>

      <div
        id="sidebar-backdrop"
        className={`sidebar-backdrop ${isOpen ? 'active' : ''}`}
        aria-hidden="true"
        onClick={onClose}
      />
    </>
  );
};
