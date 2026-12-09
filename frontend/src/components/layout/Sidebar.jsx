import { Activity, Bell, BookOpen, Eye, Shield, X } from 'lucide-react';

const NAV_ITEMS = [
  { id: 'monitor', label: 'Live Monitor', icon: Eye },
  { id: 'incidents', label: 'Incidents', icon: Bell, showPendingBadge: true },
  { id: 'playbooks', label: 'Playbooks & Rules', icon: BookOpen },
  { id: 'ops', label: 'AI Operations', icon: Activity },
];

export default function Sidebar({
  activeTab,
  onSelectTab,
  pendingCount,
  wsConnected,
  collapsed = false,
  mobileOpen,
  onCloseMobile,
}) {
  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'open' : ''}`}
        aria-label="Primary navigation"
      >
        <div className="sidebar-brand">
          <div className="brand-mark" title="SentinelLoop AI">
            <Shield size={19} />
          </div>
          {!collapsed && (
            <div className="brand-copy">
              <span className="brand-name">SentinelLoop AI</span>
              <span className="brand-tagline">Security Operations</span>
            </div>
          )}
          <button
            type="button"
            className="sidebar-close-btn"
            onClick={onCloseMobile}
            aria-label="Close navigation"
          >
            <X size={18} />
          </button>
        </div>

        <nav className="sidebar-nav">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${isActive ? 'active' : ''}`}
                aria-current={isActive ? 'page' : undefined}
                title={collapsed ? item.label : undefined}
                aria-label={item.label}
                onClick={() => {
                  onSelectTab(item.id);
                  onCloseMobile();
                }}
              >
                <Icon size={17} className="nav-icon" />
                {!collapsed && <span className="nav-label">{item.label}</span>}
                {item.showPendingBadge && pendingCount > 0 && (
                  <span
                    className={`nav-badge tabular-nums ${collapsed ? 'compact' : ''}`}
                    aria-label={`${pendingCount} pending incidents`}
                  >
                    {pendingCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div
            className={`connection-card ${wsConnected ? 'online' : 'offline'}`}
            title={wsConnected ? 'Live updates connected' : 'Reconnecting to server…'}
          >
            <span className={`conn-dot ${wsConnected ? 'online' : ''}`} />
            {!collapsed && (
              <div className="conn-copy">
                <span className="conn-title">
                  {wsConnected ? 'Live updates connected' : 'Reconnecting to server…'}
                </span>
                <span className="conn-sub">
                  {wsConnected ? 'Real-time alert stream active' : 'Retrying automatically'}
                </span>
              </div>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}
