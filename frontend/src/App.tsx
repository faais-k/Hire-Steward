import React, { useState, useEffect, useCallback, useLayoutEffect, useRef } from 'react';
import { api } from './api/client';
import type { CampaignDraft, JobPosting, TrackedApplication } from './types';
import { Sidebar } from './components/Sidebar';
import { Topbar } from './components/Topbar';
import { AddJobModal } from './components/AddJobModal';
import { ToastContainer, type ToastMessage } from './components/Toast';

import { OverviewView } from './views/OverviewView';
import { OpportunitiesView } from './views/OpportunitiesView';
import { PipelineView } from './views/PipelineView';
import { PreparationView } from './views/PreparationView';
import { ProfileView } from './views/ProfileView';
import { EvidenceView } from './views/EvidenceView';
import { AnswersView } from './views/AnswersView';
import { SourcesView } from './views/SourcesView';
import { AiView } from './views/AiView';
import { SettingsView } from './views/SettingsView';
import { PortabilityView } from './views/PortabilityView';
import { ActivityView } from './views/ActivityView';
import { SystemView } from './views/SystemView';
import { InterviewView } from './views/InterviewView';
import { AutopilotView } from './views/AutopilotView';

const pageTitles: Record<string, string> = {
  overview: 'Overview',
  opportunities: 'Opportunities',
  pipeline: 'Pipeline',
  preparation: 'Preparation',
  autopilot: 'Autopilot',
  interview: 'Interview Prep',
  profile: 'Candidate Profile',
  evidence: 'Evidence Library',
  answers: 'Answer Bank',
  sources: 'Source Registry',
  ai: 'AI & Usage',
  settings: 'Settings & Policy',
  portability: 'Export & Import',
  activity: 'Activity Log',
  system: 'System Health',
};

function WorkspaceView({ active, children, split = false }: React.PropsWithChildren<{ active: boolean; split?: boolean }>) {
  const [opened, setOpened] = useState(active);
  useEffect(() => {
    if (active) setOpened(true);
  }, [active]);

  return <div className="view-wrapper" style={{
    display: active ? (split ? 'flex' : 'block') : 'none',
    flex: split ? 1 : undefined,
    minHeight: split ? 0 : undefined,
  }}>{active || opened ? children : null}</div>;
}

