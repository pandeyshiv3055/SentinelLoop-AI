import { useEffect, useState } from 'react';
import { Bot, ClipboardPaste, Film, RefreshCw, ShieldAlert } from 'lucide-react';
import { formatBehavioralIntent } from '../utils/formatters';

const RECOMMENDATION_LABELS = {
  LIKELY_FALSE_ALARM: 'Likely false alarm',
  NEEDS_REVIEW: 'Needs review',
  ESCALATE: 'Escalate immediately',
};

/**
 * AI triage advice for one alert. Advisory only: "Use AI note" fills the
 * note textbox; the manager still has to press Approve / Disapprove.
 * Renders nothing when no triage exists (AI disabled or not ready yet).
 */
export default function AiTriagePanel({
  alertId,
  triage,
  apiBase,
  onUseNote,
  disabled,
  onRerun,
  rerunning = false,
  showThinking = false,
}) {
  const [fetched, setFetched] = useState(null);
  const [loading, setLoading] = useState(false);
  const [expandedCite, setExpandedCite] = useState(null);

  useEffect(() => {
    if (triage) return undefined;
    let cancelled = false;
    setLoading(true);
    fetch(`${apiBase}/api/ai/triage/${alertId}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) setFetched(data);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [alertId, apiBase, triage]);

  const data = triage || fetched;
  if (!data) {
    if (!showThinking && !rerunning) return null;
    return (
      <div className="ai-triage ai-triage-thinking" data-testid="ai-triage-thinking">
        <div className="ai-triage-head">
          <Bot size={14} />
          <strong>AI triage</strong>
          <span className="ai-thinking-pill">
            <RefreshCw size={11} className="spin" /> Thinking…
          </span>
        </div>
        <p className="ai-thinking-text">
          {loading
            ? 'Checking AI triage status…'
            : 'Analyzing keyframes, behavioral context & SOPs…'}
        </p>
      </div>
    );
  }

  const level = String(data.risk_level || 'MEDIUM').toLowerCase();
  const citations = data.sop_citations || [];
  const intent = formatBehavioralIntent(data.behavioral_intent);
  const frames = Number(data.vision_frames || 0);

  return (
    <div className={`ai-triage ai-triage-${level}`} data-testid="ai-triage-panel">
      <div className="ai-triage-head">
        <Bot size={14} />
        <strong>AI triage</strong>
        <span className={`ai-badge ai-badge-${level}`}>{data.risk_level} risk</span>
        <span className="ai-reco">
          {RECOMMENDATION_LABELS[data.recommendation] || data.recommendation}
        </span>
        {data.degraded && (
          <span className="ai-degraded" title="AI model unavailable; default advice shown">
            <ShieldAlert size={12} /> degraded
          </span>
        )}
      </div>
      {(intent || frames > 1) && (
        <div className="ai-intent-row">
          {intent && (
            <span
              className={`ai-intent-pill tone-${intent.tone}`}
              data-testid="behavioral-intent-pill"
              title="Behavioral intent inferred by the vision model"
            >
              {intent.label}
            </span>
          )}
          {frames > 1 && (
            <span className="ai-frames-chip" title="Face-blurred chronological keyframes sent to the vision model">
              <Film size={12} /> {frames}-frame sequence
            </span>
          )}
          {data.corroborates_rule === false && (
            <span className="ai-frames-chip warn" title="Vision did not corroborate the detector rule">
              not corroborated
            </span>
          )}
        </div>
      )}
      {data.scene_description && <p className="ai-scene">{data.scene_description}</p>}
      {data.temporal_progression && (
        <p className="ai-temporal" data-testid="temporal-progression">
          <strong>Frames 1 → {frames > 1 ? frames : 5}:</strong> {data.temporal_progression}
        </p>
      )}
      {data.rationale && <p className="ai-rationale">{data.rationale}</p>}
      {citations.length > 0 && (
        <ul className="ai-citations">
          {citations.map((c) => {
            const key = `${c.doc_id}#${c.section}`;
            const isOpen = expandedCite === key;
            return (
              <li key={key} title={c.snippet}>
                <button
                  type="button"
                  className="cite-toggle"
                  onClick={() => setExpandedCite(isOpen ? null : key)}
                >
                  {c.doc_id} §{c.section}
                </button>
                {isOpen && c.snippet && <p className="cite-snippet">{c.snippet}</p>}
              </li>
            );
          })}
        </ul>
      )}
      {((data.drafted_manager_note && !disabled) || onRerun) && (
        <div className="ai-triage-actions">
          {data.drafted_manager_note && !disabled && (
            <button
              type="button"
              className="ai-use-note"
              onClick={() => onUseNote(data.drafted_manager_note)}
            >
              <ClipboardPaste size={13} /> Use AI note
            </button>
          )}
          {onRerun && (
            <button
              type="button"
              className="ai-use-note"
              onClick={() => onRerun(alertId)}
              disabled={rerunning}
            >
              <RefreshCw size={13} className={rerunning ? 'spin' : ''} />
              {rerunning ? 'Queueing…' : 'Re-run AI'}
            </button>
          )}
        </div>
      )}
      <p className="ai-disclaimer">AI-generated — verify before acting.</p>
    </div>
  );
}
