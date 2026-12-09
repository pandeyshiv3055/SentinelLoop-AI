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
import LiveMonitorPage from './pages/LiveMonitorPage';
import IncidentsPage from './pages/IncidentsPage';
import PlaybooksRulesPage from './pages/PlaybooksRulesPage';
import AiOpsPage from './pages/AiOpsPage';
import CopilotDrawer from './components/CopilotDrawer';

export default function App() {
  const { theme, toggleTheme } = useTheme();
  const { audioMuted, toggleMute, unlockAudioContext, playChime } = useAudioChime();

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
  const [highlightedAlertId, setHighlightedAlertId] = useState(null);
  const [toastAlert, setToastAlert] = useState(null);

  const cardRefs = useRef({});
  const toastTimerRef = useRef(null);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    };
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
    setHighlightedAlertId(alertObj.id);
    setToastAlert(null);
    setTimeout(() => {
      const el = cardRefs.current[alertObj.id];
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    }, 80);
    setTimeout(() => {
      setHighlightedAlertId((curr) => (curr === alertObj.id ? null : curr));
    }, 3500);
  }, []);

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
          onToggleMute={toggleMute}
          theme={theme}
          onToggleTheme={toggleTheme}
          copilotOpen={copilotOpen}
          onToggleCopilot={() => setCopilotOpen((v) => !v)}
          sidebarCollapsed={sidebarCollapsed}
          onToggleSidebar={toggleSidebar}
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
      />
    </div>
  );
}
