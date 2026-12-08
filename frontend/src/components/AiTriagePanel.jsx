import { useEffect, useState } from 'react';
import { Bot, ClipboardPaste, ShieldAlert } from 'lucide-react';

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
export default function AiTriagePanel({ alertId, triage, apiBase, onUseNote, disabled }) {
  const [fetched, setFetched] = useState(null);

  useEffect(() => {
    if (triage) return undefined;
    let cancelled = false;
    fetch(`${apiBase}/api/ai/triage/${alertId}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!cancelled && data) setFetched(data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [alertId, apiBase, triage]);

  const data = triage || fetched;
  if (!data) return null;

  const level = String(data.risk_level || 'MEDIUM').toLowerCase();
  const citations = data.sop_citations || [];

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
      {data.scene_description && <p className="ai-scene">{data.scene_description}</p>}
      {data.rationale && <p className="ai-rationale">{data.rationale}</p>}
      {citations.length > 0 && (
        <ul className="ai-citations">
          {citations.map((c) => (
            <li key={`${c.doc_id}#${c.section}`} title={c.snippet}>
              {c.doc_id} §{c.section}
            </li>
          ))}
        </ul>
      )}
      {data.drafted_manager_note && !disabled && (
        <button
          type="button"
          className="ai-use-note"
          onClick={() => onUseNote(data.drafted_manager_note)}
        >
          <ClipboardPaste size={13} /> Use AI note
        </button>
      )}
      <p className="ai-disclaimer">AI-generated — verify before acting.</p>
    </div>
  );
}
