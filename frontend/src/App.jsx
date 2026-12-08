import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bell,
  Camera,
  CheckCircle2,
  Clock,
  Eye,
  FileVideo,
  Play,
  Radio,
  RefreshCw,
  Shield,
  Square,
  Upload,
  Video,
  Volume2,
  VolumeX,
  X,
  XCircle,
} from 'lucide-react';
import './App.css';
import AiTriagePanel from './components/AiTriagePanel';
import CopilotDrawer from './components/CopilotDrawer';
import OpsPanel from './components/OpsPanel';

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000';
const WS_URL = `${API_BASE.replace(/^http/, 'ws')}/ws/notifications`;
const WS_FALLBACK_URL = WS_URL.replace('//localhost', '//127.0.0.1');
const INITIAL_VISIBLE_ALERTS = 15;

const RULE_LABELS = {
  RESTRICTED_ZONE_INTRUSION: 'Restricted Zone Intrusion',
  LOITERING_DETECTED: 'Loitering Detected',
  UNATTENDED_OBJECT: 'Unattended Object',
};

function formatRuleLabel(ruleType) {
  return RULE_LABELS[ruleType] || ruleType;
}

function formatTimestamp(isoString) {
  if (!isoString) return '';
  try {
    const dt = new Date(isoString);
    return dt.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }) + ' • ' + dt.toLocaleDateString([], { month: 'short', day: 'numeric' });
  } catch {
    return isoString;
  }
}

function resolveMediaUrl(url) {
  if (!url) return '';
  if (url.startsWith('http://') || url.startsWith('https://')) return url;
  return `${API_BASE}${url}`;
}

