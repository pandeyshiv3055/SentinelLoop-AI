/**
 * Letterbox-safe coordinate helpers for drawing zones over the live MJPEG <img>.
 *
 * The live feed uses `object-fit: contain`, so the rendered picture can be smaller than the <img> element
 * box (black bars). All conversions first compute the actually-rendered image rectangle.
 */

export const DEFAULT_NATURAL_W = 1280;
export const DEFAULT_NATURAL_H = 720;
export const EMPTY_DRAFT = { points: [], closed: false };

/** Rendered image rectangle (client coordinates) inside an object-fit: contain element. */
export function renderedImageRect(imgEl) {
  const rect = imgEl.getBoundingClientRect();
  const natW = imgEl.naturalWidth || DEFAULT_NATURAL_W;
  const natH = imgEl.naturalHeight || DEFAULT_NATURAL_H;
  const scale = Math.min(rect.width / natW, rect.height / natH) || 0;
  const renderedW = natW * scale;
  const renderedH = natH * scale;
  return {
    left: rect.left + (rect.width - renderedW) / 2,
    top: rect.top + (rect.height - renderedH) / 2,
    width: renderedW,
    height: renderedH,
  };
}

/** Pointer event -> normalized [x, y] in [0, 1] of the *video frame* (not the element box). */
export function clientToNormalized(e, imgEl) {
  const rect = imgEl.getBoundingClientRect();
  const natW = imgEl.naturalWidth || DEFAULT_NATURAL_W;
  const natH = imgEl.naturalHeight || DEFAULT_NATURAL_H;
  const scale = Math.min(rect.width / natW, rect.height / natH);
  const renderedW = natW * scale;
  const renderedH = natH * scale;
  const offsetX = (rect.width - renderedW) / 2;
  const offsetY = (rect.height - renderedH) / 2;
  const x = Math.min(1, Math.max(0, (e.clientX - rect.left - offsetX) / renderedW));
  const y = Math.min(1, Math.max(0, (e.clientY - rect.top - offsetY) / renderedH));
  return [Number(x.toFixed(4)), Number(y.toFixed(4))];
}

/** Normalized point -> canvas pixel coordinates (canvas covers the same box as the <img>). */
export function normalizedToCanvas(pt, imgEl, canvasEl) {
  const r = renderedImageRect(imgEl);
  const c = canvasEl.getBoundingClientRect();
  return [r.left - c.left + pt[0] * r.width, r.top - c.top + pt[1] * r.height];
}

/** Unit normal of P1->P2 pointing to the protected ENTRY side ("right" = n = (-dy, dx) in y-down space). */
export function tripwireNormal(p1, p2, inSide = 'right') {
  const nx = -(p2[1] - p1[1]);
  const ny = p2[0] - p1[0];
  const len = Math.hypot(nx, ny) || 1;
  const sgn = inSide === 'left' ? -1 : 1;
  return [(sgn * nx) / len, (sgn * ny) / len];
}

/** Axis-aligned rectangle (4 points, clockwise) from two opposite corners. */
export function rectFromCorners(a, b) {
  const x1 = Math.min(a[0], b[0]);
  const x2 = Math.max(a[0], b[0]);
  const y1 = Math.min(a[1], b[1]);
  const y2 = Math.max(a[1], b[1]);
  return [
    [x1, y1],
    [x2, y1],
    [x2, y2],
    [x1, y2],
  ];
}

/** Zone key for a video source; must match backend/zones.py::source_key_for. */
export function sourceKeyFor({ sourceTab, webcamIndex, uploadedName, rtspUrl }) {
  if (sourceTab === 'webcam') return `webcam:${parseInt(webcamIndex || '0', 10) || 0}`;
  if (sourceTab === 'upload') {
    if (!uploadedName) return 'default';
    const base = String(uploadedName).split(/[\\/]/).pop().replace(/^\d{9,}_/, '');
    return `file:${base}`;
  }
  const url = String(rtspUrl || '').trim();
  return url || 'default';
}

export const ZONE_TYPE_META = {
  TRIPWIRE: { label: 'Gate Tripwire', color: '#F59E0B', accent: '#22D3EE', minPoints: 2 },
  RESTRICTED_POLYGON: { label: 'Restricted Zone', color: '#EF4444', accent: '#FCA5A5', minPoints: 3 },
  ASSET_ZONE: { label: 'Protected Asset Area', color: '#10B981', accent: '#6EE7B7', minPoints: 3 },
};

export function isDraftComplete(mode, draft) {
  if (!draft) return false;
  if (mode === 'TRIPWIRE') return draft.points.length >= 2;
  if (mode === 'RESTRICTED_POLYGON') return draft.closed && draft.points.length >= 3;
  if (mode === 'ASSET_ZONE') return draft.points.length >= 4;
  return false;
}
