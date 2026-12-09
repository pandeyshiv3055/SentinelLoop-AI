import { useMemo, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Camera,
  CheckCircle2,
  FileVideo,
  Pentagon,
  Play,
  Radio,
  RefreshCw,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Upload,
  Video,
} from 'lucide-react';
import { API_BASE } from '../api/client';
import AlertCard from '../components/incidents/AlertCard';
import ZoneEditorOverlay from '../components/monitor/ZoneEditorOverlay';

const INITIAL_VISIBLE = 15;
const FALLBACK_ZONE = [
  [0.55, 0.25],
  [0.92, 0.25],
  [0.92, 0.85],
  [0.55, 0.85],
];

export default function LiveMonitorPage({
  stream,
  alertsState,
  filterStatus,
  onFilterChange,
  highlightedAlertId,
  cardRefs,
  onInspectAlert,
  onOpenIncidents,
}) {
  const [sourceTab, setSourceTab] = useState('webcam');
  const [webcamIndex, setWebcamIndex] = useState('0');
  const [rtspUrl, setRtspUrl] = useState('rtsp://127.0.0.1:8554/live');
  const [loiterSeconds, setLoiterSeconds] = useState(
    () => Number(stream.rules?.loiter_seconds) || 10
  );
  const [configOpen, setConfigOpen] = useState(true);
  const [dragActive, setDragActive] = useState(false);
  const [visibleLimit, setVisibleLimit] = useState(INITIAL_VISIBLE);

  // Interactive Frigate-style Restricted Zone Editor
  const [zoneEditing, setZoneEditing] = useState(false);
  const [customZone, setCustomZone] = useState(null);
  const [draftZone, setDraftZone] = useState(FALLBACK_ZONE);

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
      return;
    }
    if (sourceTab === 'rtsp' && !rtspUrl.trim()) {
      setStreamError('Enter a valid RTSP stream URL before starting monitoring.');
      return;
    }
    const ok = await start({
      source: activeSourceValue,
      loiterSeconds,
      restrictedZone: overrideZone,
    });
    if (ok) {
      setConfigOpen(false);
    }
  };

  const openZoneEditor = () => {
    setDraftZone(customZone || defaultZone);
    setZoneEditing(true);
  };

  const handleApplyZone = async (points) => {
    setCustomZone(points);
    setZoneEditing(false);
    if (streamStatus.running) {
      await handleStart(points);
    }
  };

  const combinedError = streamError || alertError;

  return (
    <div className="frigate-monitor-grid">
      {/* Left: Video-First Camera Canvas */}
      <section className="card monitor-main">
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
                : 'Select source to begin'}
            </span>
          </div>

          <div className="camera-bar-actions">
            <button
              type="button"
              className={`btn btn-secondary ${zoneEditing ? 'btn-active-outline' : ''}`}
              onClick={() => (zoneEditing ? setZoneEditing(false) : openZoneEditor())}
              title="Draw or reshape the restricted zone directly over the video"
            >
              <Pentagon size={15} />
              {zoneEditing ? 'Close Zone Editor' : customZone ? 'Zone (Custom)' : 'Edit Zone'}
            </button>

            <button
              type="button"
              className={`btn btn-secondary ${configOpen ? 'btn-active-outline' : ''}`}
              onClick={() => setConfigOpen((v) => !v)}
              aria-expanded={configOpen}
            >
              <SlidersHorizontal size={15} />
              Source
            </button>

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
          </div>
        </div>

        <div className="card-body monitor-body">
          {/* Collapsible Source & Threshold Strip */}
          {configOpen && (
            <div className="source-drawer">
              <div className="source-bar">
                <div className="segmented-tabs" role="tablist" aria-label="Video source">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={sourceTab === 'webcam'}
                    className={`seg-tab ${sourceTab === 'webcam' ? 'active' : ''}`}
                    onClick={() => setSourceTab('webcam')}
                  >
                    <Camera size={15} />
                    Camera
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={sourceTab === 'upload'}
                    className={`seg-tab ${sourceTab === 'upload' ? 'active' : ''}`}
                    onClick={() => setSourceTab('upload')}
                  >
                    <Upload size={15} />
                    Upload Video
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={sourceTab === 'rtsp'}
                    className={`seg-tab ${sourceTab === 'rtsp' ? 'active' : ''}`}
                    onClick={() => setSourceTab('rtsp')}
                  >
                    <Radio size={15} />
                    RTSP Stream
                  </button>
                </div>

                <div className="threshold-inline">
                  <label htmlFor="loiter-slider">Loitering threshold</label>
                  <input
                    id="loiter-slider"
                    type="range"
                    min="3"
                    max="60"
                    step="1"
                    value={loiterSeconds}
                    onChange={(e) => setLoiterSeconds(Number(e.target.value))}
                  />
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
              </div>

              <div className="source-config">
                {sourceTab === 'webcam' && (
                  <div className="inline-field">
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
                    className={`dropzone ${dragActive ? 'drag-active' : ''}`}
                    onDragOver={(e) => {
                      e.preventDefault();
                      setDragActive(true);
                    }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={handleDrop}
                  >
                    <label className="btn btn-secondary upload-label">
                      <Upload size={15} />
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
                        Ready: <strong>{uploadedFile.name}</strong>
                      </span>
                    ) : (
                      <span className="dropzone-hint">
                        Drag and drop an MP4 or MOV recording here to inspect detection rules
                      </span>
                    )}
                  </div>
                )}

                {sourceTab === 'rtsp' && (
                  <div className="inline-field">
                    <label htmlFor="rtsp-input">Stream URL</label>
                    <input
                      id="rtsp-input"
                      type="text"
                      className="field-control"
                      placeholder="rtsp://username:password@camera-ip:554/stream1"
                      value={rtspUrl}
                      onChange={(e) => setRtspUrl(e.target.value)}
                    />
                  </div>
                )}
              </div>
            </div>
          )}

          {combinedError && (
            <div className="banner-error" role="alert">
              <AlertTriangle size={16} />
              <span>{combinedError}</span>
            </div>
          )}

          {/* Cinema Video Viewport + Interactive Zone Editor Overlay */}
          <div className="viewport frigate-viewport">
            {feedMounted && (streamStatus.running || streamStatus.error) ? (
              <>
                <img
                  key={streamSession}
                  className="viewport-img"
                  src={`${API_BASE}/api/stream/feed?session=${streamSession}`}
                  alt="SentinelLoop live detection feed"
                />
                {streamStatus.running && !zoneEditing && (
                  <div className="viewport-hud tabular-nums">
                    <Activity size={14} />
                    <span>
                      {Number(streamStatus.fps || 0).toFixed(1)} fps · {streamStatus.active_tracks}{' '}
                      tracked
                    </span>
                  </div>
                )}
              </>
            ) : (
              <div className="viewport-empty">
                <div className="viewport-empty-icon">
                  <Video size={26} />
                </div>
                <h3>Camera standby</h3>
                <p>
                  Choose a camera, upload a clip, or enter an RTSP URL, then click{' '}
                  <strong>Start Monitoring</strong>. Use <strong>Edit Zone</strong> anytime to draw
                  your restricted area directly over the frame.
                </p>
              </div>
            )}

            {zoneEditing && (
              <ZoneEditorOverlay
                points={draftZone}
                defaultPoints={defaultZone}
                onChange={setDraftZone}
                onApply={handleApplyZone}
                onCancel={() => setZoneEditing(false)}
              />
            )}
          </div>

          {/* Compact Frigate-Style Rule Telemetry Strip */}
          <div className="rule-pills-bar">
            <span className="rule-pills-label">
              <ShieldCheck size={14} />
              Active rules
            </span>
            <div className="rule-pill-chips tabular-nums">
              <span className="rule-chip">
                <span className="dot high" />
                Restricted zone · {rules.zone_consecutive_frames} frames
                {customZone ? ' (custom)' : ''}
              </span>
              <span className="rule-chip">
                <span className="dot medium" />
                Loitering · &gt;{loiterSeconds}s
              </span>
              <span className="rule-chip">
                <span className="dot high" />
                Unattended bag · &gt;{rules.unattended_seconds}s
              </span>
              <span className="rule-chip muted">
                Cooldown {rules.cooldown_seconds}s · 10s clip
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Right: Frigate-Style Live Review Dock */}
      <aside className="card monitor-queue">
        <div className="card-header">
          <div className="card-title-group">
            <h2>Review Queue</h2>
            <span className="card-meta tabular-nums">{counts.PENDING} pending</span>
          </div>
          <div className="queue-header-actions">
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

        <div className="filter-bar" role="tablist" aria-label="Filter alerts by status">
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

        <div className="queue-scroll">
          {filteredAlerts.length === 0 ? (
            <div className="empty-state">
              <CheckCircle2 size={28} />
              <h3>
                No {filterStatus === 'ALL' ? '' : filterStatus.toLowerCase()} alerts
              </h3>
              <p>
                {filterStatus === 'PENDING'
                  ? 'Everything is reviewed. New detections will appear here live.'
                  : 'No recorded alerts match this filter yet.'}
              </p>
            </div>
          ) : (
            <>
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
      </aside>
    </div>
  );
}
