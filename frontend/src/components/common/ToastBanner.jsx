import { AlertTriangle, ArrowRight, X } from 'lucide-react';
import { formatRuleLabel } from '../../utils/formatters';

export default function ToastBanner({ alert, onReview, onDismiss }) {
  if (!alert) return null;
  const isHigh = alert.severity === 'HIGH';

  return (
    <div className="toast-wrapper" role="status" aria-live="polite">
      <div className={`toast-card ${isHigh ? 'high' : ''}`} role="alert">
        <div className="toast-main" onClick={() => onReview(alert)}>
          <div className="toast-icon">
            <AlertTriangle size={18} />
          </div>
          <div className="toast-copy">
            <div className="toast-title">
              New {isHigh ? 'high-priority ' : ''}alert: {formatRuleLabel(alert.rule_type)}
            </div>
            <div className="toast-sub">{alert.summary}</div>
          </div>
          <span className="toast-cta">
            Review <ArrowRight size={14} />
          </span>
        </div>
        <button
          type="button"
          className="toast-close"
          onClick={onDismiss}
          aria-label="Dismiss notification"
        >
          <X size={16} />
        </button>
      </div>
    </div>
  );
}
