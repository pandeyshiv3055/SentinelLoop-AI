import {
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Volume2,
  VolumeX,
} from 'lucide-react';

const TAB_TITLES = {
  monitor: {
    title: 'Live Monitor',
    subtitle: 'Watch camera feeds and review incoming alerts in real time',
  },
  incidents: {
    title: 'Incidents',
    subtitle: 'Search, inspect evidence clips, and verify security alerts',
  },
  playbooks: {
    title: 'Playbooks & Rules',
    subtitle: 'Manage response workflows and detection thresholds',
  },
  ops: {
    title: 'AI Operations',
    subtitle: 'Track AI performance, false-alarm drift, and SOP policies',
  },
};

export default function Topbar({
  activeTab,
  streamRunning,
  fps,
  audioMuted,
  onToggleMute,
  theme,
  onToggleTheme,
  copilotOpen,
  onToggleCopilot,
  sidebarCollapsed,
  onToggleSidebar,
}) {
  const meta = TAB_TITLES[activeTab] || TAB_TITLES.monitor;

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="icon-btn sidebar-toggle-btn"
          onClick={onToggleSidebar}
          title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-expanded={!sidebarCollapsed}
        >
          {sidebarCollapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
        </button>
        <div className="topbar-titles">
          <h1>{meta.title}</h1>
          <p>{meta.subtitle}</p>
        </div>
      </div>

      <div className="topbar-right">
        <div
          className={`monitor-pill ${streamRunning ? 'active' : ''}`}
          title={streamRunning ? 'Camera monitoring is running' : 'Monitoring is currently paused'}
        >
          <span className="monitor-dot" />
          <span>{streamRunning ? 'Monitoring active' : 'Standby'}</span>
          {streamRunning && Number(fps) > 0 && (
            <span className="monitor-fps tabular-nums">{Number(fps).toFixed(1)} fps</span>
          )}
        </div>

        <button
          type="button"
          className="icon-btn"
          onClick={onToggleMute}
          title={audioMuted ? 'Unmute alert chime' : 'Mute alert chime'}
          aria-label={audioMuted ? 'Unmute alert chime' : 'Mute alert chime'}
        >
          {audioMuted ? <VolumeX size={17} /> : <Volume2 size={17} />}
        </button>

        <button
          type="button"
          className="icon-btn"
          onClick={onToggleTheme}
          title={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
        </button>

        <button
          type="button"
          className={`copilot-trigger ${copilotOpen ? 'active' : ''}`}
          onClick={onToggleCopilot}
          aria-expanded={copilotOpen}
        >
          <MessageSquare size={16} />
          <span>AI Copilot</span>
        </button>
      </div>
    </header>
  );
}