export const App: React.FC = () => {
  const [currentView, setCurrentView] = useState<string>('overview');
  const [isSidebarOpen, setIsSidebarOpen] = useState(false);
  const [isAddJobOpen, setIsAddJobOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [isSeeding, setIsSeeding] = useState(false);
  const [demoAvailable, setDemoAvailable] = useState(false);

  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [opportunitiesCount, setOpportunitiesCount] = useState(0);
  const [trackedApplications, setTrackedApplications] = useState<TrackedApplication[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [pendingCampaignDraft, setPendingCampaignDraft] = useState<CampaignDraft>();
  const [lastIntakeId, setLastIntakeId] = useState<string | null>(null);

  const [factsCount, setFactsCount] = useState(0);
  const [verifiedFactsCount, setVerifiedFactsCount] = useState(0);
  const [profileScore, setProfileScore] = useState(0);
  const [answersCount, setAnswersCount] = useState(0);

  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const mainContent = useRef<HTMLDivElement>(null);
  const previousView = useRef(currentView);
  const activeViewId = currentView === 'opportunities' ? 'workbench-view' : `${currentView}-view`;
  const updateFactCounts = useCallback((count: number, verified: number) => {
    setFactsCount(count);
    setVerifiedFactsCount(verified);
  }, []);

  const focusActiveView = useCallback(() => {
    const view = document.getElementById(activeViewId);
    if (!view) return;
    view.tabIndex = -1;
    if (mainContent.current) mainContent.current.scrollTop = 0;
    view.focus({ preventScroll: true });
  }, [activeViewId]);

  const closeSidebar = useCallback(() => {
    if (mainContent.current) mainContent.current.inert = false;
    setIsSidebarOpen(false);
    document.getElementById('mobile-menu-btn')?.focus();
  }, []);

  useLayoutEffect(() => {
    if (mainContent.current) mainContent.current.inert = isSidebarOpen;
    if (isSidebarOpen) document.getElementById('sidebar-close-btn')?.focus();
  }, [isSidebarOpen]);

  useEffect(() => {
    const mobile = window.matchMedia?.('(max-width: 900px)');
    const handleLayoutChange = (event: MediaQueryListEvent) => {
      if (!event.matches) setIsSidebarOpen(false);
    };
    mobile?.addEventListener('change', handleLayoutChange);
    return () => mobile?.removeEventListener('change', handleLayoutChange);
  }, []);

  const showToast = useCallback((text: string, type: 'info' | 'success' | 'error' | 'warning' = 'info') => {
    const id = Math.random().toString(36).substring(2, 9);
    setToasts((prev) => [...prev, { id, text, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3500);
  }, []);

  const loadJobs = useCallback(async () => {
    try {
      const data = await api.getJobs();
      setJobs(data.items || []);
      setOpportunitiesCount(data.total);
      setDemoAvailable(data.demo_fixtures_available === true);
      if (data.items?.length > 0) {
        setSelectedJobId((current) => current ?? data.items[0].id);
      }
    } catch {
      // ignore
    }
  }, []);

  const loadApplications = useCallback(async () => {
    try {
      const data = await api.getApplications();
      setTrackedApplications(data || []);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadJobs();
    loadApplications();

    api.getFacts().then((facts) => updateFactCounts(
      facts.length, facts.filter((fact) => fact.verification_state === 'USER_VERIFIED').length,
    )).catch(() => {});
    api.getAnswers().then((a) => setAnswersCount(a.length)).catch(() => {});
    api.getProfile().then((p) => {
      if (typeof p?.completeness?.percentage === 'number') setProfileScore(p.completeness.percentage);
    }).catch(() => {});
  }, [loadJobs, loadApplications, updateFactCounts]);

  // Keep the initial Tab stop available, then announce view changes by moving focus.
  useEffect(() => {
    if (previousView.current === currentView) return;
    previousView.current = currentView;
    if (document.activeElement?.id !== 'search-input') focusActiveView();
  }, [currentView, focusActiveView]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector('dialog[open]')) return;
      if (isSidebarOpen) {
        if (e.key === 'Escape') closeSidebar();
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        const searchEl = document.getElementById('search-input') as HTMLInputElement | null;
        if (searchEl) {
          searchEl.focus();
          searchEl.select();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [closeSidebar, isSidebarOpen]);

  const handleSeedFixtures = async () => {
    setIsSeeding(true);
    try {
      const res = await api.seedJobs();
      showToast(res.message || 'Demo fixtures seeded successfully!', 'success');
      await loadJobs();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Seeding failed', 'error');
    } finally {
      setIsSeeding(false);
    }
  };

  const handleCreateJob = async (jobData: Partial<JobPosting>) => {
    const created = await api.createJob(jobData);
    showToast(`Job "${created.title}" added to workbench!`, 'success');
    await loadJobs();
    setJobs((current) => current.some((job) => job.id === created.id) ? current : [created, ...current]);
    setSelectedJobId(created.id);
    setSearchQuery('');
    setLastIntakeId(created.id);
    setCurrentView('opportunities');
  };

  const handleTrackJob = async (jobId: string) => {
    try {
      await api.createApplication({ job_posting_id: jobId });
      showToast('Opportunity added to application pipeline.', 'success');
      await loadApplications();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Tracking failed', 'error');
    }
  };

  const handleTransitionStatus = async (appId: string, targetStatus: string) => {
    try {
      await api.updateApplicationStatus(appId, targetStatus);
      showToast(`Application transitioned to ${targetStatus}.`, 'success');
      await loadApplications();
    } catch (err: unknown) {
      showToast(err instanceof Error ? err.message : 'Status transition failed', 'error');
    }
  };

  return (
    <div className="app">
      <a className="skip-link" href={`#${activeViewId}`} onClick={(event) => {
        event.preventDefault();
        focusActiveView();
      }}>Skip to main content</a>

      <Sidebar
        currentView={currentView}
        onSelectView={(view) => {
          setIsSidebarOpen(false);
          if (view === currentView && isSidebarOpen) {
            if (mainContent.current) mainContent.current.inert = false;
            focusActiveView();
          }
          setCurrentView(view);
        }}
        isOpen={isSidebarOpen}
        onClose={closeSidebar}
        opportunitiesCount={opportunitiesCount}
        pipelineCount={trackedApplications.length}
        evidenceCount={factsCount}
        profileScore={profileScore}
        answersCount={answersCount}
      />

      <div className="main-content" id="main-content" ref={mainContent}>
        <Topbar
          pageTitle={pageTitles[currentView] ?? 'Hire-Steward'}
          onToggleSidebar={() => setIsSidebarOpen(true)}
          isSidebarOpen={isSidebarOpen}
          searchQuery={searchQuery}
          onSearchChange={(query) => {
            setSearchQuery(query);
            if (query.trim()) setCurrentView('opportunities');
          }}
          onSeedFixtures={demoAvailable ? handleSeedFixtures : undefined}
          onOpenAddJobModal={() => setIsAddJobOpen(true)}
          isSeeding={isSeeding}
        />

        {/* View 1: Overview Dashboard */}
        <WorkspaceView active={currentView === 'overview'}>
          <OverviewView
            active={currentView === 'overview'}
            onNavigate={setCurrentView}
            opportunitiesCount={opportunitiesCount}
            pipelineCount={trackedApplications.length}
            factsCount={factsCount}
            verifiedFactsCount={verifiedFactsCount}
            profileScore={profileScore}
          />
        </WorkspaceView>

        {/* View 2: Opportunities Workbench */}
        <WorkspaceView active={currentView === 'opportunities'} split>
          <OpportunitiesView
            key={lastIntakeId}
            jobs={jobs}
            trackedApplications={trackedApplications}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            onTrackJob={handleTrackJob}
            searchQuery={searchQuery}
          />
        </WorkspaceView>

        {/* View 3: Application Pipeline */}
        <WorkspaceView active={currentView === 'pipeline'}>
          <PipelineView
            applications={trackedApplications}
            onTransitionStatus={handleTransitionStatus}
            onRefresh={loadApplications}
            onSelectJobForPrep={(jobId) => {
              setSelectedJobId(jobId);
              setCurrentView('preparation');
            }}
          />
        </WorkspaceView>

        {/* View 4: Preparation */}
        <WorkspaceView active={currentView === 'preparation'}>
          <PreparationView
            jobs={jobs}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            applications={trackedApplications}
            campaignDraft={pendingCampaignDraft}
            onCampaignDraftHandled={() => setPendingCampaignDraft(undefined)}
          />
        </WorkspaceView>

        {/* View 5: Candidate Profile */}
        <WorkspaceView active={currentView === 'autopilot'}>
          <AutopilotView active={currentView === 'autopilot'} onOpenPreparation={(draft) => {
            setPendingCampaignDraft(draft);
            setCurrentView('preparation');
          }} onOpenPipeline={() => {
            setCurrentView('pipeline');
            void loadApplications();
          }} onOpenSources={() => setCurrentView('sources')} onOpenSettings={() => setCurrentView('settings')}
            onApplicationChanged={loadApplications} />
        </WorkspaceView>

        <WorkspaceView active={currentView === 'profile'}>
          <ProfileView onProfileUpdated={setProfileScore} />
        </WorkspaceView>

        {/* View 6: Evidence Library */}
        <WorkspaceView active={currentView === 'evidence'}>
          <EvidenceView onFactsUpdated={updateFactCounts} />
        </WorkspaceView>

        {/* View 7: Answer Bank */}
        <WorkspaceView active={currentView === 'answers'}>
          <AnswersView isActive={currentView === 'answers'} onAnswersUpdated={setAnswersCount} />
        </WorkspaceView>

        {/* View 8: Source Registry */}
        <WorkspaceView active={currentView === 'sources'}>
          <SourcesView onDiscoveryChanged={loadJobs} />
        </WorkspaceView>

        {/* View 9: AI & Usage */}
        <WorkspaceView active={currentView === 'ai'}>
          <AiView isActive={currentView === 'ai'} />
        </WorkspaceView>

        {/* View 10: Settings & Policy */}
        <WorkspaceView active={currentView === 'settings'}>
          <SettingsView active={currentView === 'settings'} />
        </WorkspaceView>

        {/* View 11: Export & Import */}
        <WorkspaceView active={currentView === 'portability'}>
          <PortabilityView />
        </WorkspaceView>

        {/* View 12: Activity Log */}
        <WorkspaceView active={currentView === 'activity'}>
          <ActivityView />
        </WorkspaceView>

        {/* View 13: System Health */}
        <WorkspaceView active={currentView === 'system'}>
          <SystemView />
        </WorkspaceView>

        {/* View 14: Interview Preparation & Simulator */}
        <WorkspaceView active={currentView === 'interview'}>
          <InterviewView
            jobs={jobs}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            onSaveToAnswerBank={async (item) => {
              await api.createAnswer(item);
              setAnswersCount((count) => count + 1);
            }}
          />
        </WorkspaceView>
      </div>

      <AddJobModal
        isOpen={isAddJobOpen}
        onClose={() => setIsAddJobOpen(false)}
        onSubmit={handleCreateJob}
      />

      <ToastContainer toasts={toasts} />
    </div>
  );
};
