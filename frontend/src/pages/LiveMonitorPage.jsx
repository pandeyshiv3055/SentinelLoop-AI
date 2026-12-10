import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Archive,
  ArrowUpRight,
  Bell,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileVideo,
  PanelRightClose,
  PanelRightOpen,
  Pentagon,
  Play,
  Radio,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Square,
  Trash2,
  Undo2,
  Upload,
  Video,
  X,
} from 'lucide-react';
import {
  API_BASE,
  bulkDismissAlerts,
  createZone,
  deleteZone,
  getZones,
  updateRuleToggles,
} from '../api/client';
import AlertCard from '../components/incidents/AlertCard';
import ZoneEditorOverlay from '../components/monitor/ZoneEditorOverlay';
import InteractiveZoneOverlay, { ZoneEditorToolbar } from '../components/ZoneEditorOverlay';
import { ZONE_PRESETS } from '../utils/zonePresets';
import { RULE_TOGGLES } from '../utils/formatters';
import { EMPTY_DRAFT, sourceKeyFor } from '../utils/zoneGeometry';

const INITIAL_VISIBLE = 12;
const FALLBACK_ZONE = ZONE_PRESETS.right.points;
const DEFAULT_ASSET_CLASSES = ['laptop', 'backpack', 'handbag', 'cell phone', 'suitcase'];
const AFTER_HOURS = { start: '18:00', end: '08:00' };

