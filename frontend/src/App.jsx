import { useCallback, useEffect, useRef, useState } from 'react';
import './App.css';
import { API_BASE } from './api/client';
import { useTheme } from './hooks/useTheme';
import { useAudioChime } from './hooks/useAudioChime';
import { useWebSocket } from './hooks/useWebSocket';
import { useStream } from './hooks/useStream';
import { useAlerts } from './hooks/useAlerts';
import Sidebar from './components/layout/Sidebar';
import Topbar from './components/layout/Topbar';
import ToastBanner from './components/common/ToastBanner';
import CommandPalette from './components/common/CommandPalette';
import LiveMonitorPage from './pages/LiveMonitorPage';
import IncidentsPage from './pages/IncidentsPage';
import PlaybooksRulesPage from './pages/PlaybooksRulesPage';
import AiOpsPage from './pages/AiOpsPage';
import CopilotDrawer from './components/CopilotDrawer';

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const {
    audioMuted,
    isSnoozed,
    snoozeRemainingMin,
    toggleMute,
    snoozeForMinutes,
    clearSilence,
    unlockAudioContext,
    playChime,
  } = useAudioChime();

  const [activeTab, setActiveTab] = useState('monitor');
  const [selectedIncidentId, setSelectedIncidentId] = useState(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem('sentinelloop-sidebar-collapsed') === 'true';
    } catch {
      return false;
    }
  });
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotContextAlert, setCopilotContextAlert] = useState(null);
  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);

  const toggleSidebar = useCallback(() => {
    if (typeof window !== 'undefined' && window.innerWidth <= 900) {
      setMobileMenuOpen((v) => !v);
      return;
    }
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('sentinelloop-sidebar-collapsed', String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  }, []);

  const [filterStatus, setFilterStatus] = useState('PENDING');
  const [reviewQueueOpen, setReviewQueueOpen] = useState(false);
  const [highlightedAlertId, setHighlightedAlertId] = useState(null);
  const [toastAlert, setToastAlert] = useState(null);

  const cardRefs = useRef({});
  const toastTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
  }, []);

  // Global Ctrl+K / Cmd+K shortcut for Command Palette
  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handleNewAlert = useCallback(
    (incoming) => {
      playChime();
      setToastAlert(incoming);
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      toastTimerRef.current = setTimeout(() => {
        setToastAlert(null);
      }, 9000);
    },
    [playChime]
  );

  const alertsState = useAlerts({
    onNewAlert: handleNewAlert,
    onUserAction: unlockAudioContext,
  });

  const stream = useStream({
    onUserAction: unlockAudioContext,
  });

  const { wsConnected } = useWebSocket(alertsState.handleWsEvent);

  const focusAlertForReview = useCallback((alertObj) => {
    if (!alertObj) return;
    setActiveTab('monitor');
    setFilterStatus('PENDING');
    setReviewQueueOpen(true);
    setHighlightedAlertId(alertObj.id);
    setToastAlert(null);
    setTimeout(() => {
      const el = cardRefs.current[alertObj.id];
      if (el) {
        el.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
      }
    }, 80);
    setTimeout(() => {
      setHighlightedAlertId((curr) => (curr === alertObj.id ? null : curr));
    }, 3500);
  }, []);

  const handleAskCopilotAboutAlert = useCallback((alertObj) => {
    setCopilotContextAlert(alertObj);
    setCopilotOpen(true);
  }, []);

  const handleQuickStartStop = useCallback(() => {
    if (stream.streamStatus.running) {
      stream.stop();
    } else {
      stream.start({
        source: stream.streamStatus.source || '0',
        loiterSeconds: stream.rules?.loiter_seconds || 10,
      });
    }
  }, [stream]);

  return (
    <div className="app-layout">
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        pendingCount={alertsState.counts.PENDING}
        wsConnected={wsConnected}
        collapsed={sidebarCollapsed}
        onToggleCollapse={toggleSidebar}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <div className="app-main">
        <Topbar
          activeTab={activeTab}
          streamRunning={stream.streamStatus.running}
          fps={stream.streamStatus.fps}
          audioMuted={audioMuted}
          isSnoozed={isSnoozed}
          snoozeRemainingMin={snoozeRemainingMin}
          onToggleMute={toggleMute}
          onSnoozeForMinutes={snoozeForMinutes}
          onClearSilence={clearSilence}
          theme={theme}
          onToggleTheme={toggleTheme}
          copilotOpen={copilotOpen}
          onToggleCopilot={() => setCopilotOpen((v) => !v)}
          sidebarCollapsed={sidebarCollapsed}
          onToggleSidebar={toggleSidebar}
          onOpenCommandPalette={() => setCommandPaletteOpen(true)}
        />

        <ToastBanner
          alert={toastAlert}
          onReview={focusAlertForReview}
          onDismiss={() => setToastAlert(null)}
        />

        <main className="page-container">
          {activeTab === 'monitor' && (
            <LiveMonitorPage
              stream={stream}
              alertsState={alertsState}
              filterStatus={filterStatus}
              onFilterChange={setFilterStatus}
              highlightedAlertId={highlightedAlertId}
              cardRefs={cardRefs}
              reviewQueueOpen={reviewQueueOpen}
              onToggleReviewQueue={() => setReviewQueueOpen((v) => !v)}
              onInspectAlert={(alertObj) => {
                setSelectedIncidentId(alertObj?.id ?? null);
                setActiveTab('incidents');
              }}
              onOpenIncidents={() => setActiveTab('incidents')}
            />
          )}

          {activeTab === 'incidents' && (
            <IncidentsPage
              alertsState={alertsState}
              initialSelectedId={selectedIncidentId}
              onAskCopilot={handleAskCopilotAboutAlert}
              onJumpToLive={() => setActiveTab('monitor')}
            />
          )}

          {activeTab === 'playbooks' && (
            <PlaybooksRulesPage
              rules={stream.rules}
              onRulesChanged={stream.refreshRules}
            />
          )}

          {activeTab === 'ops' && <AiOpsPage />}
        </main>
      </div>

      <CopilotDrawer
        apiBase={API_BASE}
        open={copilotOpen}
        onClose={() => setCopilotOpen(false)}
        contextAlert={copilotContextAlert}
        onClearContext={() => setCopilotContextAlert(null)}
      />

      <CommandPalette
        open={commandPaletteOpen}
        onClose={() => setCommandPaletteOpen(false)}
        alerts={alertsState.alerts}
        theme={theme}
        streamRunning={stream.streamStatus.running}
        onNavigate={setActiveTab}
        onSelectAlert={(a) => {
          setSelectedIncidentId(a.id);
          setActiveTab('incidents');
        }}
        onToggleTheme={toggleTheme}
        onToggleCopilot={() => setCopilotOpen(true)}
        onStartStopStream={handleQuickStartStop}
      />
    </div>
  );
}
