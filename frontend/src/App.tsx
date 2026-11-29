import React, { useState, useEffect, useCallback, useLayoutEffect, useRef } from 'react';
import { api } from './api/client';
import type { JobPosting, TrackedApplication } from './types';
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
  const [lastIntakeId, setLastIntakeId] = useState<string | null>(null);

  const [factsCount, setFactsCount] = useState(0);
  const [profileScore, setProfileScore] = useState(0);
  const [answersCount, setAnswersCount] = useState(0);

  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const mainContent = useRef<HTMLDivElement>(null);
  const previousView = useRef(currentView);
  const activeViewId = currentView === 'opportunities' ? 'workbench-view' : `${currentView}-view`;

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

    api.getFacts().then((f) => setFactsCount(f.length)).catch(() => {});
    api.getAnswers().then((a) => setAnswersCount(a.length)).catch(() => {});
    api.getProfile().then((p) => {
      if (p?.completeness?.percentage) setProfileScore(p.completeness.percentage);
    }).catch(() => {});
  }, [loadJobs, loadApplications]);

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
        <div className="view-wrapper" style={{ display: currentView === 'overview' ? 'block' : 'none' }}>
          <OverviewView
            onNavigate={setCurrentView}
            opportunitiesCount={opportunitiesCount}
            pipelineCount={trackedApplications.length}
            factsCount={factsCount}
            profileScore={profileScore}
          />
        </div>

        {/* View 2: Opportunities Workbench */}
        <div className="view-wrapper" style={{ display: currentView === 'opportunities' ? 'flex' : 'none', flex: 1, minHeight: 0 }}>
          <OpportunitiesView
            key={lastIntakeId}
            jobs={jobs}
            trackedApplications={trackedApplications}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            onTrackJob={handleTrackJob}
            searchQuery={searchQuery}
          />
        </div>

        {/* View 3: Application Pipeline */}
        <div className="view-wrapper" style={{ display: currentView === 'pipeline' ? 'block' : 'none' }}>
          <PipelineView
            applications={trackedApplications}
            onTransitionStatus={handleTransitionStatus}
            onRefresh={loadApplications}
            onSelectJobForPrep={(jobId) => {
              setSelectedJobId(jobId);
              setCurrentView('preparation');
            }}
          />
        </div>

        {/* View 4: Preparation */}
        <div className="view-wrapper" style={{ display: currentView === 'preparation' ? 'block' : 'none' }}>
          <PreparationView
            jobs={jobs}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            applications={trackedApplications}
          />
        </div>

        {/* View 5: Candidate Profile */}
        <div className="view-wrapper" style={{ display: currentView === 'profile' ? 'block' : 'none' }}>
          <ProfileView onProfileUpdated={setProfileScore} />
        </div>

        {/* View 6: Evidence Library */}
        <div className="view-wrapper" style={{ display: currentView === 'evidence' ? 'block' : 'none' }}>
          <EvidenceView onFactsUpdated={setFactsCount} />
        </div>

        {/* View 7: Answer Bank */}
        <div className="view-wrapper" style={{ display: currentView === 'answers' ? 'block' : 'none' }}>
          <AnswersView isActive={currentView === 'answers'} onAnswersUpdated={setAnswersCount} />
        </div>

        {/* View 8: Source Registry */}
        <div className="view-wrapper" style={{ display: currentView === 'sources' ? 'block' : 'none' }}>
          <SourcesView onDiscoveryChanged={loadJobs} />
        </div>

        {/* View 9: AI & Usage */}
        <div className="view-wrapper" style={{ display: currentView === 'ai' ? 'block' : 'none' }}>
          <AiView isActive={currentView === 'ai'} />
        </div>

        {/* View 10: Settings & Policy */}
        <div className="view-wrapper" style={{ display: currentView === 'settings' ? 'block' : 'none' }}>
          <SettingsView />
        </div>

        {/* View 11: Export & Import */}
        <div className="view-wrapper" style={{ display: currentView === 'portability' ? 'block' : 'none' }}>
          <PortabilityView />
        </div>

        {/* View 12: Activity Log */}
        <div className="view-wrapper" style={{ display: currentView === 'activity' ? 'block' : 'none' }}>
          <ActivityView />
        </div>

        {/* View 13: System Health */}
        <div className="view-wrapper" style={{ display: currentView === 'system' ? 'block' : 'none' }}>
          <SystemView />
        </div>

        {/* View 14: Interview Preparation & Simulator */}
        <div className="view-wrapper" style={{ display: currentView === 'interview' ? 'block' : 'none' }}>
          <InterviewView
            jobs={jobs}
            selectedJobId={selectedJobId}
            onSelectJob={setSelectedJobId}
            onSaveToAnswerBank={async (item) => {
              await api.createAnswer(item);
              setAnswersCount((count) => count + 1);
            }}
          />
        </div>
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