export default function LiveMonitorPage({
  stream,
  alertsState,
  filterStatus,
  onFilterChange,
  highlightedAlertId,
  cardRefs,
  reviewQueueOpen,
  onToggleReviewQueue,
  onInspectAlert,
  onOpenIncidents,
}) {
  const [sourceTab, setSourceTab] = useState('webcam');
  const [webcamIndex, setWebcamIndex] = useState('0');
  const [rtspUrl, setRtspUrl] = useState('rtsp://127.0.0.1:8554/live');
  const [loiterSeconds, setLoiterSeconds] = useState(
    () => Number(stream.rules?.loiter_seconds) || 10
  );
  const [settingsOpen, setSettingsOpen] = useState(true);
  const [localQueueOpen, setLocalQueueOpen] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [visibleLimit, setVisibleLimit] = useState(INITIAL_VISIBLE);
  const reviewDockRef = useRef(null);

  const isQueueOpen =
    typeof reviewQueueOpen === 'boolean' ? reviewQueueOpen : localQueueOpen;

  const handleToggleQueue = () => {
    const nextOpen = !isQueueOpen;
    if (onToggleReviewQueue) {
      onToggleReviewQueue();
    } else {
      setLocalQueueOpen(nextOpen);
    }
    if (nextOpen) {
      setTimeout(() => {
        reviewDockRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
      }, 60);
    }
  };

  // Interactive Restricted Zone Editor state (controls live in right-side Camera Settings)
  const [zoneEditing, setZoneEditing] = useState(false);
  const [customZone, setCustomZone] = useState(null);
  const [draftZone, setDraftZone] = useState(FALLBACK_ZONE);

  // Behavioral zone editor (tripwires / restricted polygons / protected asset boxes per source)
  const imgRef = useRef(null);
  const [drawMode, setDrawMode] = useState('VIEW');
  const [zoneDraft, setZoneDraft] = useState(EMPTY_DRAFT);
  const [zoneName, setZoneName] = useState('');
  const [zoneSchedule, setZoneSchedule] = useState('ALWAYS');
  const [tripwireSide, setTripwireSide] = useState('right');
  const [savedZones, setSavedZones] = useState([]);
  const [zoneBusy, setZoneBusy] = useState(false);
  const [zoneError, setZoneError] = useState('');
  const [ruleBusy, setRuleBusy] = useState(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);

  const {
    streamStatus,
    rules,
    streamSession,
    feedMounted,
    streamActionBusy,
    uploading,
    uploadedFile,
    streamError,
    setStreamError,
    uploadVideo,
    start,
    stop,
    refreshRules,
  } = stream;

  const {
    alerts,
    counts,
    aiTriage,
    noteDrafts,
    setNoteDraft,
    reviewingIds,
    alertError,
    refreshAlerts,
    submitDecision,
  } = alertsState;

  const defaultZone =
    Array.isArray(rules?.restricted_zone) && rules.restricted_zone.length >= 3
      ? rules.restricted_zone
      : FALLBACK_ZONE;

  const activeSourceValue = useMemo(() => {
    if (sourceTab === 'webcam') return webcamIndex.trim() || '0';
    if (sourceTab === 'upload') return uploadedFile.path;
    return rtspUrl.trim();
  }, [sourceTab, webcamIndex, uploadedFile.path, rtspUrl]);

  const sourceKey = useMemo(
    () => sourceKeyFor({ sourceTab, webcamIndex, uploadedName: uploadedFile.name, rtspUrl }),
    [sourceTab, webcamIndex, uploadedFile.name, rtspUrl]
  );
  const zonesInherited =
    sourceKey !== 'default' && savedZones.length > 0 && savedZones.every((z) => z.source_key !== sourceKey);

  const refreshZones = useCallback(async () => {
    try {
      const data = await getZones(sourceKey);
      setSavedZones(Array.isArray(data) ? data : []);
    } catch {
      setSavedZones([]);
    }
  }, [sourceKey]);

  // Re-fetch zones whenever the user switches webcam / uploaded MP4 / RTSP URL
  useEffect(() => {
    const t = setTimeout(refreshZones, 0);
    return () => clearTimeout(t);
  }, [refreshZones]);

  const changeDrawMode = (nextMode) => {
    setDrawMode(nextMode);
    setZoneDraft(EMPTY_DRAFT);
    setZoneError('');
    if (nextMode !== 'VIEW') setZoneEditing(false);
  };

  const handleSaveZone = async () => {
    setZoneBusy(true);
    setZoneError('');
    try {
      if (zonesInherited) {
        // First custom zone for this source: carry the inherited defaults over so they keep applying.
        for (const z of savedZones) {
          await createZone({
            source_key: sourceKey,
            name: z.name,
            zone_type: z.zone_type,
            points: z.points,
            meta: z.meta,
            schedule_mode: z.schedule_mode,
            active_hours: z.active_hours,
            enabled: z.enabled,
          });
        }
      }
      const meta =
        drawMode === 'TRIPWIRE'
          ? { entry_direction: 'IN', in_side: tripwireSide }
          : drawMode === 'ASSET_ZONE'
            ? { monitored_classes: DEFAULT_ASSET_CLASSES, grace_seconds: 3.0 }
            : { min_frames: 5 };
      await createZone({
        source_key: sourceKey,
        name: zoneName.trim(),
        zone_type: drawMode,
        points: zoneDraft.points,
        meta,
        schedule_mode: zoneSchedule,
        active_hours: AFTER_HOURS,
      });
      setZoneDraft(EMPTY_DRAFT);
      setZoneName('');
      await refreshZones();
    } catch (err) {
      setZoneError(err.message || 'Could not save zone.');
    } finally {
      setZoneBusy(false);
    }
  };

  const handleDeleteZone = async (zone) => {
    setZoneBusy(true);
    setZoneError('');
    try {
      await deleteZone(zone.id);
      await refreshZones();
    } catch (err) {
      setZoneError(err.message || 'Could not delete zone.');
    } finally {
      setZoneBusy(false);
    }
  };

  const enabledRules = rules?.enabled_rules || {};
  const handleToggleRule = async (ruleKey) => {
    const next = enabledRules[ruleKey] === false;
    setRuleBusy(ruleKey);
    try {
      await updateRuleToggles({ [ruleKey]: next });
      await refreshRules?.();
    } catch (err) {
      setStreamError(err.message || 'Could not update rule.');
    } finally {
      setRuleBusy(null);
    }
  };

  const handleClearPending = async () => {
    setClearing(true);
    try {
      await bulkDismissAlerts({ manager_note: 'Archived as noise from the manager queue (Clear Pending).' });
      setConfirmClear(false);
      await refreshAlerts();
    } catch (err) {
      setStreamError(err.message || 'Could not clear pending alerts.');
    } finally {
      setClearing(false);
    }
  };

  const filteredAlerts = useMemo(() => {
    if (filterStatus === 'ALL') return alerts;
    return alerts.filter((a) => a.status === filterStatus);
  }, [alerts, filterStatus]);

  const visibleAlerts = useMemo(
    () => filteredAlerts.slice(0, visibleLimit),
    [filteredAlerts, visibleLimit]
  );

  const handleFileSelected = async (file) => {
    if (!file) return;
    await uploadVideo(file);
  };

  const handleDrop = async (e) => {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      await handleFileSelected(file);
    }
  };

  const handleStart = async (overrideZone = customZone) => {
    if (sourceTab === 'upload' && !uploadedFile.path) {
      setStreamError('Choose or drop a video file before starting monitoring.');
      setSettingsOpen(true);
      return;
    }
    if (sourceTab === 'rtsp' && !rtspUrl.trim()) {
      setStreamError('Enter a valid RTSP stream URL before starting monitoring.');
      setSettingsOpen(true);
      return;
    }
    await start({
      source: activeSourceValue,
      loiterSeconds,
      restrictedZone: overrideZone,
    });
  };

  const enterZoneEditor = () => {
    setDraftZone(customZone || defaultZone);
    setZoneEditing(true);
    setDrawMode('VIEW');
    setSettingsOpen(true);
  };

  const handleApplyZone = async (points) => {
    if (!Array.isArray(points) || points.length < 3) return;
    setCustomZone(points);
    setZoneEditing(false);
    if (streamStatus.running) {
      await handleStart(points);
    }
  };

  const handlePresetClick = (presetPoints) => {
    setDraftZone(presetPoints);
    if (!zoneEditing) {
      setZoneEditing(true);
    }
  };

  const combinedError = streamError || alertError;
  const isFeedLive = feedMounted && (streamStatus.running || streamStatus.error);

  return (
    <div className={`monitor-workspace ${settingsOpen ? 'with-settings' : 'full-width'}`}>
      {/* MAIN COLUMN: Full-Width Primary Camera + Collapsible Review Queue Below */}
      <div className="monitor-primary-col">
        <section className="card camera-stage-card">
          <div className="camera-bar">
            <div className="camera-bar-left">
              <span className={`live-chip ${streamStatus.running ? 'live' : ''}`}>
                <span className="live-chip-dot" />
                {streamStatus.running ? 'LIVE' : 'STANDBY'}
              </span>
              <h2>Primary Camera</h2>
              <span className="card-meta tabular-nums">
                {streamStatus.running
                  ? `${Number(streamStatus.fps || 0).toFixed(1)} fps · ${streamStatus.active_tracks} tracked`
                  : zoneEditing
                    ? 'Editing restricted zone'
                    : 'Ready to connect'}
              </span>
            </div>

            <div className="camera-bar-actions">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => handleStart()}
                disabled={streamActionBusy || uploading}
              >
                <Play size={15} />
                {streamStatus.running ? 'Restart Monitoring' : 'Start Monitoring'}
              </button>

              <button
                type="button"
                className="btn btn-stop"
                onClick={stop}
                disabled={(!streamStatus.running && !streamStatus.error) || streamActionBusy}
              >
                <Square size={14} />
                Stop
              </button>

              <button
                type="button"
                className={`btn btn-secondary ${settingsOpen ? 'btn-active-outline' : ''}`}
                onClick={() => setSettingsOpen((v) => !v)}
                aria-expanded={settingsOpen}
                aria-label={settingsOpen ? 'Hide camera settings' : 'Show camera settings'}
                title={settingsOpen ? 'Hide camera settings for full-width view' : 'Show camera settings'}
              >
                {settingsOpen ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
                <span>Settings</span>
              </button>
            </div>
          </div>

          {combinedError && (
            <div className="stage-error-wrap">
              <div className="banner-error" role="alert">
                <AlertTriangle size={16} />
                <span>{combinedError}</span>
              </div>
            </div>
          )}

          {/* Full-Focus 16:9 Video Viewport */}
          <div className="stage-viewport-wrap">
            <div className="viewport frigate-viewport">
              {isFeedLive ? (
                <>
                  <img
                    key={streamSession}
                    ref={imgRef}
                    className="viewport-img"
                    src={`${API_BASE}/api/stream/feed?session=${streamSession}`}
                    alt="SentinelLoop live detection feed"
                  />
                  {streamStatus.running && !zoneEditing && (
                    <div className="viewport-hud tabular-nums">
                      <Activity size={14} />
                      <span>
                        {Number(streamStatus.fps || 0).toFixed(1)} fps ·{' '}
                        {streamStatus.active_tracks} tracked
                      </span>
                    </div>
                  )}
                </>
              ) : !zoneEditing ? (
                <div className="viewport-empty setup-card">
                  <div className="viewport-empty-icon">
                    <Video size={24} />
                  </div>
                  <h3>Ready to monitor</h3>
                  <p className="setup-sub">
                    Follow these quick steps to launch live anomaly detection:
                  </p>
                  <div className="setup-steps" aria-label="Quick start checklist">
                    <button
                      type="button"
                      className={`setup-step ${
                        sourceTab !== 'upload' || Boolean(uploadedFile.path) ? 'done' : ''
                      }`}
                      onClick={() => setSettingsOpen(true)}
                    >
                      <span className="step-num">
                        {sourceTab !== 'upload' || Boolean(uploadedFile.path) ? (
                          <Check size={12} />
                        ) : (
                          '1'
                        )}
                      </span>
                      <span className="step-text">
                        {sourceTab === 'webcam'
                          ? `Source: Camera ${webcamIndex}`
                          : sourceTab === 'upload'
                            ? uploadedFile.name
                              ? `Video: ${uploadedFile.name}`
                              : 'Upload an MP4 recording'
                            : 'RTSP stream configured'}
                      </span>
                    </button>

                    <button
                      type="button"
                      className={`setup-step ${customZone ? 'done' : ''}`}
                      onClick={enterZoneEditor}
                    >
                      <span className="step-num">{customZone ? <Check size={12} /> : '2'}</span>
                      <span className="step-text">
                        {customZone ? 'Custom Restricted Zone set' : 'Review or draw Restricted Zone'}
                      </span>
                    </button>

                    <button
                      type="button"
                      className="setup-step action"
                      onClick={() => handleStart()}
                      disabled={streamActionBusy || uploading}
                    >
                      <span className="step-num">
                        <Play size={11} />
                      </span>
                      <span className="step-text">Start live monitoring</span>
                    </button>
                  </div>
                </div>
              ) : null}

              {zoneEditing && (
                <ZoneEditorOverlay
                  points={draftZone}
                  onChange={setDraftZone}
                  showGrid={!isFeedLive}
                />
              )}

              {!zoneEditing && (drawMode !== 'VIEW' || (!isFeedLive && savedZones.length > 0)) && (
                <InteractiveZoneOverlay
                  imgRef={imgRef}
                  mode={drawMode}
                  zones={savedZones}
                  draft={zoneDraft}
                  onDraftChange={setZoneDraft}
                  inSide={tripwireSide}
                  // The live feed already has zones burned in by the detector; avoid double drawing.
                  showSaved={!isFeedLive}
                />
              )}
            </div>
          </div>
        </section>

        {/* COLLAPSIBLE REVIEW QUEUE DOCKED BELOW CAMERA */}
        <section
          ref={reviewDockRef}
          className={`card review-dock ${isQueueOpen ? 'open' : ''}`}
          aria-label="Review Queue"
        >
          <div className="review-dock-header">
            <button
              type="button"
              className="review-dock-toggle"
              onClick={handleToggleQueue}
              aria-expanded={isQueueOpen}
            >
              <Bell size={16} />
              <span className="review-dock-title">Review Queue</span>
              <span
                className={`dock-count-pill tabular-nums ${counts.PENDING > 0 ? 'has-pending' : ''}`}
              >
                {counts.PENDING} pending
              </span>
              <span className="dock-summary-meta tabular-nums">
                {counts.APPROVED} verified · {counts.DISAPPROVED} dismissed · {counts.ALL} total
              </span>
              <span className="dock-chevron">
                {isQueueOpen ? (
                  <>
                    Collapse <ChevronUp size={15} />
                  </>
                ) : (
                  <>
                    Expand <ChevronDown size={15} />
                  </>
                )}
              </span>
            </button>

            <div className="queue-header-actions">
              {counts.PENDING > 0 &&
                (confirmClear ? (
                  <span className="clear-confirm" role="group" aria-label="Confirm clear pending">
                    <span>Archive {counts.PENDING} pending as false alarms?</span>
                    <button
                      type="button"
                      className="btn-ghost-sm danger"
                      onClick={handleClearPending}
                      disabled={clearing}
                    >
                      {clearing ? 'Archiving…' : 'Confirm'}
                    </button>
                    <button type="button" className="btn-ghost-sm" onClick={() => setConfirmClear(false)}>
                      Cancel
                    </button>
                  </span>
                ) : (
                  <button
                    type="button"
                    className="btn-ghost-sm"
                    onClick={() => setConfirmClear(true)}
                    title="Archive all pending alerts as false alarms (bulk dismiss)"
                  >
                    <Archive size={14} />
                    Clear Pending
                  </button>
                ))}
              <button
                type="button"
                className="btn-ghost-sm"
                onClick={onOpenIncidents}
                title="Open timeline and full incidents inbox"
              >
                Timeline
                <ArrowUpRight size={14} />
              </button>
              <button
                type="button"
                className="icon-btn-sm"
                onClick={refreshAlerts}
                title="Refresh queue"
                aria-label="Refresh queue"
              >
                <RefreshCw size={14} />
              </button>
            </div>
          </div>

          {isQueueOpen && (
            <div className="review-dock-body">
              <div className="filter-bar dock-filter-bar" role="tablist" aria-label="Filter alerts by status">
                {[
                  { key: 'PENDING', label: 'Alerts' },
                  { key: 'APPROVED', label: 'Verified' },
                  { key: 'DISAPPROVED', label: 'Dismissed' },
                  { key: 'ALL', label: 'All' },
                ].map((tab) => (
                  <button
                    key={tab.key}
                    type="button"
                    role="tab"
                    aria-selected={filterStatus === tab.key}
                    className={`filter-pill ${filterStatus === tab.key ? 'active' : ''}`}
                    onClick={() => {
                      onFilterChange(tab.key);
                      setVisibleLimit(INITIAL_VISIBLE);
                    }}
                  >
                    <span>{tab.label}</span>
                    <span className="filter-count tabular-nums">{counts[tab.key]}</span>
                  </button>
                ))}
              </div>

              <div className="dock-cards-wrap">
                {filteredAlerts.length === 0 ? (
                  <div className="empty-state">
                    <CheckCircle2 size={28} />
                    <h3>
                      No {filterStatus === 'ALL' ? '' : filterStatus.toLowerCase()} alerts
                    </h3>
                    <p>
                      {filterStatus === 'PENDING'
                        ? 'Everything is reviewed. New detections will appear here automatically.'
                        : 'No recorded alerts match this filter yet.'}
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="dock-cards-grid">
                      {visibleAlerts.map((alert) => (
                        <AlertCard
                          key={alert.id}
                          alert={alert}
                          triage={aiTriage[alert.id]}
                          noteValue={noteDrafts[alert.id]}
                          onNoteChange={setNoteDraft}
                          onDecide={submitDecision}
                          onInspect={onInspectAlert}
                          busy={Boolean(reviewingIds[alert.id])}
                          highlighted={highlightedAlertId === alert.id}
                          cardRef={(el) => {
                            if (el) cardRefs.current[alert.id] = el;
                          }}
                        />
                      ))}
                    </div>

                    {filteredAlerts.length > visibleLimit && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-full"
                        onClick={() => setVisibleLimit((c) => c + INITIAL_VISIBLE)}
                      >
                        Show more ({filteredAlerts.length - visibleLimit} remaining)
                      </button>
                    )}
                  </>
                )}
              </div>
            </div>
          )}
        </section>
      </div>

      {/* RIGHT COLUMN: Collapsible Camera Settings Panel */}
      {settingsOpen && (
        <aside className="card camera-settings-panel" aria-label="Camera settings">
          <div className="card-header">
            <div className="card-title-group">
              <h2>Camera Settings</h2>
            </div>
            <button
              type="button"
              className="icon-btn-sm"
              onClick={() => setSettingsOpen(false)}
              title="Collapse camera settings"
              aria-label="Collapse camera settings"
            >
              <X size={14} />
            </button>
          </div>

          <div className="settings-panel-body">
            {/* 1. Video Source */}
            <div className="settings-section">
              <h3 className="settings-section-title">Video source</h3>
              <div className="segmented-tabs settings-source-tabs" role="tablist" aria-label="Video source">
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceTab === 'webcam'}
                  className={`seg-tab ${sourceTab === 'webcam' ? 'active' : ''}`}
                  onClick={() => setSourceTab('webcam')}
                >
                  <Camera size={14} />
                  Camera
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceTab === 'upload'}
                  className={`seg-tab ${sourceTab === 'upload' ? 'active' : ''}`}
                  onClick={() => setSourceTab('upload')}
                >
                  <Upload size={14} />
                  Upload
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sourceTab === 'rtsp'}
                  className={`seg-tab ${sourceTab === 'rtsp' ? 'active' : ''}`}
                  onClick={() => setSourceTab('rtsp')}
                >
                  <Radio size={14} />
                  RTSP
                </button>
              </div>

              {sourceTab === 'webcam' && (
                <div className="settings-field">
                  <label htmlFor="webcam-select">Camera device</label>
                  <select
                    id="webcam-select"
                    className="field-control"
                    value={webcamIndex}
                    onChange={(e) => setWebcamIndex(e.target.value)}
                  >
                    <option value="0">Primary camera (Camera 0)</option>
                    <option value="1">Secondary camera (Camera 1)</option>
                    <option value="2">External / virtual camera (Camera 2)</option>
                  </select>
                </div>
              )}

              {sourceTab === 'upload' && (
                <div
                  className={`dropzone settings-dropzone ${dragActive ? 'drag-active' : ''}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={handleDrop}
                >
                  <label className="btn btn-secondary btn-full upload-label">
                    <Upload size={14} />
                    {uploading ? 'Uploading video…' : 'Choose video file'}
                    <input
                      type="file"
                      accept="video/mp4,video/webm,video/quicktime,video/x-msvideo,.mp4"
                      onChange={(e) => {
                        handleFileSelected(e.target.files?.[0]);
                        e.target.value = '';
                      }}
                      disabled={uploading}
                    />
                  </label>
                  {uploadedFile.path ? (
                    <span className="uploaded-pill">
                      <FileVideo size={14} />
                      <strong>{uploadedFile.name}</strong>
                    </span>
                  ) : (
                    <span className="dropzone-hint">Drop an MP4 or MOV recording here</span>
                  )}
                </div>
              )}

              {sourceTab === 'rtsp' && (
                <div className="settings-field">
                  <label htmlFor="rtsp-input">Stream URL</label>
                  <input
                    id="rtsp-input"
                    type="text"
                    className="field-control"
                    placeholder="rtsp://user:pass@camera-ip:554/stream1"
                    value={rtspUrl}
                    onChange={(e) => setRtspUrl(e.target.value)}
                  />
                </div>
              )}
            </div>

            <div className="section-divider" />

            <div className="section-divider" />

            {/* 2. Zones & Restricted Areas (Unified) */}
            <div className="settings-section">
              <div className="settings-row-between">
                <h3 className="settings-section-title">Zones &amp; Restricted Areas</h3>
                <span className="chip-subtle tabular-nums">
                  {zoneEditing
                    ? `${draftZone.length} corners`
                    : customZone
                      ? `Custom (${customZone.length})`
                      : 'Default'}
                </span>
              </div>

              {!zoneEditing ? (
                <button
                  type="button"
                  className="btn btn-secondary btn-full"
                  onClick={enterZoneEditor}
                >
                  <Pentagon size={15} />
                  Edit Default Restricted Zone
                </button>
              ) : (
                <div className="zone-controls-card">
                  <p className="zone-guide">
                    Drag corners or the shaded zone to move. Click a <strong>+</strong> edge
                    handle to add a corner, or right-click a corner to remove it.
                  </p>

                  <div className="preset-label">Quick shapes</div>
                  <div className="preset-grid">
                    {Object.entries(ZONE_PRESETS).map(([key, preset]) => (
                      <button
                        key={key}
                        type="button"
                        className="preset-btn"
                        onClick={() => handlePresetClick(preset.points)}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>

                  <div className="zone-tool-row">
                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() => setDraftZone((pts) => pts.slice(0, -1))}
                      disabled={draftZone.length === 0}
                    >
                      <Undo2 size={13} /> Undo
                    </button>
                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() => setDraftZone(defaultZone)}
                    >
                      <RotateCcw size={13} /> Reset
                    </button>
                    <button
                      type="button"
                      className="btn-ghost-sm"
                      onClick={() => setDraftZone([])}
                      disabled={draftZone.length === 0}
                    >
                      <Trash2 size={13} /> Clear
                    </button>
                  </div>

                  <div className="zone-commit-row">
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setZoneEditing(false)}
                    >
                      <X size={14} /> Cancel
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => handleApplyZone(draftZone)}
                      disabled={draftZone.length < 3}
                    >
                      <Check size={14} /> Apply Zone
                    </button>
                  </div>
                </div>
              )}

              <ZoneEditorToolbar
                mode={drawMode}
                onModeChange={changeDrawMode}
                draft={zoneDraft}
                zoneName={zoneName}
                onZoneNameChange={setZoneName}
                schedule={zoneSchedule}
                onScheduleChange={setZoneSchedule}
                inSide={tripwireSide}
                onFlipDirection={() => setTripwireSide((s) => (s === 'left' ? 'right' : 'left'))}
                onSave={handleSaveZone}
                onClear={() => setZoneDraft(EMPTY_DRAFT)}
                zones={savedZones}
                onDeleteZone={handleDeleteZone}
                busy={zoneBusy}
                sourceKey={sourceKey}
                inherited={zonesInherited}
                error={zoneError}
              />
            </div>

            <div className="section-divider" />

            {/* 3. Detection Rules & Thresholds (Unified) */}
            <div className="settings-section">
              <h3 className="settings-section-title">
                <ShieldCheck size={14} /> Detection Rules &amp; Thresholds
              </h3>
              <div className="rule-toggle-grid" role="group" aria-label="Detection rule toggles">
                {RULE_TOGGLES.map((rule) => {
                  const on = enabledRules[rule.key] !== false;
                  return (
                    <button
                      key={rule.key}
                      type="button"
                      role="switch"
                      aria-checked={on}
                      aria-label={`${rule.label} detector`}
                      className={`rule-toggle-pill ${on ? 'on' : 'off'}`}
                      onClick={() => handleToggleRule(rule.key)}
                      disabled={ruleBusy === rule.key}
                    >
                      <i className={`dot ${on ? rule.severity : 'off'}`} />
                      {rule.label}
                      <span className="rule-toggle-state">{on ? 'ON' : 'OFF'}</span>
                    </button>
                  );
                })}
              </div>

              <div className="settings-row-between" style={{ marginTop: 6 }}>
                <label className="settings-section-title" htmlFor="loiter-slider">
                  Loitering threshold
                </label>
                <div className="threshold-value-wrap">
                  <input
                    type="number"
                    min="1"
                    max="600"
                    className="threshold-num tabular-nums"
                    value={loiterSeconds}
                    onChange={(e) =>
                      setLoiterSeconds(Math.max(1, Number(e.target.value) || 10))
                    }
                    aria-label="Loitering threshold in seconds"
                  />
                  <span className="unit-text">sec</span>
                </div>
              </div>
              <input
                id="loiter-slider"
                type="range"
                min="3"
                max="60"
                step="1"
                className="settings-slider"
                value={loiterSeconds}
                onChange={(e) => setLoiterSeconds(Number(e.target.value))}
              />

              <div className="settings-rules-list tabular-nums">
                <div className="settings-rule-item">
                  <span>
                    <i className="dot high" /> Restricted zone
                  </span>
                  <strong>{rules.zone_consecutive_frames} frames</strong>
                </div>
                <div className="settings-rule-item">
                  <span>
                    <i className="dot medium" /> Loitering
                  </span>
                  <strong>&gt;{loiterSeconds}s</strong>
                </div>
                <div className="settings-rule-item">
                  <span>
                    <i className="dot high" /> Unattended bag
                  </span>
                  <strong>&gt;{rules.unattended_seconds}s</strong>
                </div>
                <div className="settings-rule-item">
                  <span>Cooldown · clip</span>
                  <strong>{rules.cooldown_seconds}s · 10s</strong>
                </div>
              </div>
            </div>
          </div>
        </aside>
      )}
    </div>
  );
}
