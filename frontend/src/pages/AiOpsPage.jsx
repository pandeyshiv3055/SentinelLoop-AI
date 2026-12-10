import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ChevronUp,
  Cpu,
  RefreshCw,
  Search,
  Shield,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import {
  createDriftProposals,
  getGatewayHealth,
  getGovernanceSummary,
  getOpsDrift,
  getOpsTelemetry,
  reindexSopKnowledge,
  searchSopKnowledge,
} from '../api/client';
import { RULE_LABELS, formatCameraSource, formatCurrency, formatRuleLabel } from '../utils/formatters';

export default function AiOpsPage() {
  const [telemetry, setTelemetry] = useState(null);
  const [summary, setSummary] = useState(null);
  const [drift, setDrift] = useState(null);
  const [gateway, setGateway] = useState(null);
  const [loading, setLoading] = useState(true);
  const [feedback, setFeedback] = useState({ type: '', text: '' });
  const [proposing, setProposing] = useState(false);
  const [govOpen, setGovOpen] = useState(false);

  // SOP Knowledge Base search
  const [ragQuery, setRagQuery] = useState('');
  const [ragRuleType, setRagRuleType] = useState('RESTRICTED_ZONE_INTRUSION');
  const [ragResults, setRagResults] = useState([]);
  const [ragBusy, setRagBusy] = useState(false);
  const [reindexing, setReindexing] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [t, s, d, g] = await Promise.all([
        getOpsTelemetry().catch(() => null),
        getGovernanceSummary().catch(() => null),
        getOpsDrift().catch(() => null),
        getGatewayHealth().catch(() => null),
      ]);
      setTelemetry(t);
      setSummary(s);
      setDrift(d);
      setGateway(g);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const first = setTimeout(loadAll, 0);
    const interval = setInterval(loadAll, 15000);
    return () => {
      clearTimeout(first);
      clearInterval(interval);
    };
  }, [loadAll]);

  const handleProposeFromDrift = async () => {
    setProposing(true);
    setFeedback({ type: '', text: '' });
    try {
      const res = await createDriftProposals();
      const count = res?.created?.length || 0;
      setFeedback({
        type: 'info',
        text: `${count} rule-change proposal${count === 1 ? '' : 's'} created. Review and approve them in Playbooks & Rules.`,
      });
      await loadAll();
    } catch (err) {
      setFeedback({ type: 'error', text: err.message || 'Could not create drift proposals.' });
    } finally {
      setProposing(false);
    }
  };

  const handleRagSearch = async (e) => {
    e.preventDefault();
    const q = ragQuery.trim();
    if (!q) return;
    setRagBusy(true);
    setFeedback({ type: '', text: '' });
    try {
      const rows = await searchSopKnowledge(q, ragRuleType, 5);
      setRagResults(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setRagResults([]);
      setFeedback({
        type: 'error',
        text:
          err.status === 503
            ? 'AI features are currently disabled on the server.'
            : err.message || 'SOP search failed.',
      });
    } finally {
      setRagBusy(false);
    }
  };

  const handleReindex = async () => {
    setReindexing(true);
    setFeedback({ type: '', text: '' });
    try {
      const res = await reindexSopKnowledge();
      setFeedback({
        type: 'info',
        text: `SOP knowledge base reindexed (${res?.chunks_indexed ?? 0} sections indexed).`,
      });
    } catch (err) {
      setFeedback({
        type: 'error',
        text:
          err.status === 503
            ? 'AI features are currently disabled on the server.'
            : err.message || 'Could not reindex SOP documents.',
      });
    } finally {
      setReindexing(false);
    }
  };

  const flaggedGroups = (drift?.groups || []).filter((g) => g.flagged);
  const allGroups = drift?.groups || [];
  const agreementPct =
    summary?.ai_human_agreement_rate != null
      ? `${Math.round(summary.ai_human_agreement_rate * 100)}%`
      : '—';

  return (
    <div className="stack-page">
      {feedback.text && (
        <div
          className={feedback.type === 'error' ? 'banner-error' : 'info-banner'}
          role={feedback.type === 'error' ? 'alert' : 'status'}
        >
          {feedback.type === 'error' && <AlertTriangle size={16} />}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Top KPI Grid */}
      <section className="kpi-grid" aria-label="AI operations summary">
        <div className="card kpi-card">
          <span className="kpi-label">AI spend today</span>
          <strong className="kpi-value tabular-nums">
            {telemetry ? formatCurrency(telemetry.cost_today_usd) : '—'}
          </strong>
          <span className="kpi-sub tabular-nums">
            {telemetry ? `${formatCurrency(telemetry.cost_per_alert_usd)} / alert` : 'Waiting for data'}
          </span>
        </div>

        <div className="card kpi-card">
          <span className="kpi-label">AI–Human agreement</span>
          <strong className="kpi-value tabular-nums">{agreementPct}</strong>
          <span className="kpi-sub tabular-nums">
            {summary ? `${summary.human_reviews} reviewed alerts` : 'No reviews yet'}
          </span>
        </div>

        <div className="card kpi-card">
          <span className="kpi-label">Response latency (p50 / p95)</span>
          <strong className="kpi-value tabular-nums">
            {telemetry ? `${telemetry.latency_p50_ms} / ${telemetry.latency_p95_ms} ms` : '—'}
          </strong>
          <span className="kpi-sub tabular-nums">
            {telemetry ? `${telemetry.calls_today} AI calls today` : 'No calls today'}
          </span>
        </div>

        <div className="card kpi-card">
          <span className="kpi-label">Reliability &amp; queue</span>
          <strong className="kpi-value tabular-nums">
            {telemetry ? `${Math.round((telemetry.fallback_rate || 0) * 100)}% fallback` : '—'}
          </strong>
          <span className="kpi-sub tabular-nums">
            {telemetry
              ? `Queue: ${telemetry.queue_depth} · Dropped: ${telemetry.dropped_jobs}`
              : 'Idle'}
          </span>
        </div>
      </section>

      {telemetry?.runtime && (
        <section className="card" aria-label="Modernized runtime architecture" style={{ padding: '12px 16px' }}>
          <div className="badge-group" style={{ justifyContent: 'space-between' }}>
            <strong>Modernized Runtime &amp; Pipeline</strong>
            <span className="card-meta">Live adapters &amp; decoupled event architecture</span>
          </div>
          <div className="gov-checks" style={{ marginTop: 8 }}>
            <span className="gov-check-chip neutral">
              Stream: {telemetry.runtime.stream_mode}
            </span>
            <span className="gov-check-chip neutral">
              DB: {telemetry.runtime.database_engine}
            </span>
            <span className="gov-check-chip neutral">
              Storage Adapter: {telemetry.runtime.storage_backend}
            </span>
            <span className="gov-check-chip pass">
              Face Blur: {telemetry.runtime.face_blur_enabled ? 'ON' : 'OFF'}
            </span>
            <span className="gov-check-chip neutral">
              OTel Tracing: {telemetry.runtime.otel_enabled ? 'ON' : 'Local'}
            </span>
            {telemetry.runtime.vision_chain?.length > 0 && (
              <span className="gov-check-chip neutral">
                Vision Fallback: {telemetry.runtime.vision_chain.join(' → ')}
              </span>
            )}
          </div>
        </section>
      )}

      {/* Hidden-by-default collapsible AI Governance & Safety Pipeline */}
      <div className="gov-drawer" data-testid="aiops-governance-drawer">
        <button
          type="button"
          className="gov-drawer-toggle"
          aria-expanded={govOpen}
          onClick={() => setGovOpen((v) => !v)}
        >
          <span className="gov-toggle-left">
            <ShieldCheck size={15} />
            <strong>AI Governance &amp; Safety Pipeline</strong>
            <span className="gov-status-pill">Active Across All Triage Calls</span>
          </span>
          {govOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
        </button>

        {govOpen && (
          <div className="gov-drawer-body">
            <div className="gov-stage">
              <div className="gov-stage-title">1. Before Sending to AI (Input Protection)</div>
              <div className="gov-item-list">
                <div className="gov-item">
                  <span className="gov-check-chip pass">
                    Faces Blurred for Cloud AI: {telemetry?.runtime?.face_blur_enabled === false ? 'OFF' : 'ON'}
                  </span>
                  <p className="gov-meaning">
                    Faces are automatically blurred before images leave your server for external AI. Live video stays clear for operators.
                  </p>
                </div>
                <div className="gov-item">
                  <span className="gov-check-chip pass">
                    Blocked Hack Attempts (Prompt Injection)
                  </span>
                  <p className="gov-meaning">
                    Camera labels and notes are cleaned and isolated so nothing can trick or hijack the AI.
                  </p>
                </div>
                <div className="gov-item">
                  <span className="gov-check-chip pass">
                    Personal Info Hidden (Before AI)
                  </span>
                  <p className="gov-meaning">
                    Emails, phone numbers, and API keys are masked as [REDACTED] before AI sees them.
                  </p>
                </div>
              </div>
            </div>

            <div className="gov-stage">
              <div className="gov-stage-title">2. During AI Analysis (Safety Rules)</div>
              <div className="gov-item-list">
                <div className="gov-item">
                  <span className="gov-check-chip pass">Safe Output Format (Structured Lock)</span>
                  <p className="gov-meaning">
                    AI must reply in a strict, pre-approved format — no free-form commands allowed.
                  </p>
                </div>
                <div className="gov-item">
                  <span className="gov-check-chip pass">Critical Alert Protection</span>
                  <p className="gov-meaning">
                    Serious threats (weapons, fights, intrusions) cannot be downgraded to low risk by mistake.
                  </p>
                </div>
              </div>
            </div>

            <div className="gov-stage">
              <div className="gov-stage-title">3. After AI Replies (Leak &amp; Decision Check)</div>
              <div className="gov-item-list">
                <div className="gov-item">
                  <span className="gov-check-chip pass">No Private Info Leaked (After AI)</span>
                  <p className="gov-meaning">
                    AI&apos;s reply is scanned again before showing it to you so no private details leak out.
                  </p>
                </div>
                <div className="gov-item">
                  <span className="gov-check-chip pass">Human Approval Required</span>
                  <p className="gov-meaning">
                    AI only gives advice — a human manager must approve or dismiss every alert.
                  </p>
                </div>
              </div>
              {summary && (
                <div className="gov-cta-row">
                  <span className="gov-check-chip neutral">
                    Human Reviews: {summary.human_reviews} · AI Triage Coverage: {summary.triage_count ?? summary.human_reviews}
                  </span>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="two-col-grid">
        {/* Left: False-Alarm Drift & Gateway Health */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2>Rule Drift &amp; False-Alarm Monitor</h2>
              <span className="card-meta tabular-nums">
                {flaggedGroups.length} flagged rule{flaggedGroups.length === 1 ? '' : 's'}
              </span>
            </div>
            <div className="queue-header-actions">
              {flaggedGroups.length > 0 && (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={handleProposeFromDrift}
                  disabled={proposing}
                >
                  <Sparkles size={14} />
                  {proposing ? 'Creating…' : 'Create proposals'}
                </button>
              )}
              <button
                type="button"
                className="icon-btn-sm"
                onClick={loadAll}
                title="Refresh metrics"
                aria-label="Refresh metrics"
              >
                <RefreshCw size={14} className={loading ? 'spin' : ''} />
              </button>
            </div>
          </div>

          <div className="card-body stack-md">
            {allGroups.length === 0 ? (
              <div className="empty-state">
                <Activity size={24} />
                <h3>No drift data yet</h3>
                <p>Review more alerts so SentinelLoop can measure false-alarm rates per rule and camera.</p>
              </div>
            ) : (
              <div className="drift-list">
                {allGroups.map((g) => (
                  <div
                    key={`${g.rule_type}-${g.camera_source}`}
                    className={`drift-card ${g.flagged ? 'flagged' : ''}`}
                  >
                    <div className="drift-top">
                      <strong>{formatRuleLabel(g.rule_type)}</strong>
                      <span className={`sev-pill ${g.flagged ? 'high' : 'low'} tabular-nums`}>
                        {Math.round(g.false_positive_rate * 100)}% false alarms
                      </span>
                    </div>
                    <div className="drift-meta tabular-nums">
                      <span>{formatCameraSource(g.camera_source)}</span>
                      <span>
                        {g.false_positives} of {g.reviewed} dismissed
                      </span>
                    </div>
                    {g.recommendation && (
                      <p className="drift-reco tabular-nums">
                        Suggested adjustment: <strong>{g.recommendation.field}</strong>{' '}
                        {g.recommendation.current} → <strong>{g.recommendation.suggested}</strong>
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}

            <div className="section-divider" />

            <div className="subhead-row">
              <h3>
                <Cpu size={14} /> AI Gateway &amp; Privacy Status
              </h3>
            </div>

            {gateway ? (
              <div className="rules-table">
                {Object.entries(gateway).map(([key, val]) => {
                  if (key === 'face_blur' && val && typeof val === 'object') {
                    return (
                      <div key={key} className="rule-row">
                        <span>
                          <Shield size={13} /> Automatic face blur
                        </span>
                        <span
                          className={`status-chip ${
                            val.enabled && val.detector_available
                              ? 'status-approved'
                              : 'status-partial'
                          }`}
                        >
                          {val.enabled
                            ? val.detector_available
                              ? 'Active'
                              : 'Enabled (detector missing)'
                            : 'Disabled'}
                        </span>
                      </div>
                    );
                  }
                  const label =
                    typeof val === 'object' && val !== null
                      ? val.configured === false
                        ? 'Not configured'
                        : val.circuit_open
                          ? 'Circuit open'
                          : val.model || 'Ready'
                      : String(val);
                  return (
                    <div key={key} className="rule-row">
                      <span>{key}</span>
                      <span className="card-meta">{label}</span>
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="muted-note">Gateway health information unavailable.</p>
            )}

            {Array.isArray(telemetry?.recent_errors) && telemetry.recent_errors.length > 0 && (
              <div className="drift-list" aria-label="Recent gateway provider errors">
                {telemetry.recent_errors.map((err, idx) => (
                  <div key={`${err.created_at || idx}-${idx}`} className="drift-card flagged">
                    <div className="drift-top">
                      <strong>
                        {err.task} · {err.model || 'gateway'}
                      </strong>
                    </div>
                    <p className="drift-reco">{err.error_detail}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right: SOP Knowledge Base Search */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2>SOP Knowledge Base</h2>
              <span className="card-meta">Search security procedures used by AI triage</span>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={handleReindex}
              disabled={reindexing}
            >
              <RefreshCw size={14} className={reindexing ? 'spin' : ''} />
              {reindexing ? 'Reindexing…' : 'Reindex SOPs'}
            </button>
          </div>

          <div className="card-body stack-md">
            <form className="rag-form" onSubmit={handleRagSearch}>
              <div className="form-row-inline">
                <div className="search-field">
                  <Search size={15} />
                  <input
                    type="text"
                    value={ragQuery}
                    onChange={(e) => setRagQuery(e.target.value)}
                    placeholder="Ask about escalation procedures, schedules, or bag checks…"
                    aria-label="Search SOP knowledge base"
                  />
                </div>
                <button type="submit" className="btn btn-primary" disabled={ragBusy || !ragQuery.trim()}>
                  {ragBusy ? 'Searching…' : 'Search'}
                </button>
              </div>
              <div className="inline-field">
                <label htmlFor="rag-rule-select">Context rule</label>
                <select
                  id="rag-rule-select"
                  className="field-control"
                  value={ragRuleType}
                  onChange={(e) => setRagRuleType(e.target.value)}
                >
                  {Object.entries(RULE_LABELS).map(([key, label]) => (
                    <option key={key} value={key}>
                      {label}
                    </option>
                  ))}
                </select>
              </div>
            </form>

            {ragResults.length === 0 ? (
              <div className="empty-state">
                <BookOpen size={24} />
                <h3>Search operating procedures</h3>
                <p>
                  Enter a scenario above (for example, “contractor after hours” or “unattended
                  backpack”) to see the exact SOP passages AI triage cites.
                </p>
              </div>
            ) : (
              <div className="rag-results">
                {ragResults.map((hit, idx) => (
                  <div key={`${hit.doc_id}-${hit.section}-${idx}`} className="rag-card">
                    <div className="rag-card-head">
                      <strong>
                        {hit.doc_id} · §{hit.section}
                      </strong>
                      {hit.score != null && (
                        <span className="chip-subtle tabular-nums">
                          {Math.round(hit.score * 100)}% match
                        </span>
                      )}
                    </div>
                    <p>{hit.snippet}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
