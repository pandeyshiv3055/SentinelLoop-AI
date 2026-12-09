import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeftRight, Eye, Pentagon, Save, Shield, Trash2, Waypoints, X } from 'lucide-react';
import {
  DEFAULT_NATURAL_H,
  DEFAULT_NATURAL_W,
  EMPTY_DRAFT,
  ZONE_TYPE_META,
  clientToNormalized,
  isDraftComplete,
  normalizedToCanvas,
  rectFromCorners,
} from '../utils/zoneGeometry';

const DRAW_MODES = [
  { key: 'VIEW', label: 'View Only', icon: Eye },
  { key: 'TRIPWIRE', label: 'Draw Gate Tripwire', icon: Waypoints },
  { key: 'RESTRICTED_POLYGON', label: 'Draw Restricted Zone', icon: Pentagon },
  { key: 'ASSET_ZONE', label: 'Draw Protected Asset Box', icon: Shield },
];

const CLOSE_RADIUS_PX = 14;

function hexToRgba(hex, alpha) {
  const v = hex.replace('#', '');
  const n = parseInt(v.length === 3 ? v.replace(/(.)/g, '$1$1') : v, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

function drawLabel(ctx, text, x, y, bg) {
  ctx.font = '600 12px Inter, sans-serif';
  const w = ctx.measureText(text).width + 14;
  ctx.fillStyle = bg;
  ctx.beginPath();
  if (ctx.roundRect) ctx.roundRect(x, y - 18, w, 20, 10);
  else ctx.rect(x, y - 18, w, 20);
  ctx.fill();
  ctx.fillStyle = '#FFFFFF';
  ctx.fillText(text, x + 7, y - 4);
}

function drawArrow(ctx, from, to, color) {
  const ang = Math.atan2(to[1] - from[1], to[0] - from[0]);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(from[0], from[1]);
  ctx.lineTo(to[0], to[1]);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(to[0], to[1]);
  ctx.lineTo(to[0] - 12 * Math.cos(ang - 0.45), to[1] - 12 * Math.sin(ang - 0.45));
  ctx.lineTo(to[0] - 12 * Math.cos(ang + 0.45), to[1] - 12 * Math.sin(ang + 0.45));
  ctx.closePath();
  ctx.fill();
}

/**
 * Canvas overlay positioned exactly over the live MJPEG <img> (object-fit: contain).
 * All pointer math goes through `clientToNormalized` so letterbox bars never offset the drawing.
 */
export default function ZoneEditorOverlay({
  imgRef,
  mode = 'VIEW',
  zones = [],
  draft = EMPTY_DRAFT,
  onDraftChange,
  inSide = 'right',
  showSaved = true,
}) {
  const canvasRef = useRef(null);
  const [hoverPt, setHoverPt] = useState(null);
  const [dragStart, setDragStart] = useState(null);
  const [tick, setTick] = useState(0);
  const interactive = mode !== 'VIEW';

  // The live <img> if mounted, else the canvas itself as a 16:9 stand-in (stream stopped).
  const getRefEl = useCallback(() => {
    const img = imgRef?.current;
    if (img && img.isConnected) return img;
    const canvas = canvasRef.current;
    if (!canvas) return null;
    return {
      getBoundingClientRect: () => canvas.getBoundingClientRect(),
      naturalWidth: DEFAULT_NATURAL_W,
      naturalHeight: DEFAULT_NATURAL_H,
    };
  }, [imgRef]);

  const toNorm = useCallback(
    (e) => {
      const el = getRefEl();
      return el ? clientToNormalized(e, el) : null;
    },
    [getRefEl]
  );

  // Keep canvas resolution in sync with its box (and redraw when the feed's natural size becomes known).
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const resize = () => {
      const r = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.max(1, Math.round(r.width * dpr));
      canvas.height = Math.max(1, Math.round(r.height * dpr));
      setTick((t) => t + 1);
    };
    resize();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(resize) : null;
    ro?.observe(canvas);
    window.addEventListener('resize', resize);
    const img = imgRef?.current;
    img?.addEventListener?.('load', resize);
    return () => {
      ro?.disconnect();
      window.removeEventListener('resize', resize);
      img?.removeEventListener?.('load', resize);
    };
  }, [imgRef]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext?.('2d');
    const refEl = getRefEl();
    if (!ctx || !refEl) return;
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const P = (pt) => normalizedToCanvas(pt, refEl, canvas);

    const drawShape = (type, points, { closed = true, name = '', side = 'right', draftStyle = false }) => {
      const meta = ZONE_TYPE_META[type];
      if (!meta || points.length === 0) return;
      const pts = points.map(P);
      ctx.lineWidth = draftStyle ? 2.5 : 2;
      ctx.setLineDash(draftStyle ? [8, 6] : []);
      ctx.strokeStyle = meta.color;
      if (type === 'TRIPWIRE') {
        if (pts.length >= 2) {
          ctx.lineWidth = 3.5;
          ctx.beginPath();
          ctx.moveTo(pts[0][0], pts[0][1]);
          ctx.lineTo(pts[1][0], pts[1][1]);
          ctx.stroke();
          ctx.setLineDash([]);
          const mid = [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
          const nx = -(pts[1][1] - pts[0][1]);
          const ny = pts[1][0] - pts[0][0];
          const len = Math.hypot(nx, ny) || 1;
          const sgn = side === 'left' ? -1 : 1;
          const tip = [mid[0] + (sgn * nx * 44) / len, mid[1] + (sgn * ny * 44) / len];
          drawArrow(ctx, mid, tip, meta.accent);
          ctx.font = '700 12px Inter, sans-serif';
          ctx.fillStyle = meta.accent;
          ctx.fillText('ENTRY (IN)', tip[0] + 6, tip[1] + 4);
        }
        pts.forEach((p) => {
          ctx.fillStyle = meta.color;
          ctx.beginPath();
          ctx.arc(p[0], p[1], 6, 0, Math.PI * 2);
          ctx.fill();
        });
      } else {
        ctx.beginPath();
        pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
        if (closed) {
          ctx.closePath();
          ctx.fillStyle = hexToRgba(meta.color, type === 'ASSET_ZONE' ? 0.2 : 0.16);
          ctx.fill();
        }
        ctx.stroke();
        ctx.setLineDash([]);
        if (draftStyle) {
          pts.forEach((p, i) => {
            ctx.fillStyle = i === 0 && !closed && pts.length >= 3 ? '#FFFFFF' : meta.color;
            ctx.beginPath();
            ctx.arc(p[0], p[1], i === 0 && !closed ? 7 : 5, 0, Math.PI * 2);
            ctx.fill();
          });
        }
      }
      if (name && pts.length) {
        const top = pts.reduce((a, b) => (b[1] < a[1] ? b : a), pts[0]);
        drawLabel(ctx, name, top[0], top[1] - 6, hexToRgba(meta.color, 0.9));
      }
    };

    if (showSaved) {
      zones.forEach((z) =>
        drawShape(z.zone_type, z.points || [], {
          name:
            z.zone_type === 'TRIPWIRE'
              ? `GATE TRIPWIRE [ENTRY GUARD] ${z.name}`
              : z.zone_type === 'ASSET_ZONE'
                ? `Protected Asset Area: ${z.name}`
                : z.name,
          side: z.meta?.in_side || 'right',
        })
      );
    }

    if (interactive) {
      let pts = draft.points;
      let closed = draft.closed;
      if (mode === 'TRIPWIRE' && pts.length === 1 && hoverPt) pts = [pts[0], hoverPt];
      if (mode === 'RESTRICTED_POLYGON' && !closed && hoverPt && pts.length) pts = [...pts, hoverPt];
      if (mode === 'ASSET_ZONE') closed = true;
      drawShape(mode, pts, {
        closed,
        draftStyle: true,
        side: inSide,
        name: mode === 'ASSET_ZONE' && pts.length ? 'Protected Asset Area' : '',
      });
    }
  }, [zones, draft, mode, hoverPt, inSide, showSaved, interactive, getRefEl, tick]);

  const handlePointerDown = (e) => {
    if (!interactive || e.button === 2) return;
    const pt = toNorm(e);
    if (!pt) return;
    if (mode === 'ASSET_ZONE') {
      e.currentTarget.setPointerCapture?.(e.pointerId);
      setDragStart(pt);
      onDraftChange({ points: rectFromCorners(pt, pt), closed: true });
    }
  };

  const handlePointerMove = (e) => {
    if (!interactive) return;
    const pt = toNorm(e);
    if (!pt) return;
    if (mode === 'ASSET_ZONE' && dragStart) {
      onDraftChange({ points: rectFromCorners(dragStart, pt), closed: true });
      return;
    }
    setHoverPt(pt);
  };

  const handlePointerUp = (e) => {
    if (mode !== 'ASSET_ZONE' || !dragStart) return;
    const pt = toNorm(e) || dragStart;
    setDragStart(null);
    const rect = rectFromCorners(dragStart, pt);
    const tooSmall = Math.abs(rect[2][0] - rect[0][0]) < 0.01 || Math.abs(rect[2][1] - rect[0][1]) < 0.01;
    onDraftChange(tooSmall ? EMPTY_DRAFT : { points: rect, closed: true });
  };

  const handleClick = (e) => {
    if (!interactive || mode === 'ASSET_ZONE') return;
    const pt = toNorm(e);
    if (!pt) return;
    if (mode === 'TRIPWIRE') {
      onDraftChange({ points: draft.points.length >= 2 ? [pt] : [...draft.points, pt], closed: false });
      return;
    }
    // RESTRICTED_POLYGON
    if (draft.closed) {
      onDraftChange({ points: [pt], closed: false });
      return;
    }
    const pts = draft.points;
    const last = pts[pts.length - 1];
    if (last && Math.abs(last[0] - pt[0]) < 0.004 && Math.abs(last[1] - pt[1]) < 0.004) return; // dblclick echo
    if (pts.length >= 3 && canvasRef.current) {
      const refEl = getRefEl();
      const first = normalizedToCanvas(pts[0], refEl, canvasRef.current);
      const cur = normalizedToCanvas(pt, refEl, canvasRef.current);
      if (Math.hypot(first[0] - cur[0], first[1] - cur[1]) <= CLOSE_RADIUS_PX) {
        onDraftChange({ points: pts, closed: true });
        return;
      }
    }
    onDraftChange({ points: [...pts, pt], closed: false });
  };

  const handleDoubleClick = () => {
    if (mode === 'RESTRICTED_POLYGON' && draft.points.length >= 3) {
      onDraftChange({ points: draft.points, closed: true });
    }
  };

  return (
    <canvas
      ref={canvasRef}
      className={`zone-canvas-overlay ${interactive ? 'drawing' : ''}`}
      aria-label="Interactive zone drawing canvas"
      data-mode={mode}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerLeave={() => setHoverPt(null)}
      onClick={handleClick}
      onDoubleClick={handleDoubleClick}
    />
  );
}

