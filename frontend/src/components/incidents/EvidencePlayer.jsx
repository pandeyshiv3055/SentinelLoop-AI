import { useRef, useState } from 'react';
import {
  Check,
  Copy,
  Download,
  FileVideo,
  Maximize2,
  RotateCcw,
  RotateCw,
} from 'lucide-react';
import { formatRuleLabel, formatTimestamp } from '../../utils/formatters';

const SPEEDS = [0.5, 1, 2];

/**
 * Rich Evidence Video Player with playback speed (0.5x / 1x / 2x), +/-2s skip,
 * direct clip download, copy summary, and fullscreen trigger.
 * Keeps preload="none" to preserve Chrome's HTTP/1.1 connection pool.
 */
export default function EvidencePlayer({ alert, clipSrc, thumbSrc, onExpand }) {
  const videoRef = useRef(null);
  const [speed, setSpeed] = useState(1);
  const [copied, setCopied] = useState(false);

  const applySpeed = (nextSpeed) => {
    setSpeed(nextSpeed);
    if (videoRef.current) {
      videoRef.current.playbackRate = nextSpeed;
    }
  };

  const skipSeconds = (delta) => {
    const v = videoRef.current;
    if (!v) return;
    const duration = Number.isFinite(v.duration) ? v.duration : 10;
    v.currentTime = Math.max(0, Math.min(duration, (v.currentTime || 0) + delta));
  };

  const copySummary = async () => {
    const text = `Alert #${alert.id} [${alert.severity}] ${formatRuleLabel(alert.rule_type)} (${formatTimestamp(alert.created_at)}): ${alert.summary}`;
    try {
      await navigator.clipboard?.writeText(text);
    } catch {
      // Clipboard may be unavailable in insecure contexts
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="rich-player">
      <div className="evidence-frame detail-evidence">
        {clipSrc ? (
          <>
            <video
              ref={videoRef}
              key={clipSrc}
              className="evidence-media"
              src={clipSrc}
              poster={thumbSrc}
              preload="none"
              controls
              muted
              loop
              playsInline
              onLoadedMetadata={() => {
                if (videoRef.current) videoRef.current.playbackRate = speed;
              }}
            />
            <span className="clip-badge">
              <FileVideo size={12} />
              10s evidence clip
            </span>
          </>
        ) : (
          <img
            className="evidence-media"
            src={thumbSrc}
            alt={`Alert #${alert.id} snapshot`}
          />
        )}
      </div>

      <div className="player-toolbar">
        {clipSrc ? (
          <div className="player-controls-left">
            <div className="speed-group" role="group" aria-label="Playback speed">
              {SPEEDS.map((s) => (
                <button
                  key={s}
                  type="button"
                  className={`speed-btn tabular-nums ${speed === s ? 'active' : ''}`}
                  onClick={() => applySpeed(s)}
                >
                  {s}×
                </button>
              ))}
            </div>
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={() => skipSeconds(-2)}
              title="Back 2 seconds"
            >
              <RotateCcw size={13} /> -2s
            </button>
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={() => skipSeconds(2)}
              title="Forward 2 seconds"
            >
              +2s <RotateCw size={13} />
            </button>
          </div>
        ) : (
          <span className="muted-note">Snapshot evidence</span>
        )}

        <div className="player-controls-right">
          <button
            type="button"
            className="btn-ghost-sm"
            onClick={copySummary}
            title="Copy alert summary to clipboard"
          >
            {copied ? <Check size={13} /> : <Copy size={13} />}
            {copied ? 'Copied' : 'Copy summary'}
          </button>

          {clipSrc && (
            <a
              className="btn-ghost-sm download-link"
              href={clipSrc}
              download={`sentinelloop-alert-${alert.id}.mp4`}
              title="Download evidence clip"
            >
              <Download size={13} />
              Download
            </a>
          )}

          {onExpand && (
            <button
              type="button"
              className="btn-ghost-sm"
              onClick={onExpand}
              title="Expand fullscreen"
            >
              <Maximize2 size={13} />
              Expand
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
