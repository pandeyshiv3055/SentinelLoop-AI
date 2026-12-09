import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Bell,
  BookOpen,
  Eye,
  MessageSquare,
  Moon,
  Play,
  Search,
  Square,
  Sun,
  X,
} from 'lucide-react';
import { formatRuleLabel } from '../../utils/formatters';

export default function CommandPalette({
  open,
  onClose,
  alerts,
  theme,
  streamRunning,
  onNavigate,
  onSelectAlert,
  onToggleTheme,
  onToggleCopilot,
  onStartStopStream,
}) {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const t = setTimeout(() => {
      setQuery('');
      setActiveIndex(0);
      inputRef.current?.focus();
    }, 10);
    return () => clearTimeout(t);
  }, [open]);

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    const baseCommands = [
      {
        id: 'nav-monitor',
        group: 'Navigate',
        label: 'Go to Live Monitor',
        icon: Eye,
        action: () => onNavigate('monitor'),
      },
      {
        id: 'nav-incidents',
        group: 'Navigate',
        label: 'Go to Incidents & Timeline',
        icon: Bell,
        action: () => onNavigate('incidents'),
      },
      {
        id: 'nav-playbooks',
        group: 'Navigate',
        label: 'Go to Playbooks & Rules',
        icon: BookOpen,
        action: () => onNavigate('playbooks'),
      },
      {
        id: 'nav-ops',
        group: 'Navigate',
        label: 'Go to AI Operations & SOP Search',
        icon: Activity,
        action: () => onNavigate('ops'),
      },
      {
        id: 'act-stream',
        group: 'Actions',
        label: streamRunning ? 'Stop live camera monitoring' : 'Start live camera monitoring',
        icon: streamRunning ? Square : Play,
        action: () => onStartStopStream(),
      },
      {
        id: 'act-copilot',
        group: 'Actions',
        label: 'Open AI Copilot',
        icon: MessageSquare,
        action: () => onToggleCopilot(),
      },
      {
        id: 'act-theme',
        group: 'Actions',
        label: theme === 'dark' ? 'Switch to Light theme' : 'Switch to Dark theme',
        icon: theme === 'dark' ? Sun : Moon,
        action: () => onToggleTheme(),
      },
    ];

    const matchingCommands = q
      ? baseCommands.filter((c) => c.label.toLowerCase().includes(q) || c.group.toLowerCase().includes(q))
      : baseCommands;

    const matchingAlerts = (alerts || [])
      .filter((a) => {
        if (!q) return a.status === 'PENDING';
        const hay = `#${a.id} ${formatRuleLabel(a.rule_type)} ${a.summary} ${a.status}`.toLowerCase();
        return hay.includes(q);
      })
      .slice(0, 6)
      .map((a) => ({
        id: `alert-${a.id}`,
        group: 'Incidents',
        label: `Alert #${a.id} — ${formatRuleLabel(a.rule_type)}`,
        sub: a.summary,
        badge: a.severity,
        icon: Bell,
        action: () => onSelectAlert(a),
      }));

    return [...matchingCommands, ...matchingAlerts];
  }, [
    alerts,
    onNavigate,
    onSelectAlert,
    onStartStopStream,
    onToggleCopilot,
    onToggleTheme,
    query,
    streamRunning,
    theme,
  ]);

  const safeIndex = items.length > 0 ? Math.min(activeIndex, items.length - 1) : 0;

  useEffect(() => {
    if (!open) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIndex((i) => (items.length ? (i + 1) % items.length : 0));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIndex((i) => (items.length ? (i - 1 + items.length) % items.length : 0));
      } else if (e.key === 'Enter' && items[safeIndex]) {
        e.preventDefault();
        items[safeIndex].action();
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [items, onClose, open, safeIndex]);

  if (!open) return null;

  return (
    <div className="modal-backdrop cmd-backdrop" onClick={onClose} role="presentation">
      <div
        className="cmd-palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="cmd-input-row">
          <Search size={16} />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(0);
            }}
            placeholder="Jump to workspace, alert #ID, or run an action…"
            aria-label="Search commands and alerts"
          />
          <button type="button" className="icon-btn-sm" onClick={onClose} aria-label="Close command palette">
            <X size={15} />
          </button>
        </div>

        <div className="cmd-list" role="listbox">
          {items.length === 0 ? (
            <div className="cmd-empty">No matching commands or alerts.</div>
          ) : (
            items.map((item, idx) => {
              const Icon = item.icon;
              const isSelected = idx === safeIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  className={`cmd-item ${isSelected ? 'selected' : ''}`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => {
                    item.action();
                    onClose();
                  }}
                >
                  <Icon size={15} className="cmd-item-icon" />
                  <div className="cmd-item-copy">
                    <span className="cmd-item-label">{item.label}</span>
                    {item.sub && <span className="cmd-item-sub">{item.sub}</span>}
                  </div>
                  <span className="cmd-item-group">{item.group}</span>
                </button>
              );
            })
          )}
        </div>

        <div className="cmd-footer">
          <span>↑ ↓ navigate</span>
          <span>↵ select</span>
          <span>Esc close</span>
        </div>
      </div>
    </div>
  );
}
