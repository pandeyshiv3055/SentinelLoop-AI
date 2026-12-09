import { useEffect, useRef, useState } from 'react';
import {
  BellOff,
  Clock,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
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
  isSnoozed,
  snoozeRemainingMin,
  onToggleMute,
  onSnoozeForMinutes,
  onClearSilence,
  theme,
  onToggleTheme,
  copilotOpen,
  onToggleCopilot,
  sidebarCollapsed,
  onToggleSidebar,
  onOpenCommandPalette,
}) {
  const meta = TAB_TITLES[activeTab] || TAB_TITLES.monitor;
  const [snoozeOpen, setSnoozeOpen] = useState(false);
  const popoverRef = useRef(null);

  useEffect(() => {
    if (!snoozeOpen) return undefined;
    const onDocClick = (e) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target)) {
        setSnoozeOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, [snoozeOpen]);

  const isSilenced = audioMuted || isSnoozed;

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
        <button
          type="button"
          className="cmd-trigger-btn"
          onClick={onOpenCommandPalette}
          title="Open command palette (Ctrl+K)"
          aria-label="Open command palette"
        >
          <Search size={14} />
          <span className="cmd-trigger-text">Quick jump…</span>
          <kbd className="cmd-kbd">Ctrl K</kbd>
        </button>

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

        {/* Alert Audio & Snooze Popover */}
        <div className="snooze-wrap" ref={popoverRef}>
          <button
            type="button"
            className={`icon-btn ${isSnoozed ? 'snooze-active-btn' : ''}`}
            onClick={() => setSnoozeOpen((v) => !v)}
            title={
              isSnoozed
                ? `Alert chime snoozed (${snoozeRemainingMin}m left)`
                : audioMuted
                  ? 'Alert chime muted'
                  : 'Alert sound & snooze options'
            }
            aria-label="Alert sound and snooze options"
            aria-expanded={snoozeOpen}
          >
            {isSilenced ? <VolumeX size={17} /> : <Volume2 size={17} />}
            {isSnoozed && <span className="snooze-pill-mini tabular-nums">{snoozeRemainingMin}m</span>}
          </button>

          {snoozeOpen && (
            <div className="snooze-popover" role="menu" aria-label="Snooze alert chimes">
              <div className="snooze-pop-head">
                <BellOff size={14} />
                <span>Alert audio</span>
              </div>
              {isSilenced && (
                <button
                  type="button"
                  className="snooze-option active-opt"
                  onClick={() => {
                    onClearSilence();
                    setSnoozeOpen(false);
                  }}
                >
                  <Volume2 size={14} /> Resume alert chimes
                </button>
              )}
              <button
                type="button"
                className="snooze-option"
                onClick={() => {
                  onSnoozeForMinutes(15);
                  setSnoozeOpen(false);
                }}
              >
                <Clock size={14} /> Snooze for 15 minutes
              </button>
              <button
                type="button"
                className="snooze-option"
                onClick={() => {
                  onSnoozeForMinutes(60);
                  setSnoozeOpen(false);
                }}
              >
                <Clock size={14} /> Snooze for 1 hour
              </button>
              <button
                type="button"
                className="snooze-option"
                onClick={() => {
                  onSnoozeForMinutes(480);
                  setSnoozeOpen(false);
                }}
              >
                <Clock size={14} /> Snooze until shift end (8h)
              </button>
              <div className="section-divider" />
              <button
                type="button"
                className="snooze-option"
                onClick={() => {
                  onToggleMute();
                  setSnoozeOpen(false);
                }}
              >
                <VolumeX size={14} /> {audioMuted ? 'Unmute chime' : 'Mute indefinitely'}
              </button>
            </div>
          )}
        </div>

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
