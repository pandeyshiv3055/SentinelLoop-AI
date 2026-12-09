import { useMemo } from 'react';
import { Clock } from 'lucide-react';
import { formatRuleLabel, formatTimestamp } from '../../utils/formatters';

/**
 * Frigate-inspired horizontal activity timeline strip.
 * Plots filtered alerts chronologically along a scrubbable bar with
 * severity/status color-coded ticks. Clicking a marker selects that alert.
 */
export default function ActivityTimeline({ alerts, activeAlertId, onSelect }) {
  const { items, startLabel, endLabel } = useMemo(() => {
    if (!alerts || alerts.length === 0) {
      return { items: [], startLabel: '', endLabel: '' };
    }
    const parsed = alerts
      .map((a) => ({
        alert: a,
        ts: new Date(a.created_at).getTime(),
      }))
      .filter((x) => !Number.isNaN(x.ts))
      .sort((a, b) => a.ts - b.ts);

    if (parsed.length === 0) {
      return { items: [], startLabel: '', endLabel: '' };
    }

    const minTs = parsed[0].ts;
    const maxTs = parsed[parsed.length - 1].ts;
    const span = Math.max(maxTs - minTs, 1);

    const mapped = parsed.map((entry, idx) => {
      const pct =
        parsed.length === 1
          ? 50
          : maxTs === minTs
            ? ((idx + 1) / (parsed.length + 1)) * 100
            : 3 + ((entry.ts - minTs) / span) * 94;
      return { ...entry, pct };
    });

    return {
      items: mapped,
      startLabel: formatTimestamp(parsed[0].alert.created_at),
      endLabel: formatTimestamp(parsed[parsed.length - 1].alert.created_at),
    };
  }, [alerts]);

  if (items.length === 0) return null;

  return (
    <div className="card timeline-strip" aria-label="Incident activity timeline">
      <div className="timeline-strip-head">
        <span className="timeline-strip-title">
          <Clock size={14} />
          Event timeline
        </span>
        <div className="timeline-legend">
          <span>
            <i className="dot high" /> High
          </span>
          <span>
            <i className="dot medium" /> Medium
          </span>
          <span>
            <i className="dot reviewed" /> Reviewed
          </span>
        </div>
      </div>

      <div className="timeline-track">
        <div className="timeline-rail" />
        {items.map(({ alert, pct }) => {
          const isSelected = alert.id === activeAlertId;
          const isReviewed = alert.status !== 'PENDING';
          const cls = isReviewed
            ? 'reviewed'
            : alert.severity === 'HIGH'
              ? 'high'
              : 'medium';
          return (
            <button
              key={alert.id}
              type="button"
              className={`timeline-tick ${cls} ${isSelected ? 'active' : ''}`}
              style={{ left: `${pct}%` }}
              onClick={() => onSelect(alert.id)}
              title={`#${alert.id} ${formatRuleLabel(alert.rule_type)} — ${formatTimestamp(alert.created_at)}`}
              aria-label={`Jump to alert #${alert.id}: ${formatRuleLabel(alert.rule_type)}`}
            />
          );
        })}
      </div>

      <div className="timeline-bounds tabular-nums">
        <span>{startLabel}</span>
        <span>{items.length} events plotted</span>
        <span>{endLabel}</span>
      </div>
    </div>
  );
}
