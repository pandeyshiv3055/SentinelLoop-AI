import { useCallback, useEffect, useState } from 'react';
import { Activity, X } from 'lucide-react';

/**
 * Managed AI Ops: cost / fallback telemetry, rule false-positive drift, and
 * pending rule-change proposals (a manager approves or rejects them here).
 */
export default function OpsPanel({ apiBase }) {
  const [open, setOpen] = useState(false);
  const [telemetry, setTelemetry] = useState(null);
  const [drift, setDrift] = useState(null);
  const [proposals, setProposals] = useState([]);
  const [message, setMessage] = useState('');

  const load = useCallback(async () => {
    try {
      const [t, d, p] = await Promise.all([
        fetch(`${apiBase}/api/ops/telemetry`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${apiBase}/api/ops/drift`).then((r) => (r.ok ? r.json() : null)),
        fetch(`${apiBase}/api/governance/rule-changes?status=PENDING`).then((r) => (r.ok ? r.json() : [])),
      ]);
      setTelemetry(t);
      setDrift(d);
      setProposals(p || []);
    } catch {
      setMessage('Could not reach the backend.');
    }
  }, [apiBase]);

  useEffect(() => {
    if (!open) return undefined;
    const first = setTimeout(load, 0);
    const timer = setInterval(load, 15000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [open, load]);

  const proposeFromDrift = async () => {
    const res = await fetch(`${apiBase}/api/ops/drift/propose`, { method: 'POST' });
    const data = res.ok ? await res.json() : { created: [] };
    setMessage(`${data.created.length} proposal(s) created for manager review.`);
    load();
  };

  const decide = async (id, verb) => {
    const res = await fetch(`${apiBase}/api/governance/rule-changes/${id}/${verb}`, { method: 'POST' });
    if (res.ok) {
      const data = await res.json();
      setMessage(
        verb === 'approve' && data.restart_required
          ? 'Approved. Restart monitoring for the new value to take effect.'
          : `Proposal ${verb}d.`
      );
    } else {
      setMessage(`Could not ${verb} (HTTP ${res.status}).`);
    }
    load();
  };

  const flagged = (drift?.groups || []).filter((g) => g.flagged);

  return (
    <>
      <button type="button" className="ops-fab" onClick={() => setOpen((v) => !v)} aria-label="Toggle AI operations panel">
        {open ? <X size={18} /> : <Activity size={18} />}
      </button>
      {open && (
        <div className="ops-panel" data-testid="ops-panel">
          <div className="ops-head">AI operations</div>
          {telemetry && (
            <dl className="ops-grid">
              <dt>Cost today</dt><dd>${telemetry.cost_today_usd}</dd>
              <dt>Cost / alert</dt><dd>${telemetry.cost_per_alert_usd}</dd>
              <dt>Calls today</dt><dd>{telemetry.calls_today}</dd>
              <dt>Fallback rate</dt><dd>{Math.round(telemetry.fallback_rate * 100)}%</dd>
              <dt>Latency p50 / p95</dt><dd>{telemetry.latency_p50_ms} / {telemetry.latency_p95_ms} ms</dd>
              <dt>Degraded triage</dt><dd>{Math.round(telemetry.degraded_rate * 100)}%</dd>
              <dt>Queue / dropped</dt><dd>{telemetry.queue_depth} / {telemetry.dropped_jobs}</dd>
            </dl>
          )}
          <div className="ops-section">Rule drift</div>
          {flagged.length === 0 && <p className="ops-muted">No drift detected.</p>}
          {flagged.map((g) => (
            <div key={`${g.rule_type}-${g.camera_source}`} className="ops-warning">
              {g.rule_type} on {g.camera_source}: {Math.round(g.false_positive_rate * 100)}% false alarms
              ({g.false_positives}/{g.reviewed})
              {g.recommendation && (
                <> — suggest {g.recommendation.field}: {g.recommendation.current} → {g.recommendation.suggested}</>
              )}
            </div>
          ))}
          {flagged.length > 0 && (
            <button type="button" className="ops-btn" onClick={proposeFromDrift}>Create proposals</button>
          )}
          <div className="ops-section">Pending rule proposals</div>
          {proposals.length === 0 && <p className="ops-muted">None.</p>}
          {proposals.map((p) => (
            <div key={p.id} className="ops-proposal">
              <div>{p.field}: {p.old_value} → <strong>{p.new_value}</strong></div>
              <small>{p.reason} ({p.requested_by})</small>
              <div className="ops-actions">
                <button type="button" className="ops-btn ops-approve" onClick={() => decide(p.id, 'approve')}>Approve</button>
                <button type="button" className="ops-btn" onClick={() => decide(p.id, 'reject')}>Reject</button>
              </div>
            </div>
          ))}
          {message && <p className="ops-muted">{message}</p>}
        </div>
      )}
    </>
  );
}
