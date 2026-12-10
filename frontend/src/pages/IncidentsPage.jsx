import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Columns2,
  Eye,
  History,
  LayoutGrid,
  MessageSquare,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Workflow,
  X,
  XCircle,
} from 'lucide-react';
import {
  API_BASE,
  dryRunWorkflow,
  getAuditLineage,
  getGovernanceSummary,
  getWorkflowRuns,
  rerunAlertTriage,
  resolveMediaUrl,
} from '../api/client';
import {
  formatCameraSource,
  formatRelativeTime,
  formatRuleLabel,
  formatTimestamp,
} from '../utils/formatters';
import AiTriagePanel from '../components/AiTriagePanel';
import ActivityTimeline from '../components/incidents/ActivityTimeline';
import EvidencePlayer from '../components/incidents/EvidencePlayer';
import HoverClipThumb from '../components/incidents/HoverClipThumb';

export default function IncidentsPage({
  alertsState,
  initialSelectedId = null,
  onAskCopilot,
  onJumpToLive,
}) {
  const {
    alerts,
    counts,
    aiTriage,
    noteDrafts,
    setNoteDraft,
    reviewingIds,
    refreshAlerts,
    submitDecision,
  } = alertsState;

  const [viewMode, setViewMode] = useState('split'); // 'split' | 'grid'
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [severityFilter, setSeverityFilter] = useState('ALL');
  const [ruleFilter, setRuleFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedId, setSelectedId] = useState(initialSelectedId);
  const [selectedBulkIds, setSelectedBulkIds] = useState([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [detailTab, setDetailTab] = useState('overview'); // 'overview' | 'audit' | 'workflows'
  const [lightboxOpen, setLightboxOpen] = useState(false);

  const [govSummary, setGovSummary] = useState(null);
  const [auditRows, setAuditRows] = useState([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [workflowRuns, setWorkflowRuns] = useState([]);
  const [runsLoading, setRunsLoading] = useState(false);
  const [actionFeedback, setActionFeedback] = useState('');
  const [rerunningId, setRerunningId] = useState(null);
  const [dryRunning, setDryRunning] = useState(false);
  const [govOpen, setGovOpen] = useState(false);
  const [fetchedTriage, setFetchedTriage] = useState(null);

  useEffect(() => {
    const t = setTimeout(() => {
      getGovernanceSummary()
        .then((data) => {
          if (data) setGovSummary(data);
        })
        .catch(() => {});
    }, 0);
    return () => clearTimeout(t);
  }, [alerts.length]);

  const filteredAlerts = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return alerts.filter((a) => {
      if (statusFilter !== 'ALL' && a.status !== statusFilter) return false;
      if (severityFilter !== 'ALL' && a.severity !== severityFilter) return false;
      if (ruleFilter !== 'ALL' && a.rule_type !== ruleFilter) return false;
      if (q) {
        const hay = [
          `#${a.id}`,
          a.summary,
          formatRuleLabel(a.rule_type),
          a.camera_source,
          a.manager_note || '',
        ]
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [alerts, statusFilter, severityFilter, ruleFilter, searchQuery]);

  const activeAlert = useMemo(() => {
    if (filteredAlerts.length === 0) return null;
    return filteredAlerts.find((a) => a.id === selectedId) || filteredAlerts[0];
  }, [filteredAlerts, selectedId]);

  const loadInspectorData = useCallback(async (alertId) => {
    if (!alertId) return;
    setAuditLoading(true);
    setRunsLoading(true);
    setFetchedTriage(null);
    try {
      const [audit, runs, tri] = await Promise.all([
        getAuditLineage(alertId).catch(() => []),
        getWorkflowRuns(alertId).catch(() => []),
        fetch(`${API_BASE}/api/ai/triage/${alertId}`)
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      ]);
      setAuditRows(Array.isArray(audit) ? audit : []);
      setWorkflowRuns(Array.isArray(runs) ? runs : []);
      setFetchedTriage(tri);
    } finally {
      setAuditLoading(false);
      setRunsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!activeAlert?.id) return undefined;
    const t = setTimeout(() => {
      loadInspectorData(activeAlert.id);
    }, 0);
    return () => clearTimeout(t);
  }, [activeAlert?.id, loadInspectorData]);

  // Keyboard shortcuts in split mode: Up/Down to navigate, A approve, D false alarm
  useEffect(() => {
    const onKeyDown = (e) => {
      const tag = e.target?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || lightboxOpen || viewMode !== 'split') {
        return;
      }
      if (!activeAlert || filteredAlerts.length === 0) return;

      const idx = filteredAlerts.findIndex((a) => a.id === activeAlert.id);
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        const next = filteredAlerts[Math.min(idx + 1, filteredAlerts.length - 1)];
        if (next) setSelectedId(next.id);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        const prev = filteredAlerts[Math.max(idx - 1, 0)];
        if (prev) setSelectedId(prev.id);
      } else if (
        (e.key === 'a' || e.key === 'A') &&
        activeAlert.status === 'PENDING' &&
        !reviewingIds[activeAlert.id]
      ) {
        submitDecision(activeAlert.id, 'APPROVED');
      } else if (
        (e.key === 'd' || e.key === 'D') &&
        activeAlert.status === 'PENDING' &&
        !reviewingIds[activeAlert.id]
      ) {
        submitDecision(activeAlert.id, 'DISAPPROVED');
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeAlert, filteredAlerts, lightboxOpen, reviewingIds, submitDecision, viewMode]);

  const toggleBulkSelect = (alertId) => {
    setSelectedBulkIds((prev) =>
      prev.includes(alertId) ? prev.filter((id) => id !== alertId) : [...prev, alertId]
    );
  };

  const pendingInSelection = useMemo(
    () =>
      selectedBulkIds.filter((id) => {
        const found = alerts.find((a) => a.id === id);
        return found && found.status === 'PENDING';
      }),
    [alerts, selectedBulkIds]
  );

  const handleBulkDecision = async (decision) => {
    if (pendingInSelection.length === 0 || bulkBusy) return;
    setBulkBusy(true);
    setActionFeedback('');
    try {
      for (const id of pendingInSelection) {
        await submitDecision(id, decision);
      }
      setActionFeedback(
        `${pendingInSelection.length} alert${pendingInSelection.length === 1 ? '' : 's'} marked as ${
          decision === 'APPROVED' ? 'verified' : 'false alarm'
        }.`
      );
      setSelectedBulkIds([]);
    } finally {
      setBulkBusy(false);
    }
  };

  const handleRerunTriage = async (alertId) => {
    setRerunningId(alertId);
    setActionFeedback('');
    try {
      await rerunAlertTriage(alertId);
      setActionFeedback('AI triage queued. Results will appear automatically when ready.');
    } catch (err) {
      setActionFeedback(err.message || 'Could not queue AI triage.');
    } finally {
      setRerunningId(null);
    }
  };

  const handleDryRun = async (alertId) => {
    setDryRunning(true);
    setActionFeedback('');
    try {
      await dryRunWorkflow(alertId);
      setActionFeedback('Playbook dry-run completed and recorded below.');
      await loadInspectorData(alertId);
      setDetailTab('workflows');
    } catch (err) {
      setActionFeedback(err.message || 'Could not run playbook dry-run.');
    } finally {
      setDryRunning(false);
    }
  };

  const handleDecide = async (alertId, decision) => {
    const updated = await submitDecision(alertId, decision);
    if (updated) {
      setTimeout(() => loadInspectorData(alertId), 600);
    }
  };

  const reviewedCount = counts.APPROVED + counts.DISAPPROVED;
  const falseAlarmPct =
    reviewedCount > 0 ? `${Math.round((counts.DISAPPROVED / reviewedCount) * 100)}%` : '—';
  const aiAgreementPct =
    govSummary?.ai_human_agreement_rate != null
      ? `${Math.round(govSummary.ai_human_agreement_rate * 100)}%`
      : '—';

  const thumbSrc = activeAlert ? resolveMediaUrl(activeAlert.thumbnail_url) : '';
  const clipSrc = activeAlert ? resolveMediaUrl(activeAlert.clip_url) : '';

  return (
    <div className="incidents-layout">
      {/* Shift Summary Pulse Strip */}
      <div className="shift-pulse-strip" aria-label="Shift summary metrics">
        <button
          type="button"
          className={`card pulse-stat ${statusFilter === 'PENDING' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'PENDING' ? 'ALL' : 'PENDING')}
        >
          <span className="pulse-label">Pending review</span>
          <strong className="pulse-val tabular-nums">{counts.PENDING}</strong>
        </button>
        <button
          type="button"
          className={`card pulse-stat ${statusFilter === 'APPROVED' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'APPROVED' ? 'ALL' : 'APPROVED')}
        >
          <span className="pulse-label">Verified incidents</span>
          <strong className="pulse-val tabular-nums">{counts.APPROVED}</strong>
        </button>
        <button
          type="button"
          className={`card pulse-stat ${statusFilter === 'DISAPPROVED' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'DISAPPROVED' ? 'ALL' : 'DISAPPROVED')}
        >
          <span className="pulse-label">False-alarm rate</span>
          <strong className="pulse-val tabular-nums">{falseAlarmPct}</strong>
        </button>
        <div className="card pulse-stat static">
          <span className="pulse-label">AI–Human agreement</span>
          <strong className="pulse-val tabular-nums">{aiAgreementPct}</strong>
        </div>
      </div>

      {/* Toolbar */}
      <div className="card incidents-toolbar">
        <div className="search-field">
          <Search size={15} />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by alert ID, summary, camera, or note…"
            aria-label="Search incidents"
          />
          {searchQuery && (
            <button
              type="button"
              className="clear-search-btn"
              onClick={() => setSearchQuery('')}
              aria-label="Clear search"
            >
              <X size={14} />
            </button>
          )}
        </div>

        <div className="toolbar-filters">
          <select
            className="filter-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
          >
            <option value="ALL">All statuses ({counts.ALL})</option>
            <option value="PENDING">Pending ({counts.PENDING})</option>
            <option value="APPROVED">Approved ({counts.APPROVED})</option>
            <option value="DISAPPROVED">Dismissed ({counts.DISAPPROVED})</option>
          </select>

          <select
            className="filter-select"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            aria-label="Filter by severity"
          >
            <option value="ALL">All severities</option>
            <option value="HIGH">High severity</option>
            <option value="MEDIUM">Medium severity</option>
          </select>

          <select
            className="filter-select"
            value={ruleFilter}
            onChange={(e) => setRuleFilter(e.target.value)}
            aria-label="Filter by rule"
          >
            <option value="ALL">All rules</option>
            <option value="UNAUTHORIZED_GATE_ENTRY">Unauthorized gate entry</option>
            <option value="WEAPON_DETECTED">Weapon / sharp object</option>
            <option value="THEFT_DETECTED">Theft / asset removal</option>
            <option value="FIGHTING_DETECTED">Fighting / assault</option>
            <option value="RESTRICTED_ZONE_INTRUSION">Restricted zone entry</option>
            <option value="LOITERING_DETECTED">Loitering detected</option>
            <option value="UNATTENDED_OBJECT">Unattended bag</option>
          </select>

          <div className="segmented-tabs" role="group" aria-label="View layout">
            <button
              type="button"
              className={`seg-tab ${viewMode === 'split' ? 'active' : ''}`}
              onClick={() => setViewMode('split')}
              aria-label="Split view"
              title="Split inbox view"
            >
              <Columns2 size={14} />
              Split
            </button>
            <button
              type="button"
              className={`seg-tab ${viewMode === 'grid' ? 'active' : ''}`}
              onClick={() => setViewMode('grid')}
              aria-label="Grid view"
              title="Visual thumbnail grid"
            >
              <LayoutGrid size={14} />
              Grid
            </button>
          </div>

          <button
            type="button"
            className="icon-btn"
            onClick={refreshAlerts}
            title="Refresh incidents"
            aria-label="Refresh incidents"
          >
            <RefreshCw size={15} />
          </button>
        </div>
      </div>

      {/* Bulk Action Bar */}
      {selectedBulkIds.length > 0 && (
        <div className="card bulk-bar" role="region" aria-label="Bulk incident actions">
          <span className="bulk-count tabular-nums">
            <strong>{selectedBulkIds.length}</strong> selected ({pendingInSelection.length} pending)
          </span>
          <div className="bulk-actions">
            <button
              type="button"
              className="btn btn-approve"
              disabled={pendingInSelection.length === 0 || bulkBusy}
              onClick={() => handleBulkDecision('APPROVED')}
            >
              <CheckCircle2 size={14} />
              Approve selected
            </button>
            <button
              type="button"
              className="btn btn-disapprove"
              disabled={pendingInSelection.length === 0 || bulkBusy}
              onClick={() => handleBulkDecision('DISAPPROVED')}
            >
              <XCircle size={14} />
              Mark False Alarm
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setSelectedBulkIds([])}
            >
              Clear
            </button>
          </div>
        </div>
      )}

      {/* Frigate-style visual event timeline */}
      <ActivityTimeline
        alerts={filteredAlerts}
        activeAlertId={activeAlert?.id}
        onSelect={(id) => {
          setSelectedId(id);
          setViewMode('split');
          setActionFeedback('');
        }}
      />

      {/* VISUAL THUMBNAIL GRID MODE */}
      {viewMode === 'grid' ? (
        <section className="incidents-visual-grid" aria-label="Incidents thumbnail grid">
          {filteredAlerts.length === 0 ? (
            <div className="card empty-state">
              <CheckCircle2 size={28} />
              <h3>No matching incidents</h3>
              <p>Try clearing your search query or adjusting the status and rule filters.</p>
            </div>
          ) : (
            filteredAlerts.map((item) => {
              const isHigh = item.severity === 'HIGH';
              const isChecked = selectedBulkIds.includes(item.id);
              return (
                <div
                  key={item.id}
                  className={`card visual-grid-card ${isChecked ? 'checked' : ''}`}
                >
                  <div
                    className="visual-grid-media"
                    onClick={() => {
                      setSelectedId(item.id);
                      setViewMode('split');
                    }}
                  >
                    <HoverClipThumb
                      thumbnailUrl={item.thumbnail_url}
                      clipUrl={item.clip_url}
                      className="grid-thumb"
                      showPlayBadge
                    />
                    <label
                      className="grid-checkbox-wrap"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={() => toggleBulkSelect(item.id)}
                        aria-label={`Select alert #${item.id}`}
                      />
                    </label>
                    <span className={`grid-sev-float sev-pill ${isHigh ? 'high' : 'medium'}`}>
                      {isHigh ? 'High' : 'Medium'}
                    </span>
                  </div>

                  <div
                    className="visual-grid-body"
                    onClick={() => {
                      setSelectedId(item.id);
                      setViewMode('split');
                    }}
                  >
                    <div className="row-top">
                      <span className="row-rule">{formatRuleLabel(item.rule_type)}</span>
                      <span className="row-time tabular-nums">
                        {formatRelativeTime(item.created_at)}
                      </span>
                    </div>
                    <p className="row-summary">{item.summary}</p>
                    <div className="row-meta">
                      <span className={`status-chip status-${item.status.toLowerCase()}`}>
                        {item.status === 'PENDING'
                          ? 'Pending'
                          : item.status === 'APPROVED'
                            ? 'Approved'
                            : 'Dismissed'}
                      </span>
                      <span className="tabular-nums">#{item.id}</span>
                      <span>{formatCameraSource(item.camera_source)}</span>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </section>
      ) : (
        /* MASTER-DETAIL SPLIT MODE */
        <div className="incidents-split">
          {/* Left List */}
          <section className="card incidents-list-panel" aria-label="Incident list">
            <div className="list-panel-head">
              <span className="tabular-nums">{filteredAlerts.length} incidents</span>
              <span className="kbd-hint">Keys: ↑ ↓ navigate · A approve · D dismiss</span>
            </div>

            <div className="incident-rows">
              {filteredAlerts.length === 0 ? (
                <div className="empty-state">
                  <CheckCircle2 size={28} />
                  <h3>No matching incidents</h3>
                  <p>Try clearing your search query or adjusting the status and rule filters.</p>
                </div>
              ) : (
                filteredAlerts.map((item) => {
                  const isSelected = activeAlert?.id === item.id;
                  const isChecked = selectedBulkIds.includes(item.id);
                  const isHigh = item.severity === 'HIGH';
                  return (
                    <div
                      key={item.id}
                      className={`incident-row ${isSelected ? 'selected' : ''}`}
                      onClick={() => {
                        setSelectedId(item.id);
                        setActionFeedback('');
                      }}
                    >
                      <input
                        type="checkbox"
                        className="row-checkbox"
                        checked={isChecked}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => toggleBulkSelect(item.id)}
                        aria-label={`Select alert #${item.id}`}
                      />
                      <HoverClipThumb
                        thumbnailUrl={item.thumbnail_url}
                        clipUrl={item.clip_url}
                        className="row-thumb"
                      />
                      <div className="row-body">
                        <div className="row-top">
                          <span className="row-rule">{formatRuleLabel(item.rule_type)}</span>
                          <span className="row-time tabular-nums">
                            {formatRelativeTime(item.created_at)}
                          </span>
                        </div>
                        <p className="row-summary">{item.summary}</p>
                        <div className="row-meta">
                          <span className={`sev-pill ${isHigh ? 'high' : 'medium'}`}>
                            {isHigh ? 'High' : 'Medium'}
                          </span>
                          <span className={`status-chip status-${item.status.toLowerCase()}`}>
                            {item.status === 'PENDING'
                              ? 'Pending'
                              : item.status === 'APPROVED'
                                ? 'Approved'
                                : 'Dismissed'}
                          </span>
                          <span className="tabular-nums">#{item.id}</span>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </section>

          {/* Right Detail Inspector */}
          <section className="card incident-detail-panel" aria-label="Incident inspector">
            {!activeAlert ? (
              <div className="empty-state">
                <Sparkles size={28} />
                <h3>Select an incident</h3>
                <p>
                  Choose an alert from the list to inspect its video clip, AI triage, and audit
                  trail.
                </p>
              </div>
            ) : (
              <div className="detail-content">
                <div className="detail-header">
                  <div className="detail-title-wrap">
                    <div className="badge-group">
                      <span
                        className={`sev-pill ${activeAlert.severity === 'HIGH' ? 'high' : 'medium'}`}
                      >
                        {activeAlert.severity === 'HIGH' ? 'High' : 'Medium'}
                      </span>
                      <h2>{formatRuleLabel(activeAlert.rule_type)}</h2>
                      <span className="detail-id tabular-nums">#{activeAlert.id}</span>
                    </div>
                    <div className="meta-row tabular-nums">
                      <span>
                        <Clock size={12} /> {formatTimestamp(activeAlert.created_at)}
                      </span>
                      <span>{formatCameraSource(activeAlert.camera_source)}</span>
                      <span>{Math.round((activeAlert.confidence || 0) * 100)}% confidence</span>
                    </div>
                  </div>

                  <div className="detail-header-actions">
                    {onJumpToLive && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={onJumpToLive}
                        title="Return to live camera feed"
                      >
                        <Eye size={14} />
                        Live
                      </button>
                    )}
                    {onAskCopilot && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => onAskCopilot(activeAlert)}
                      >
                        <MessageSquare size={14} />
                        Ask Copilot
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => handleRerunTriage(activeAlert.id)}
                      disabled={rerunningId === activeAlert.id}
                    >
                      <RefreshCw
                        size={14}
                        className={rerunningId === activeAlert.id ? 'spin' : ''}
                      />
                      Re-run AI
                    </button>
                  </div>
                </div>

                {actionFeedback && (
                  <div className="info-banner" role="status">
                    {actionFeedback}
                  </div>
                )}

                {/* Sub-tabs */}
                <div className="detail-tabs" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={detailTab === 'overview'}
                    className={`detail-tab ${detailTab === 'overview' ? 'active' : ''}`}
                    onClick={() => setDetailTab('overview')}
                  >
                    Overview &amp; Evidence
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={detailTab === 'audit'}
                    className={`detail-tab ${detailTab === 'audit' ? 'active' : ''}`}
                    onClick={() => setDetailTab('audit')}
                  >
                    <History size={14} />
                    Audit Trail ({auditRows.length})
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={detailTab === 'workflows'}
                    className={`detail-tab ${detailTab === 'workflows' ? 'active' : ''}`}
                    onClick={() => setDetailTab('workflows')}
                  >
                    <Workflow size={14} />
                    Playbook Runs ({workflowRuns.length})
                  </button>
                </div>

                {detailTab === 'overview' && (
                  <div className="detail-overview">
                    <p className="detail-summary">{activeAlert.summary}</p>

                    <EvidencePlayer
                      alert={activeAlert}
                      clipSrc={clipSrc}
                      thumbSrc={thumbSrc}
                      onExpand={() => setLightboxOpen(true)}
                    />

                    <AiTriagePanel
                      alertId={activeAlert.id}
                      triage={aiTriage[activeAlert.id] || fetchedTriage}
                      apiBase={API_BASE}
                      disabled={
                        activeAlert.status !== 'PENDING' || Boolean(reviewingIds[activeAlert.id])
                      }
                      showThinking={activeAlert.status === 'PENDING'}
                      onUseNote={(text) => setNoteDraft(activeAlert.id, text)}
                      onRerun={handleRerunTriage}
                      rerunning={rerunningId === activeAlert.id}
                    />

                    {/* Hidden-by-default collapsible AI Governance & Safety Pipeline */}
                    {(() => {
                      const activeTri = aiTriage[activeAlert.id] || fetchedTriage;
                      const gov = activeTri?.governance || {};
                      const pre = gov.pre_prompt || {};
                      const analysis = gov.analysis || {};
                      const post = gov.post_response || {};
                      const overrides = analysis.guardrail_overrides || [];
                      return (
                        <div className="gov-drawer" data-testid="governance-pipeline-drawer">
                          <button
                            type="button"
                            className="gov-drawer-toggle"
                            aria-expanded={govOpen}
                            onClick={() => setGovOpen((v) => !v)}
                          >
                            <span className="gov-toggle-left">
                              <ShieldCheck size={15} />
                              <strong>AI Governance &amp; Safety Pipeline</strong>
                              <span className="gov-status-pill">
                                {overrides.length > 0 ? `${overrides.length} Guardrail Active` : 'Verified Safe'}
                              </span>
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
                                      Faces Blurred for Cloud AI: {pre.face_blur_enabled === false ? 'OFF' : 'ON'}
                                      {pre.vision_frames_blurred ? ` · ${pre.vision_frames_blurred} frames` : ''}
                                    </span>
                                    <p className="gov-meaning">
                                      Faces are automatically blurred before images leave your server for external AI. Live video stays clear for your security team.
                                    </p>
                                    {pre.ai_input_preview_url ? (
                                      <div className="gov-preview-wrap">
                                        <a
                                          href={resolveMediaUrl(pre.ai_input_preview_url)}
                                          target="_blank"
                                          rel="noreferrer"
                                          title="Open full-size blurred image sent to AI"
                                        >
                                          <img
                                            src={resolveMediaUrl(pre.ai_input_preview_url)}
                                            alt="Face-blurred frames sent to external AI"
                                            className="gov-preview-img"
                                          />
                                        </a>
                                        <span className="gov-preview-caption">
                                          Exact face-blurred image sent to AI (click to zoom)
                                        </span>
                                      </div>
                                    ) : (
                                      <span className="gov-preview-hint">
                                        Click &ldquo;Re-run AI&rdquo; above to generate &amp; inspect the blurred AI input image.
                                      </span>
                                    )}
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
                                      Personal Info Hidden (Before AI): {pre.input_pii_redacted ?? 0} masked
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
                                    <span className="gov-check-chip pass">
                                      Safe Output Format (Structured Lock)
                                    </span>
                                    <p className="gov-meaning">
                                      AI must reply in a strict, pre-approved format — no free-form commands allowed.
                                    </p>
                                  </div>

                                  <div className="gov-item">
                                    <span className={`gov-check-chip ${overrides.length > 0 ? 'warn' : 'pass'}`}>
                                      Critical Alert Protection: {analysis.high_severity_floor ? 'Active' : 'Standard'}
                                    </span>
                                    <p className="gov-meaning">
                                      Serious threats (weapons, fights, intrusions) cannot be downgraded to low risk by mistake.
                                    </p>
                                  </div>
                                </div>
                                {overrides.length > 0 && (
                                  <ul className="gov-override-list">
                                    {overrides.map((ov, idx) => (
                                      <li key={idx}>{ov}</li>
                                    ))}
                                  </ul>
                                )}
                              </div>

                              <div className="gov-stage">
                                <div className="gov-stage-title">3. After AI Replies (Leak &amp; Decision Check)</div>
                                <div className="gov-item-list">
                                  <div className="gov-item">
                                    <span className="gov-check-chip pass">
                                      No Private Info Leaked (After AI): {post.output_pii_redacted ?? 0} masked
                                    </span>
                                    <p className="gov-meaning">
                                      AI&apos;s reply is scanned again before showing it to you so no private details leak out.
                                    </p>
                                  </div>

                                  <div className="gov-item">
                                    <span className="gov-check-chip pass">
                                      Human Approval Required
                                    </span>
                                    <p className="gov-meaning">
                                      AI only gives advice — a human manager must approve or dismiss every alert.
                                    </p>
                                  </div>
                                </div>

                                <div className="gov-cta-row">
                                  <span className="gov-check-chip neutral">
                                    Activity Log: {auditRows.length} safety &amp; decision events recorded
                                  </span>
                                  <button
                                    type="button"
                                    className="btn-ghost-sm"
                                    onClick={() => setDetailTab('audit')}
                                  >
                                    View Full Activity Log →
                                  </button>
                                </div>
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })()}

                    {activeAlert.status === 'PENDING' ? (
                      <div className="review-box">
                        <input
                          type="text"
                          className="note-input"
                          placeholder="Add a review note (optional)…"
                          value={noteDrafts[activeAlert.id] || ''}
                          onChange={(e) => setNoteDraft(activeAlert.id, e.target.value)}
                          disabled={Boolean(reviewingIds[activeAlert.id])}
                        />
                        <div className="review-actions">
                          <button
                            type="button"
                            className="btn btn-approve"
                            onClick={() => handleDecide(activeAlert.id, 'APPROVED')}
                            disabled={Boolean(reviewingIds[activeAlert.id])}
                          >
                            <CheckCircle2 size={15} />
                            Approve Incident
                          </button>
                          <button
                            type="button"
                            className="btn btn-disapprove"
                            onClick={() => handleDecide(activeAlert.id, 'DISAPPROVED')}
                            disabled={Boolean(reviewingIds[activeAlert.id])}
                          >
                            <XCircle size={15} />
                            Disapprove (False Alarm)
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div
                        className={`decision-banner ${
                          activeAlert.status === 'APPROVED' ? 'approved' : 'disapproved'
                        }`}
                      >
                        <div className="decision-banner-head">
                          <span className="decision-label">
                            {activeAlert.status === 'APPROVED' ? (
                              <CheckCircle2 size={14} />
                            ) : (
                              <XCircle size={14} />
                            )}
                            {activeAlert.status === 'APPROVED'
                              ? 'Verified incident'
                              : 'Dismissed as false alarm'}
                          </span>
                          {activeAlert.reviewed_at && (
                            <span className="decision-time tabular-nums">
                              {formatTimestamp(activeAlert.reviewed_at)}
                            </span>
                          )}
                        </div>
                        {activeAlert.manager_note && (
                          <p className="decision-note">“{activeAlert.manager_note}”</p>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {detailTab === 'audit' && (
                  <div className="detail-subpanel">
                    {auditLoading ? (
                      <p className="muted-note">Loading audit history…</p>
                    ) : auditRows.length === 0 ? (
                      <div className="empty-state">
                        <History size={24} />
                        <h3>No audit events yet</h3>
                        <p>
                          AI triage steps and manager review decisions for this alert will be
                          recorded here.
                        </p>
                      </div>
                    ) : (
                      <ol className="timeline">
                        {auditRows.map((row) => (
                          <li key={row.id} className="timeline-item">
                            <div className="timeline-dot" />
                            <div className="timeline-body">
                              <div className="timeline-head">
                                <strong>{row.event.replaceAll('_', ' ')}</strong>
                                <span className="tabular-nums">
                                  {formatTimestamp(row.created_at)}
                                </span>
                              </div>
                              <div className="timeline-meta">
                                {row.model_id && <span>Model: {row.model_id}</span>}
                                {row.prompt_version && <span>Prompt: {row.prompt_version}</span>}
                                {row.human_reviewer && <span>Reviewer: {row.human_reviewer}</span>}
                                {row.human_decision && <span>Decision: {row.human_decision}</span>}
                                {typeof row.ai_human_agree === 'boolean' && (
                                  <span
                                    className={row.ai_human_agree ? 'agree-yes' : 'agree-no'}
                                  >
                                    {row.ai_human_agree
                                      ? 'Matched AI recommendation'
                                      : 'Overrode AI recommendation'}
                                  </span>
                                )}
                              </div>
                            </div>
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                )}

                {detailTab === 'workflows' && (
                  <div className="detail-subpanel">
                    <div className="subpanel-bar">
                      <span className="muted-note">
                        Automated response steps executed when this incident is approved.
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => handleDryRun(activeAlert.id)}
                        disabled={dryRunning}
                      >
                        <Play size={14} />
                        {dryRunning ? 'Running dry-run…' : 'Preview dry-run'}
                      </button>
                    </div>

                    {runsLoading ? (
                      <p className="muted-note">Loading workflow runs…</p>
                    ) : workflowRuns.length === 0 ? (
                      <div className="empty-state">
                        <Workflow size={24} />
                        <h3>No playbook runs yet</h3>
                        <p>
                          Approve the incident or click <strong>Preview dry-run</strong> to simulate
                          the active response playbook.
                        </p>
                      </div>
                    ) : (
                      <div className="runs-list">
                        {workflowRuns.map((run) => (
                          <div key={run.id} className="run-card">
                            <div className="run-card-head">
                              <strong>{run.playbook_name}</strong>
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
                              {(run.steps || []).map((step, i) => (
                                <div key={`${step.id || i}`} className="run-step-row">
                                  <span className="step-name">{step.id || step.action}</span>
                                  <span className="step-status">{step.status || 'ok'}</span>
                                </div>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}

      {/* Fullscreen Evidence Lightbox */}
      {lightboxOpen && activeAlert && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={`Alert #${activeAlert.id} evidence`}
          onClick={() => setLightboxOpen(false)}
        >
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3>
                Alert #{activeAlert.id} — {formatRuleLabel(activeAlert.rule_type)}
              </h3>
              <button
                type="button"
                className="icon-btn-sm"
                onClick={() => setLightboxOpen(false)}
                aria-label="Close fullscreen preview"
              >
                <X size={16} />
              </button>
            </div>
            <div className="modal-media-wrap">
              {clipSrc ? (
                <video
                  className="modal-media"
                  src={clipSrc}
                  poster={thumbSrc}
                  controls
                  autoPlay
                  muted
                  loop
                  playsInline
                />
              ) : (
                <img
                  className="modal-media"
                  src={thumbSrc}
                  alt={`Alert #${activeAlert.id} full evidence`}
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
