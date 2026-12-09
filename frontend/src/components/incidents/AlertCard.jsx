import { CheckCircle2, Clock, ExternalLink, FileVideo, RefreshCw, XCircle } from 'lucide-react';
import { API_BASE, resolveMediaUrl } from '../../api/client';
import { formatCameraSource, formatRuleLabel, formatTimestamp } from '../../utils/formatters';
import AiTriagePanel from '../AiTriagePanel';

export default function AlertCard({
  alert,
  triage,
  noteValue,
  onNoteChange,
  onDecide,
  onInspect,
  busy = false,
  highlighted = false,
  cardRef,
}) {
  const isPending = alert.status === 'PENDING';
  const isHigh = alert.severity === 'HIGH';
  const thumbSrc = resolveMediaUrl(alert.thumbnail_url);
  const clipSrc = resolveMediaUrl(alert.clip_url);

  return (
    <article
      ref={cardRef}
      className={[
        'alert-card',
        isPending ? 'pending' : '',
        isHigh ? 'high-sev' : '',
        highlighted ? 'highlighted' : '',
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <div className="alert-card-top">
        <div className="badge-group">
          <span className={`sev-pill ${isHigh ? 'high' : 'medium'}`}>
            {isHigh ? 'High' : 'Medium'}
          </span>
          <span className="rule-pill">{formatRuleLabel(alert.rule_type)}</span>
        </div>
        <div className="alert-top-right">
          <span className="alert-time tabular-nums">
            <Clock size={12} />
            {formatTimestamp(alert.created_at)}
          </span>
          {onInspect && (
            <button
              type="button"
              className="inspect-link-btn"
              onClick={() => onInspect(alert)}
              title="Open full incident details and audit trail"
            >
              <ExternalLink size={13} />
            </button>
          )}
        </div>
      </div>

      <div className="meta-row tabular-nums">
        <span>#{alert.id}</span>
        <span>{formatCameraSource(alert.camera_source)}</span>
        <span>{Math.round((alert.confidence || 0) * 100)}% match</span>
      </div>

      <p className="alert-summary">{alert.summary}</p>

      {/* preload="none" prevents starving the browser HTTP/1.1 connection pool */}
      <div className="evidence-frame">
        {clipSrc ? (
          <>
            <video
              key={clipSrc}
              className="evidence-media"
              src={clipSrc}
              poster={thumbSrc}
              preload="none"
              controls
              muted
              loop
              playsInline
            />
            <span className="clip-badge">
              <FileVideo size={12} />
              10s clip
            </span>
          </>
        ) : (
          <>
            <img
              className="evidence-media"
              src={thumbSrc}
              loading="lazy"
              alt={`Alert #${alert.id} snapshot`}
            />
            <div className="encoding-bar">
              <RefreshCw size={12} className="spin" />
              <span>Saving video clip…</span>
            </div>
          </>
        )}
      </div>

      <AiTriagePanel
        alertId={alert.id}
        triage={triage}
        apiBase={API_BASE}
        disabled={!isPending || busy}
        onUseNote={(text) => onNoteChange(alert.id, text)}
      />

      {isPending ? (
        <div className="review-box">
          <input
            type="text"
            className="note-input"
            placeholder="Add a review note (optional)…"
            value={noteValue || ''}
            onChange={(e) => onNoteChange(alert.id, e.target.value)}
            disabled={busy}
          />
          <div className="review-actions">
            <button
              type="button"
              className="btn btn-approve"
              onClick={() => onDecide(alert.id, 'APPROVED')}
              disabled={busy}
            >
              <CheckCircle2 size={15} />
              Approve Incident
            </button>
            <button
              type="button"
              className="btn btn-disapprove"
              onClick={() => onDecide(alert.id, 'DISAPPROVED')}
              disabled={busy}
            >
              <XCircle size={15} />
              Disapprove (False Alarm)
            </button>
          </div>
        </div>
      ) : (
        <div
          className={`decision-banner ${
            alert.status === 'APPROVED' ? 'approved' : 'disapproved'
          }`}
        >
          <div className="decision-banner-head">
            <span className="decision-label">
              {alert.status === 'APPROVED' ? (
                <CheckCircle2 size={14} />
              ) : (
                <XCircle size={14} />
              )}
              {alert.status === 'APPROVED' ? 'Verified incident' : 'Dismissed as false alarm'}
            </span>
            {alert.reviewed_at && (
              <span className="decision-time tabular-nums">
                {formatTimestamp(alert.reviewed_at)}
              </span>
            )}
          </div>
          {alert.manager_note && <p className="decision-note">“{alert.manager_note}”</p>}
        </div>
      )}
    </article>
  );
}
