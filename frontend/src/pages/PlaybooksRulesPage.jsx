import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Plus,
  RefreshCw,
  Sliders,
  XCircle,
} from 'lucide-react';
import {
  createRuleChangeProposal,
  decideRuleChange,
  getActivePlaybook,
  getPlaybooks,
  getRuleChanges,
  getWorkflowRuns,
  setActivePlaybook,
} from '../api/client';
import { RULE_FIELD_LABELS, formatTimestamp } from '../utils/formatters';

const WORKFLOW_DISPLAY = {
  security_ops: {
    title: 'Standard Incident Response Workflow',
    flow: 'On Approved → AI Summary → Ticket → Notify → Evidence ZIP · On Dismissed → False Alarm Log',
  },
  warehouse_safety: {
    title: 'Safety & Compliance Escalation Workflow',
    flow: 'On Approved → AI Summary → Compliance Log → Email Draft → Evidence Pack',
  },
};

export default function PlaybooksRulesPage({ rules, onRulesChanged }) {
  const [playbooks, setPlaybooks] = useState([]);
  const [activeInfo, setActiveInfo] = useState({ name: '', dry_run: true });
  const [runs, setRuns] = useState([]);
  const [ruleChanges, setRuleChanges] = useState([]);
  const [loading, setLoading] = useState(true);
  const [feedback, setFeedback] = useState({ type: '', text: '' });
  const [busyAction, setBusyAction] = useState('');

  // Proposal form
  const [proposalField, setProposalField] = useState('loiter_seconds');
  const [proposalValue, setProposalValue] = useState('');
  const [proposalReason, setProposalReason] = useState('');

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [pbs, active, runList, changes] = await Promise.all([
        getPlaybooks().catch(() => []),
        getActivePlaybook().catch(() => ({ name: '', dry_run: true })),
        getWorkflowRuns().catch(() => []),
        getRuleChanges().catch(() => []),
      ]);
      setPlaybooks(Array.isArray(pbs) ? pbs : []);
      if (active) setActiveInfo(active);
      setRuns(Array.isArray(runList) ? runList : []);
      setRuleChanges(Array.isArray(changes) ? changes : []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(loadAll, 0);
    return () => clearTimeout(t);
  }, [loadAll]);

  const handleActivatePlaybook = async (name) => {
    setBusyAction(`pb-${name}`);
    setFeedback({ type: '', text: '' });
    try {
      await setActivePlaybook(name);
      setActiveInfo((prev) => ({ ...prev, name }));
      setFeedback({ type: 'info', text: `Active response playbook switched to "${name}".` });
    } catch (err) {
      setFeedback({ type: 'error', text: err.message || 'Could not update active playbook.' });
    } finally {
      setBusyAction('');
    }
  };

  const handleCreateProposal = async (e) => {
    e.preventDefault();
    const numeric = Number(proposalValue);
    if (!Number.isFinite(numeric) || numeric <= 0) {
      setFeedback({ type: 'error', text: 'Enter a valid positive number for the new threshold.' });
      return;
    }
    setBusyAction('create-proposal');
    setFeedback({ type: '', text: '' });
    try {
      await createRuleChangeProposal({
        field: proposalField,
        new_value: numeric,
        reason: proposalReason.trim() || 'Updated from Playbooks & Rules console',
      });
      setProposalValue('');
      setProposalReason('');
      setFeedback({
        type: 'info',
        text: 'Rule change proposal created. Approve it below to apply.',
      });
      await loadAll();
    } catch (err) {
      setFeedback({ type: 'error', text: err.message || 'Could not create rule change proposal.' });
    } finally {
      setBusyAction('');
    }
  };

  const handleDecideProposal = async (id, verb) => {
    setBusyAction(`rc-${id}`);
    setFeedback({ type: '', text: '' });
    try {
      const res = await decideRuleChange(id, verb);
      setFeedback({
        type: 'info',
        text:
          verb === 'approve' && res?.restart_required
            ? 'Proposal approved. Restart monitoring for the new threshold to take effect.'
            : `Proposal ${verb === 'approve' ? 'approved' : 'rejected'}.`,
      });
      await loadAll();
      if (verb === 'approve') {
        onRulesChanged?.();
      }
    } catch (err) {
      setFeedback({ type: 'error', text: err.message || `Could not ${verb} proposal.` });
    } finally {
      setBusyAction('');
    }
  };

  const pendingChanges = ruleChanges.filter((c) => c.status === 'PENDING');
  const pastChanges = ruleChanges.filter((c) => c.status !== 'PENDING').slice(0, 10);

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

      <div className="two-col-grid">
        {/* Left: Response Playbooks */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2>Post-Incident Automated Workflows</h2>
              <span className="card-meta">
                Runs automatically after an incident is approved or dismissed ·{' '}
                {activeInfo.dry_run ? 'Dry-run mode' : 'Live execution mode'}
              </span>
            </div>
            <button
              type="button"
              className="icon-btn-sm"
              onClick={loadAll}
              title="Refresh playbooks"
              aria-label="Refresh playbooks"
            >
              <RefreshCw size={14} className={loading ? 'spin' : ''} />
            </button>
          </div>

          <div className="card-body stack-md">
            {playbooks.length === 0 ? (
              <div className="empty-state">
                <BookOpen size={24} />
                <h3>No playbooks loaded</h3>
                <p>Start the backend server to load response playbooks from the server.</p>
              </div>
            ) : (
              <div className="playbook-list">
                {playbooks.map((pb) => {
                  const isActive = activeInfo.name === pb.name;
                  const meta = WORKFLOW_DISPLAY[pb.name];
                  return (
                    <div key={pb.name} className={`playbook-item ${isActive ? 'active' : ''}`}>
                      <div className="playbook-copy">
                        <div className="badge-group">
                          <strong>{meta ? meta.title : pb.name}</strong>
                          <span className="rule-pill tabular-nums">{pb.name}</span>
                          {isActive && <span className="status-chip status-approved">Active</span>}
                          {!pb.valid && <span className="status-chip status-failed">Invalid</span>}
                        </div>
                        <p>{pb.description || pb.error || 'No description provided.'}</p>
                        {meta && <p className="muted-note">{meta.flow}</p>}
                      </div>
                      <button
                        type="button"
                        className={`btn ${isActive ? 'btn-secondary' : 'btn-primary'}`}
                        disabled={isActive || !pb.valid || busyAction === `pb-${pb.name}`}
                        onClick={() => handleActivatePlaybook(pb.name)}
                      >
                        {isActive ? 'Active' : 'Activate'}
                      </button>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="section-divider" />

            <div className="subhead-row">
              <h3>Recent Workflow Runs</h3>
              <span className="card-meta tabular-nums">{runs.length} recorded</span>
            </div>

            {runs.length === 0 ? (
              <p className="muted-note">
                No automated playbook runs yet. Approve an incident or run a dry-run from the
                Incidents page.
              </p>
            ) : (
              <div className="runs-list">
                {runs.slice(0, 8).map((run) => (
                  <div key={run.id} className="run-card">
                    <div className="run-card-head">
                      <span>
                        <strong>{run.playbook_name}</strong> · Alert #{run.alert_id}
                      </span>
                      <div className="badge-group">
                        {run.dry_run && <span className="chip-subtle">Dry run</span>}
                        <span
                          className={`status-chip status-${String(run.status || '').toLowerCase()}`}
                        >
                          {run.status}
                        </span>
                      </div>
                    </div>
                    <div className="run-steps">
                      {(run.steps || []).map((s, idx) => (
                        <div key={`${s.id || idx}`} className="run-step-row">
                          <span className="step-name">{s.id || s.action}</span>
                          <span className="step-status">{s.status || 'ok'}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right: Detection Rules & Governance Proposals */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2>Detection Rules &amp; Approvals</h2>
              <span className="card-meta tabular-nums">
                {pendingChanges.length} pending proposal{pendingChanges.length === 1 ? '' : 's'}
              </span>
            </div>
          </div>

          <div className="card-body stack-md">
            <div className="rules-table">
              {Object.entries(RULE_FIELD_LABELS).map(([field, meta]) => (
                <div key={field} className="rule-row">
                  <span>{meta.label}</span>
                  <strong className="tabular-nums">
                    {rules?.[field] ?? '—'} {meta.unit}
                  </strong>
                </div>
              ))}
            </div>

            <form className="proposal-form" onSubmit={handleCreateProposal}>
              <div className="subhead-row">
                <h3>
                  <Sliders size={14} /> Propose a threshold change
                </h3>
              </div>
              <div className="form-grid">
                <select
                  className="field-control"
                  value={proposalField}
                  onChange={(e) => setProposalField(e.target.value)}
                  aria-label="Rule field"
                >
                  {Object.entries(RULE_FIELD_LABELS).map(([field, meta]) => (
                    <option key={field} value={field}>
                      {meta.label} ({meta.unit})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  className="field-control tabular-nums"
                  placeholder={`New value (${RULE_FIELD_LABELS[proposalField]?.unit || ''})`}
                  value={proposalValue}
                  onChange={(e) => setProposalValue(e.target.value)}
                  required
                />
              </div>
              <div className="form-row-inline">
                <input
                  type="text"
                  className="field-control"
                  placeholder="Reason for change (e.g. reduce shift-change false alarms)…"
                  value={proposalReason}
                  onChange={(e) => setProposalReason(e.target.value)}
                />
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={busyAction === 'create-proposal'}
                >
                  <Plus size={15} />
                  Propose
                </button>
              </div>
            </form>

            <div className="section-divider" />

            <div className="subhead-row">
              <h3>Pending Approvals</h3>
              <span className="card-meta tabular-nums">{pendingChanges.length}</span>
            </div>

            {pendingChanges.length === 0 ? (
              <p className="muted-note">No pending rule-change proposals.</p>
            ) : (
              <div className="proposal-list">
                {pendingChanges.map((p) => {
                  const meta = RULE_FIELD_LABELS[p.field];
                  return (
                    <div key={p.id} className="proposal-card">
                      <div className="proposal-top">
                        <strong>{meta?.label || p.field}</strong>
                        <span className="tabular-nums">
                          {p.old_value} → <strong>{p.new_value}</strong> {meta?.unit || ''}
                        </span>
                      </div>
                      <p className="proposal-reason">
                        {p.reason || 'No reason provided'} · requested by {p.requested_by}
                      </p>
                      <div className="proposal-actions">
                        <button
                          type="button"
                          className="btn btn-approve"
                          disabled={busyAction === `rc-${p.id}`}
                          onClick={() => handleDecideProposal(p.id, 'approve')}
                        >
                          <CheckCircle2 size={14} />
                          Approve
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busyAction === `rc-${p.id}`}
                          onClick={() => handleDecideProposal(p.id, 'reject')}
                        >
                          <XCircle size={14} />
                          Reject
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {pastChanges.length > 0 && (
              <>
                <div className="subhead-row">
                  <h3>Recent Change History</h3>
                </div>
                <div className="history-list">
                  {pastChanges.map((c) => {
                    const meta = RULE_FIELD_LABELS[c.field];
                    return (
                      <div key={c.id} className="history-row">
                        <div className="history-left">
                          <span className="history-field">{meta?.label || c.field}</span>
                          <span className="history-vals tabular-nums">
                            {c.old_value} → {c.new_value}
                          </span>
                        </div>
                        <div className="badge-group">
                          <span className={`status-chip status-${c.status.toLowerCase()}`}>
                            {c.status}
                          </span>
                          {c.decided_at && (
                            <span className="history-date tabular-nums">
                              {formatTimestamp(c.decided_at)}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