export default function App() {
  // Stream & Source Controls
  const [sourceTab, setSourceTab] = useState('webcam'); // 'webcam' | 'upload' | 'rtsp'
  const [webcamIndex, setWebcamIndex] = useState('0');
  const [uploadedFile, setUploadedFile] = useState({ path: '', name: '' });
  const [uploading, setUploading] = useState(false);
  const [rtspUrl, setRtspUrl] = useState('rtsp://127.0.0.1:8554/live');
  const [loiterSeconds, setLoiterSeconds] = useState(10);

  const [streamStatus, setStreamStatus] = useState({
    running: false,
    source: '',
    fps: 0,
    active_tracks: 0,
    error: null,
  });
  const [streamSession, setStreamSession] = useState(1);
  const [feedMounted, setFeedMounted] = useState(false);
  const [streamActionBusy, setStreamActionBusy] = useState(false);
  const [uiError, setUiError] = useState('');

  // Alerts & Approval Queue
  const [alerts, setAlerts] = useState([]);
  const [filterStatus, setFilterStatus] = useState('PENDING'); // 'PENDING' | 'APPROVED' | 'DISAPPROVED' | 'ALL'
  const [visibleLimit, setVisibleLimit] = useState(INITIAL_VISIBLE_ALERTS);
  const [noteDrafts, setNoteDrafts] = useState({});
  const [aiTriage, setAiTriage] = useState({});
  const [reviewingIds, setReviewingIds] = useState({});
  const [highlightedAlertId, setHighlightedAlertId] = useState(null);

  // Notifications, WebSocket & Web Audio
  const [wsConnected, setWsConnected] = useState(false);
  const [toastAlert, setToastAlert] = useState(null);
  const [audioMuted, setAudioMuted] = useState(false);

  const audioCtxRef = useRef(null);
  const audioMutedRef = useRef(audioMuted);
  const playChimeRef = useRef(null);
  const stoppingStreamRef = useRef(false);
  const cardRefs = useRef({});
  const toastTimerRef = useRef(null);

  useEffect(() => {
    audioMutedRef.current = audioMuted;
  }, [audioMuted]);

  const unlockAudioContext = useCallback(() => {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      if (!audioCtxRef.current) {
        audioCtxRef.current = new AudioCtx();
      }
      if (audioCtxRef.current.state === 'suspended') {
        audioCtxRef.current.resume();
      }
      return audioCtxRef.current;
    } catch {
      return null;
    }
  }, []);

  const playAlertChime = useCallback(() => {
    if (audioMutedRef.current) return;
    try {
      const ctx = unlockAudioContext();
      if (!ctx) return;

      const now = ctx.currentTime;
      const gainNode = ctx.createGain();
      gainNode.connect(ctx.destination);
      gainNode.gain.setValueAtTime(0.001, now);
      gainNode.gain.exponentialRampToValueAtTime(0.11, now + 0.02);
      gainNode.gain.exponentialRampToValueAtTime(0.0001, now + 0.34);

      const osc1 = ctx.createOscillator();
      osc1.type = 'sine';
      osc1.frequency.setValueAtTime(880, now);
      osc1.frequency.setValueAtTime(1174.66, now + 0.12);
      osc1.connect(gainNode);

      osc1.start(now);
      osc1.stop(now + 0.35);
    } catch {
      // Ignore browser autoplay restrictions prior to user gesture
    }
  }, [unlockAudioContext]);

  useEffect(() => {
    playChimeRef.current = playAlertChime;
  }, [playAlertChime]);

  const fetchAlerts = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/alerts?status=ALL`);
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data)) {
        setAlerts(data);
      }
    } catch {
      // Backend might not be started yet
    }
  }, []);

  const fetchStreamStatus = useCallback(async () => {
    if (stoppingStreamRef.current) return;
    try {
      const res = await fetch(`${API_BASE}/api/stream/status`);
      if (!res.ok || stoppingStreamRef.current) return;
      const data = await res.json();
      setStreamStatus(data);
      setFeedMounted(Boolean(data.running || data.error));
      if (data.error) {
        setUiError(data.error);
      }
    } catch {
      // Ignore transient network errors
    }
  }, []);

  // Initial load + status polling
  useEffect(() => {
    fetchAlerts();
    fetchStreamStatus();

    const interval = setInterval(() => {
      fetchStreamStatus();
    }, 2000);

    return () => clearInterval(interval);
  }, [fetchAlerts, fetchStreamStatus]);

  // Real-time WebSocket subscription to ws://localhost:8000/ws/notifications with exponential backoff
  useEffect(() => {
    let activeSocket = null;
    let reconnectTimeout = null;
    let pingInterval = null;
    let disposed = false;
    let retryDelayMs = 1000;
    let attemptCount = 0;

    const clearTimers = () => {
      if (pingInterval) {
        clearInterval(pingInterval);
        pingInterval = null;
      }
      if (reconnectTimeout) {
        clearTimeout(reconnectTimeout);
        reconnectTimeout = null;
      }
    };

    const scheduleReconnect = () => {
      if (disposed) return;
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
      const delay = retryDelayMs;
      retryDelayMs = Math.min(Math.round(retryDelayMs * 1.8), 8000);
      reconnectTimeout = setTimeout(connectWs, delay);
    };

    const connectWs = () => {
      if (disposed) return;

      const targetUrl = attemptCount % 2 === 0 ? WS_URL : WS_FALLBACK_URL;
      attemptCount += 1;

      let socket;
      try {
        socket = new WebSocket(targetUrl);
      } catch {
        setWsConnected(false);
        scheduleReconnect();
        return;
      }

      activeSocket = socket;

      socket.onopen = () => {
        if (disposed || socket !== activeSocket) {
          try {
            socket.close();
          } catch {
            // Ignore close error on stale socket
          }
          return;
        }
        retryDelayMs = 1000;
        setWsConnected(true);
        if (pingInterval) clearInterval(pingInterval);
        pingInterval = setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) {
            socket.send('ping');
          }
        }, 20000);
      };

      socket.onmessage = (evt) => {
        if (disposed || socket !== activeSocket) return;
        try {
          const payload = JSON.parse(evt.data);
          const eventType = payload.event || payload.type;
          if (eventType === 'PONG') return;
          if (eventType === 'AI_TRIAGE_READY') {
            if (payload.alert_id && payload.triage) {
              setAiTriage((prev) => ({ ...prev, [payload.alert_id]: payload.triage }));
            }
            return;
          }
          const incoming = payload.alert;
          if (!incoming || !incoming.id) return;

          if (eventType === 'NEW_ALERT') {
            setAlerts((prev) => {
              const exists = prev.some((a) => a.id === incoming.id);
              if (exists) {
                return prev.map((a) => (a.id === incoming.id ? incoming : a));
              }
              return [incoming, ...prev];
            });
            if (playChimeRef.current) {
              playChimeRef.current();
            }
            setToastAlert(incoming);
            if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
            toastTimerRef.current = setTimeout(() => {
              setToastAlert(null);
            }, 9000);
          } else if (eventType === 'ALERT_CLIP_READY' || eventType === 'ALERT_UPDATED') {
            setAlerts((prev) =>
              prev.map((item) => (item.id === incoming.id ? { ...item, ...incoming } : item))
            );
          }
        } catch {
          // Ignore malformed WS message
        }
      };

      socket.onclose = () => {
        if (pingInterval) {
          clearInterval(pingInterval);
          pingInterval = null;
        }
        if (disposed || socket !== activeSocket) return;
        setWsConnected(false);
        scheduleReconnect();
      };

      socket.onerror = () => {
        if (disposed || socket !== activeSocket) return;
        try {
          if (
            socket.readyState === WebSocket.OPEN ||
            socket.readyState === WebSocket.CONNECTING
          ) {
            socket.close();
          }
        } catch {
          // Ignore socket close error
        }
      };
    };

    // Slight initial defer avoids React StrictMode double-mount aborting an in-flight handshake
    reconnectTimeout = setTimeout(connectWs, 40);

    return () => {
      disposed = true;
      clearTimers();
      if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
      if (activeSocket) {
        const sock = activeSocket;
        activeSocket = null;
        sock.onmessage = null;
        sock.onclose = null;
        sock.onerror = null;
        if (sock.readyState === WebSocket.OPEN) {
          sock.close();
        } else if (sock.readyState === WebSocket.CONNECTING) {
          sock.onopen = () => {
            try {
              sock.close();
            } catch {
              // Ignore
            }
          };
        }
      }
    };
  }, []);

  const counts = useMemo(() => {
    let pending = 0;
    let approved = 0;
    let disapproved = 0;
    for (const a of alerts) {
      if (a.status === 'PENDING') pending += 1;
      else if (a.status === 'APPROVED') approved += 1;
      else if (a.status === 'DISAPPROVED') disapproved += 1;
    }
    return {
      PENDING: pending,
      APPROVED: approved,
      DISAPPROVED: disapproved,
      ALL: alerts.length,
    };
  }, [alerts]);

  const filteredAlerts = useMemo(() => {
    if (filterStatus === 'ALL') return alerts;
    return alerts.filter((a) => a.status === filterStatus);
  }, [alerts, filterStatus]);

  const visibleAlerts = useMemo(
    () => filteredAlerts.slice(0, visibleLimit),
    [filteredAlerts, visibleLimit]
  );

  const activeSourceValue = useMemo(() => {
    if (sourceTab === 'webcam') return webcamIndex.trim() || '0';
    if (sourceTab === 'upload') return uploadedFile.path;
    return rtspUrl.trim();
  }, [sourceTab, webcamIndex, uploadedFile.path, rtspUrl]);

  const handleUploadChange = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    unlockAudioContext();
    setUiError('');
    setUploading(true);

    try {
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch(`${API_BASE}/api/stream/upload`, {
        method: 'POST',
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Video upload failed.');
      }
      setUploadedFile({
        path: data.file_path,
        name: data.filename || file.name,
      });
    } catch (err) {
      setUiError(err.message || 'Unable to upload MP4 file.');
    } finally {
      setUploading(false);
      event.target.value = '';
    }
  };

  const handleStartMonitoring = async () => {
    unlockAudioContext();
    setUiError('');

    if (sourceTab === 'upload' && !uploadedFile.path) {
      setUiError('Please upload an MP4 test video before starting monitoring.');
      return;
    }
    if (sourceTab === 'rtsp' && !rtspUrl.trim()) {
      setUiError('Please enter a valid RTSP stream URL.');
      return;
    }

    setStreamActionBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/stream/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source: activeSourceValue,
          loiter_seconds: Number(loiterSeconds) || 10,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || 'Failed to start video stream.');
      }
      stoppingStreamRef.current = false;
      setStreamSession((s) => s + 1);
      setStreamStatus(data);
      setFeedMounted(true);
    } catch (err) {
      setUiError(err.message || 'Could not reach backend server on port 8000.');
    } finally {
      setStreamActionBusy(false);
    }
  };

  const handleStopMonitoring = async () => {
    unlockAudioContext();
    setUiError('');
    stoppingStreamRef.current = true;
    // Unmount MJPEG <img> immediately to release the open HTTP stream socket before POST /api/stream/stop
    setFeedMounted(false);
    setStreamStatus((prev) => ({
      ...prev,
      running: false,
      fps: 0,
      active_tracks: 0,
      error: null,
    }));
    setStreamActionBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/stream/stop`, {
        method: 'POST',
      });
      if (res.ok) {
        const data = await res.json();
        setStreamStatus(data);
        setFeedMounted(false);
      }
    } catch (err) {
      setUiError(err.message || 'Failed stopping video stream.');
    } finally {
      stoppingStreamRef.current = false;
      setStreamActionBusy(false);
    }
  };

  const handleReviewDecision = async (alertId, decision) => {
    unlockAudioContext();
    setReviewingIds((prev) => ({ ...prev, [alertId]: true }));
    try {
      const note = (noteDrafts[alertId] || '').trim();
      const res = await fetch(`${API_BASE}/api/alerts/${alertId}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          decision,
          manager_note: note || null,
        }),
      });
      const updated = await res.json();
      if (!res.ok) {
        throw new Error(updated.detail || 'Failed submitting review decision.');
      }
      setAlerts((prev) => prev.map((a) => (a.id === alertId ? updated : a)));
      setNoteDrafts((prev) => {
        const next = { ...prev };
        delete next[alertId];
        return next;
      });
    } catch (err) {
      setUiError(err.message || 'Unable to save review decision.');
    } finally {
      setReviewingIds((prev) => ({ ...prev, [alertId]: false }));
    }
  };

  const focusAlertForReview = (alertObj) => {
    if (!alertObj) return;
    setFilterStatus('PENDING');
    setHighlightedAlertId(alertObj.id);
    setToastAlert(null);
    setTimeout(() => {
      const el = cardRefs.current[alertObj.id];
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    }, 80);
    setTimeout(() => {
      setHighlightedAlertId((curr) => (curr === alertObj.id ? null : curr));
    }, 3500);
  };

  return (
    <div className="app-shell">
      {/* 1. Enterprise Header Bar */}
      <header className="top-header">
        <div className="brand-group">
          <div className="brand-icon">
            <Shield size={20} />
          </div>
          <div className="brand-titles">
            <h1>GuardVision AI — Activity &amp; Approval Console</h1>
            <p className="brand-subtitle">
              Real-Time Computer Vision Anomaly Detection &amp; Manager Verification
            </p>
          </div>
        </div>

        <div className="header-actions">
          <div
            className={`ws-indicator ${wsConnected ? 'connected' : ''}`}
            title={`WebSocket channel (${WS_URL})`}
          >
            <span className={`ws-dot ${wsConnected ? 'connected' : ''}`} />
            {wsConnected ? 'CONNECTED' : 'Reconnecting...'}
          </div>

          <div className={`status-pill ${streamStatus.running ? 'active' : ''}`}>
            <span className="pulse-dot" />
            {streamStatus.running ? 'MONITORING ACTIVE' : 'IDLE'}
          </div>

          <button
            type="button"
            className="icon-btn"
            onClick={() => {
              unlockAudioContext();
              setAudioMuted((m) => !m);
            }}
            title={audioMuted ? 'Unmute alert audio chime' : 'Mute alert audio chime'}
          >
            {audioMuted ? <VolumeX size={17} /> : <Volume2 size={17} />}
          </button>

          <button
            type="button"
            className="icon-btn"
            onClick={() => {
              unlockAudioContext();
              setFilterStatus('PENDING');
            }}
            title="View pending incidents awaiting manager approval"
          >
            <Bell size={17} />
            <span className={`bell-badge ${counts.PENDING === 0 ? 'zero' : ''}`}>
              {counts.PENDING}
            </span>
          </button>
        </div>
      </header>

      {/* 2. Top Slide-In Toast Notification Banner */}
      {toastAlert && (
        <div className="toast-banner-wrapper">
          <div
            className={`toast-banner ${toastAlert.severity === 'HIGH' ? 'high' : ''}`}
            role="alert"
          >
            <div
              className="toast-clickable"
              onClick={() => focusAlertForReview(toastAlert)}
            >
              <div className="toast-icon">
                <AlertTriangle size={18} />
              </div>
              <div className="toast-content">
                <span className="toast-headline">
                  New Unusual Activity Detected — Click to Review
                </span>
                <span className="toast-subtext">
                  [{toastAlert.severity}] {formatRuleLabel(toastAlert.rule_type)} —{' '}
                  {toastAlert.summary}
                </span>
              </div>
            </div>
            <button
              type="button"
              className="toast-dismiss"
              onClick={() => setToastAlert(null)}
              aria-label="Dismiss notification"
            >
              <X size={16} />
            </button>
          </div>
        </div>
      )}

      {/* 3 & 4. Main Workspace Grid (60% Monitor / 40% Approval Queue) */}
      <main className="workspace-grid">
        {/* LEFT COLUMN (60%) — Live Camera & Detection Monitor */}
        <section className="panel-card">
          <div className="panel-header">
            <div className="panel-title-group">
              <Eye size={18} color="#2563EB" />
              <h2>Live Camera &amp; Detection Monitor</h2>
            </div>
            <span className="panel-meta">
              {streamStatus.running
                ? `${streamStatus.fps.toFixed(1)} FPS • ${streamStatus.active_tracks} Active Tracks`
                : 'Stream Standby'}
            </span>
          </div>

          <div className="panel-body">
            {/* Source Selector Tabs */}
            <div className="source-tabs" role="tablist">
              <button
                type="button"
                className={`source-tab ${sourceTab === 'webcam' ? 'active' : ''}`}
                onClick={() => setSourceTab('webcam')}
              >
                <Camera size={15} />
                Webcam (0)
              </button>
              <button
                type="button"
                className={`source-tab ${sourceTab === 'upload' ? 'active' : ''}`}
                onClick={() => setSourceTab('upload')}
              >
                <Upload size={15} />
                Upload MP4 Video
              </button>
              <button
                type="button"
                className={`source-tab ${sourceTab === 'rtsp' ? 'active' : ''}`}
                onClick={() => setSourceTab('rtsp')}
              >
                <Radio size={15} />
                RTSP URL
              </button>
            </div>

            {/* Source Input Panel */}
            <div className="source-config-box">
              {sourceTab === 'webcam' && (
                <div className="input-row">
                  <label className="field-label" htmlFor="webcam-select">
                    Camera Device Index:
                  </label>
                  <select
                    id="webcam-select"
                    className="select-input"
                    value={webcamIndex}
                    onChange={(e) => setWebcamIndex(e.target.value)}
                  >
                    <option value="0">Webcam 0 — Primary Integrated / USB Camera (Auto-probes 0, 1, 2)</option>
                    <option value="1">Webcam 1 — Secondary External Camera</option>
                    <option value="2">Webcam 2 — Tertiary / Virtual Camera</option>
                  </select>
                </div>
              )}

              {sourceTab === 'upload' && (
                <div className="upload-zone">
                  <label className="upload-btn-label">
                    <Upload size={15} />
                    {uploading ? 'Uploading MP4...' : 'Choose Test MP4 Video'}
                    <input
                      type="file"
                      accept="video/mp4,video/webm,video/quicktime,video/x-msvideo,.mp4"
                      onChange={handleUploadChange}
                      disabled={uploading}
                    />
                  </label>

                  {uploadedFile.path ? (
                    <span className="uploaded-file-pill">
                      <FileVideo size={14} color="#2563EB" />
                      Ready: <strong>{uploadedFile.name}</strong>
                    </span>
                  ) : (
                    <span className="panel-meta">
                      Upload a recorded CCTV / test .mp4 file to inspect anomaly rules
                    </span>
                  )}
                </div>
              )}

              {sourceTab === 'rtsp' && (
                <div className="input-row">
                  <label className="field-label" htmlFor="rtsp-input">
                    Network Stream URL:
                  </label>
                  <input
                    id="rtsp-input"
                    type="text"
                    className="text-input"
                    placeholder="rtsp://admin:password@192.168.1.50:554/stream1"
                    value={rtspUrl}
                    onChange={(e) => setRtspUrl(e.target.value)}
                  />
                </div>
              )}
            </div>

            {/* Stream Controls & Loitering Threshold Slider */}
            <div className="controls-toolbar">
              <div className="threshold-control">
                <label className="field-label" htmlFor="loiter-slider">
                  Loitering Threshold (sec):
                </label>
                <input
                  id="loiter-slider"
                  type="range"
                  min="3"
                  max="60"
                  step="1"
                  className="threshold-slider"
                  value={loiterSeconds}
                  onChange={(e) => setLoiterSeconds(Number(e.target.value))}
                />
                <input
                  type="number"
                  min="1"
                  max="300"
                  className="threshold-number"
                  value={loiterSeconds}
                  onChange={(e) =>
                    setLoiterSeconds(Math.max(1, Number(e.target.value) || 10))
                  }
                  aria-label="Loitering threshold in seconds"
                />
              </div>

              <div className="action-buttons">
                <button
                  type="button"
                  className="btn-primary"
                  onClick={handleStartMonitoring}
                  disabled={streamActionBusy || uploading}
                >
                  <Play size={15} />
                  {streamStatus.running ? 'Restart Monitoring' : 'Start Monitoring'}
                </button>

                <button
                  type="button"
                  className="btn-stop"
                  onClick={handleStopMonitoring}
                  disabled={(!streamStatus.running && !streamStatus.error) || streamActionBusy}
                >
                  <Square size={14} />
                  Stop
                </button>
              </div>
            </div>

            {uiError && (
              <div className="error-alert">
                <AlertTriangle size={16} />
                <span>{uiError}</span>
              </div>
            )}

            {/* Live MJPEG Video Viewport (unmounts immediately on Stop to sever MJPEG socket & release camera) */}
            <div className="video-viewport">
              {feedMounted && (streamStatus.running || streamStatus.error) ? (
                <>
                  <img
                    key={streamSession}
                    className="live-feed-img"
                    src={`${API_BASE}/api/stream/feed?session=${streamSession}`}
                    alt="GuardVision Live & Diagnostic Stream"
                  />
                  {streamStatus.running && (
                    <div className="viewport-overlay-bar">
                      <Activity size={14} color="#4ADE80" />
                      <span>
                        {streamStatus.fps.toFixed(1)} FPS • {streamStatus.active_tracks}{' '}
                        Tracked
                      </span>
                    </div>
                  )}
                </>
              ) : (
                <div className="viewport-placeholder">
                  <div className="placeholder-icon-ring">
                    <Video size={26} />
                  </div>
                  <h3>Detection Stream Offline</h3>
                  <p>
                    Select Webcam (0), upload an MP4 video clip, or enter an RTSP camera
                    address above, then click <strong>Start Monitoring</strong> to launch
                    real-time YOLO + ByteTrack anomaly inspection.
                  </p>
                </div>
              )}
            </div>

            {/* Active Detection Rules Legend */}
            <div className="rules-legend">
              <div className="legend-heading">
                <span>Active AI Anomaly Rules</span>
                <span>20s Cooldown • 10s Evidence Clip (5s Pre + 5s Post)</span>
              </div>
              <div className="rules-grid">
                <div className="rule-card">
                  <div className="rule-card-top">
                    <span className="rule-name">Restricted Zone Intrusion</span>
                    <span className="severity-badge high">HIGH</span>
                  </div>
                  <p className="rule-desc">
                    Triggers when a tracked person stays inside Restricted Zone A for 5+
                    consecutive frames.
                  </p>
                </div>

                <div className="rule-card">
                  <div className="rule-card-top">
                    <span className="rule-name">Loitering &gt; {loiterSeconds}s</span>
                    <span className="severity-badge medium">MEDIUM</span>
                  </div>
                  <p className="rule-desc">
                    Triggers when the same person remains continuously in view beyond{' '}
                    {loiterSeconds} seconds.
                  </p>
                </div>

                <div className="rule-card">
                  <div className="rule-card-top">
                    <span className="rule-name">Unattended Bag &gt; 8s</span>
                    <span className="severity-badge high">HIGH</span>
                  </div>
                  <p className="rule-desc">
                    Triggers when a backpack or suitcase is left &gt;180px from every
                    person for over 8 seconds.
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* RIGHT COLUMN (40%) — Manager Notification & Approval Queue */}
        <aside className="panel-card">
          <div className="panel-header">
            <div className="panel-title-group">
              <Bell size={18} color="#2563EB" />
              <h2>Manager Notification &amp; Approval Queue</h2>
            </div>
            <button
              type="button"
              className="icon-btn"
              onClick={fetchAlerts}
              title="Refresh incident queue"
            >
              <RefreshCw size={14} />
            </button>
          </div>

          {/* Filter Tabs */}
          <div className="filter-tabs" role="tablist">
            {[
              { key: 'PENDING', label: 'Pending' },
              { key: 'APPROVED', label: 'Approved' },
              { key: 'DISAPPROVED', label: 'Disapproved' },
              { key: 'ALL', label: 'All' },
            ].map((tab) => (
              <button
                key={tab.key}
                type="button"
                className={`filter-tab ${filterStatus === tab.key ? 'active' : ''}`}
                onClick={() => {
                  setFilterStatus(tab.key);
                  setVisibleLimit(INITIAL_VISIBLE_ALERTS);
                }}
              >
                <span>{tab.label}</span>
                <span className="tab-count">{counts[tab.key]}</span>
              </button>
            ))}
          </div>

          {/* Incident Alert Cards */}
          <div className="alerts-list">
            {filteredAlerts.length === 0 ? (
              <div className="empty-queue">
                <CheckCircle2 size={30} color="#94A3B8" />
                <h3>No {filterStatus !== 'ALL' ? filterStatus.toLowerCase() : ''} incidents</h3>
                <p>
                  {filterStatus === 'PENDING'
                    ? 'All unusual activity alerts have been reviewed. New detections will appear here automatically in real time.'
                    : 'No recorded alerts match this filter yet.'}
                </p>
              </div>
            ) : (
              <>
                {visibleAlerts.map((alert) => {
                  const isPending = alert.status === 'PENDING';
                  const isHigh = alert.severity === 'HIGH';
                  const isBusy = Boolean(reviewingIds[alert.id]);
                  const thumbSrc = resolveMediaUrl(alert.thumbnail_url);
                  const clipSrc = resolveMediaUrl(alert.clip_url);

                  return (
                    <article
                      key={alert.id}
                      ref={(el) => {
                        if (el) cardRefs.current[alert.id] = el;
                      }}
                      className={[
                        'alert-card',
                        isPending ? 'pending' : '',
                        isHigh ? 'high-sev' : '',
                        highlightedAlertId === alert.id ? 'highlighted' : '',
                      ]
                        .filter(Boolean)
                        .join(' ')}
                    >
                      <div className="alert-card-header">
                        <div className="badge-row">
                          <span
                            className={`severity-badge ${isHigh ? 'high' : 'medium'}`}
                          >
                            {alert.severity}
                          </span>
                          <span className="rule-badge">
                            {formatRuleLabel(alert.rule_type)}
                          </span>
                        </div>

                        <span className="alert-timestamp">
                          <Clock size={12} />
                          {formatTimestamp(alert.created_at)}
                        </span>
                      </div>

                      <div className="telemetry-chips">
                        <span className="telemetry-chip">Alert #{alert.id}</span>
                        <span className="telemetry-chip">
                          Tracker #{alert.tracker_id}
                        </span>
                        <span className="telemetry-chip">
                          Confidence {Math.round((alert.confidence || 0) * 100)}%
                        </span>
                        <span className="telemetry-chip">{alert.camera_source}</span>
                      </div>

                      <p className="alert-summary">{alert.summary}</p>

                      {/* Evidence Media Player: preload="none" prevents starving Chrome's 6-socket HTTP/1.1 pool */}
                      <div className="evidence-box">
                        {clipSrc ? (
                          <>
                            <video
                              key={clipSrc}
                              className="evidence-video"
                              src={clipSrc}
                              poster={thumbSrc}
                              preload="none"
                              controls
                              muted
                              loop
                              playsInline
                            />
                            <span className="clip-ready-tag">
                              <FileVideo size={12} />
                              10s Evidence Clip
                            </span>
                          </>
                        ) : (
                          <>
                            <img
                              className="evidence-thumb"
                              src={thumbSrc}
                              loading="lazy"
                              alt={`Alert #${alert.id} evidence snapshot`}
                            />
                            <div className="encoding-pill">
                              <RefreshCw size={13} className="spin-icon" />
                              <span>
                                Capturing post-event buffer &amp; encoding H.264 clip...
                              </span>
                            </div>
                          </>
                        )}
                      </div>

                      <AiTriagePanel
                        alertId={alert.id}
                        triage={aiTriage[alert.id]}
                        apiBase={API_BASE}
                        disabled={!isPending || isBusy}
                        onUseNote={(text) =>
                          setNoteDrafts((prev) => ({ ...prev, [alert.id]: text }))
                        }
                      />

                      {/* Manager Approval Controls OR Locked Decision State */}
                      {isPending ? (
                        <div className="review-form">
                          <input
                            type="text"
                            className="note-input"
                            placeholder="Add review note (optional)..."
                            value={noteDrafts[alert.id] || ''}
                            onChange={(e) =>
                              setNoteDrafts((prev) => ({
                                ...prev,
                                [alert.id]: e.target.value,
                              }))
                            }
                            disabled={isBusy}
                          />
                          <div className="decision-buttons">
                            <button
                              type="button"
                              className="btn-approve"
                              onClick={() => handleReviewDecision(alert.id, 'APPROVED')}
                              disabled={isBusy}
                            >
                              <CheckCircle2 size={15} />
                              Approve Incident
                            </button>
                            <button
                              type="button"
                              className="btn-disapprove"
                              onClick={() =>
                                handleReviewDecision(alert.id, 'DISAPPROVED')
                              }
                              disabled={isBusy}
                            >
                              <XCircle size={15} />
                              Disapprove (False Alarm)
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div
                          className={`reviewed-footer ${
                            alert.status === 'APPROVED' ? 'approved' : 'disapproved'
                          }`}
                        >
                          <div className="reviewed-top">
                            <span className="locked-status-badge">
                              {alert.status === 'APPROVED' ? (
                                <CheckCircle2 size={14} />
                              ) : (
                                <XCircle size={14} />
                              )}
                              {alert.status === 'APPROVED'
                                ? 'APPROVED — INCIDENT VERIFIED'
                                : 'DISAPPROVED — FALSE ALARM'}
                            </span>
                            {alert.reviewed_at && (
                              <span className="reviewed-time">
                                Reviewed {formatTimestamp(alert.reviewed_at)}
                              </span>
                            )}
                          </div>
                          {alert.manager_note && (
                            <p className="reviewed-note">
                              &ldquo;{alert.manager_note}&rdquo;
                            </p>
                          )}
                        </div>
                      )}
                    </article>
                  );
                })}

                {filteredAlerts.length > visibleLimit && (
                  <button
                    type="button"
                    className="btn-load-more"
                    onClick={() =>
                      setVisibleLimit((curr) => curr + INITIAL_VISIBLE_ALERTS)
                    }
                  >
                    Show More Incidents ({filteredAlerts.length - visibleLimit} older)
                  </button>
                )}
              </>
            )}
          </div>
        </aside>
      </main>
      <CopilotDrawer apiBase={API_BASE} />
      <OpsPanel apiBase={API_BASE} />
    </div>
  );
}