const MODE_HINTS = {
  VIEW: 'Saved zones are enforced live by the detector. Pick a drawing tool to add one.',
  TRIPWIRE: 'Click two points across the gate/door. The cyan arrow marks the ENTRY (IN) side.',
  RESTRICTED_POLYGON: 'Click to add vertices; double-click or click the first vertex to close.',
  ASSET_ZONE: 'Click and drag a box around the protected items (laptop, bag, parcel, cash box).',
};

/** Toolbar rendered below the stream: mode selector, zone name, schedule, save/clear and the zone list. */
export function ZoneEditorToolbar({
  mode,
  onModeChange,
  draft,
  zoneName,
  onZoneNameChange,
  schedule,
  onScheduleChange,
  inSide,
  onFlipDirection,
  onSave,
  onClear,
  zones = [],
  onDeleteZone,
  busy = false,
  sourceKey,
  inherited = false,
  error = '',
}) {
  const canSave = isDraftComplete(mode, draft) && zoneName.trim().length > 0 && !busy;
  return (
    <div className="zone-toolbar" aria-label="Zone editor toolbar">
      <div className="zone-mode-row" role="toolbar" aria-label="Zone drawing mode">
        {DRAW_MODES.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            className={`zone-mode-btn ${mode === key ? 'active' : ''} mode-${key.toLowerCase()}`}
            aria-pressed={mode === key}
            onClick={() => onModeChange(key)}
          >
            <Icon size={14} />
            {label}
          </button>
        ))}
        <span className="zone-source-chip" title="Zones are stored per video source">
          {sourceKey}
          {inherited ? ' · using default zones' : ''}
        </span>
      </div>

      <p className="zone-hint">{MODE_HINTS[mode]}</p>

      {mode !== 'VIEW' && (
        <div className="zone-form-row">
          <label className="zone-field">
            <span>Zone name</span>
            <input
              type="text"
              className="field-control"
              value={zoneName}
              maxLength={120}
              placeholder={mode === 'TRIPWIRE' ? 'Front Gate' : mode === 'ASSET_ZONE' ? 'Cash Counter' : 'Server Rack Zone'}
              onChange={(e) => onZoneNameChange(e.target.value)}
            />
          </label>
          <label className="zone-field">
            <span>Schedule</span>
            <select className="field-control" value={schedule} onChange={(e) => onScheduleChange(e.target.value)}>
              <option value="ALWAYS">Always Active</option>
              <option value="AFTER_HOURS">After Hours 18:00–08:00</option>
            </select>
          </label>
          {mode === 'TRIPWIRE' && (
            <button type="button" className="btn btn-secondary" onClick={onFlipDirection}>
              <ArrowLeftRight size={14} /> Flip Entry Direction
              <span className="chip-subtle">{inSide === 'left' ? 'IN: left' : 'IN: right'}</span>
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={onClear} disabled={!draft.points.length}>
            <X size={14} /> Clear
          </button>
          <button type="button" className="btn btn-primary" onClick={onSave} disabled={!canSave}>
            <Save size={14} /> {busy ? 'Saving…' : 'Save Zone'}
          </button>
        </div>
      )}

      {inherited && mode !== 'VIEW' && (
        <p className="zone-hint subtle">
          This source has no zones yet — the default zones will be copied to it when you save.
        </p>
      )}
      {error && (
        <p className="zone-error" role="alert">
          {error}
        </p>
      )}

      {zones.length > 0 && (
        <ul className="zone-list" aria-label="Saved zones">
          {zones.map((z) => (
            <li key={z.id} className={`zone-list-item type-${z.zone_type.toLowerCase()}`}>
              <span className="zone-swatch" style={{ background: ZONE_TYPE_META[z.zone_type]?.color }} />
              <span className="zone-list-name">{z.name}</span>
              <span className="zone-list-meta">
                {ZONE_TYPE_META[z.zone_type]?.label || z.zone_type} ·{' '}
                {z.schedule_mode === 'ALWAYS' ? 'Always' : `${z.active_hours?.start}–${z.active_hours?.end}`}
              </span>
              <button
                type="button"
                className="icon-btn-sm"
                aria-label={`Delete zone ${z.name}`}
                title="Delete Zone"
                onClick={() => onDeleteZone(z)}
                disabled={busy}
              >
                <Trash2 size={13} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
