import { CheckCircle2, Clock, Cpu, ExternalLink, FileVideo, RefreshCw, XCircle } from 'lucide-react';
import { API_BASE, resolveMediaUrl } from '../../api/client';
import { formatCameraSource, formatRuleLabel, formatTimestamp } from '../../utils/formatters';
import AiTriagePanel from '../AiTriagePanel';

function parseMetadata(raw) {
  if (!raw) return null;
  if (typeof raw === 'object') return raw;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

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
  const meta = parseMetadata(alert.metadata_json);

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
          <span className="meta-inline tabular-nums">
            #{alert.id} · {formatCameraSource(alert.camera_source)} · {Math.round((alert.confidence || 0) * 100)}% match
          </span>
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

      <div className="alert-card-split">
        {/* Left: Video frame */}
        <div className="alert-card-media-col">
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
        </div>

        {/* Right: 1st YOLO Inference, 2nd AI Triage + Review actions */}
        <div className="alert-card-analysis-col">
          <div className="yolo-inference-box" data-testid="yolo-inference-box">
            <div className="yolo-inference-head">
              <Cpu size={14} />
              <strong>YOLO Inference</strong>
              <span className="yolo-rule-tag">{formatRuleLabel(alert.rule_type)}</span>
              <span className="yolo-conf-tag tabular-nums">
                {Math.round((alert.confidence || 0) * 100)}% conf
              </span>
            </div>
            <p className="alert-summary">{alert.summary}</p>
            {meta && (
              <div className="yolo-meta-chips tabular-nums">
                {meta.zone_name && <span className="yolo-chip">Zone: {meta.zone_name}</span>}
                {meta.weapon_class && <span className="yolo-chip">Object: {meta.weapon_class}</span>}
                {meta.duration_sec != null && (
                  <span className="yolo-chip">Duration: {Number(meta.duration_sec).toFixed(1)}s</span>
                )}
              </div>
            )}
          </div>

          <AiTriagePanel
            alertId={alert.id}
            triage={triage}
            apiBase={API_BASE}
            disabled={!isPending || busy}
            showThinking={isPending}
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
        </div>
      </div>
    </article>
  );
}
