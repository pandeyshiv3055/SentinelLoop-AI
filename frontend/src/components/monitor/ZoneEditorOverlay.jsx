import { useCallback, useRef, useState } from 'react';
import { Check, RotateCcw, Trash2, Undo2, X } from 'lucide-react';

const DEFAULT_POLYGON = [
  [0.55, 0.25],
  [0.92, 0.25],
  [0.92, 0.85],
  [0.55, 0.85],
];

function clamp01(val) {
  return Math.max(0.01, Math.min(0.99, Number(val.toFixed(4))));
}

/**
 * Interactive Frigate-style polygon editor overlaid on the 16:9 camera viewport.
 * Coordinates are normalized [0..1, 0..1] to match POST /api/stream/start `restricted_zone`.
 */
export default function ZoneEditorOverlay({
  points,
  onChange,
  onApply,
  onCancel,
  defaultPoints,
}) {
  const svgRef = useRef(null);
  const [draggingIdx, setDraggingIdx] = useState(null);

  const getNormalizedPoint = useCallback((clientX, clientY) => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return [
      clamp01((clientX - rect.left) / rect.width),
      clamp01((clientY - rect.top) / rect.height),
    ];
  }, []);

  const handleSvgClick = (e) => {
    if (draggingIdx !== null) return;
    if (e.target.dataset?.vertexIdx != null) return;
    const pt = getNormalizedPoint(e.clientX, e.clientY);
    if (!pt) return;
    onChange([...points, pt]);
  };

  const handlePointerMove = (e) => {
    if (draggingIdx === null) return;
    const pt = getNormalizedPoint(e.clientX, e.clientY);
    if (!pt) return;
    onChange(points.map((p, idx) => (idx === draggingIdx ? pt : p)));
  };

  const handlePointerUp = () => {
    if (draggingIdx !== null) setDraggingIdx(null);
  };

  const polygonStr = points.map(([x, y]) => `${x * 100},${y * 100}`).join(' ');
  const canApply = points.length >= 3;

  return (
    <div
      className="zone-editor-layer"
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerLeave={handlePointerUp}
    >
      <svg
        ref={svgRef}
        className="zone-editor-svg"
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        onClick={handleSvgClick}
        aria-label="Restricted zone polygon canvas"
      >
        {points.length >= 2 && (
          <polygon
            points={polygonStr}
            className="zone-polygon-shape"
          />
        )}
        {points.map(([x, y], idx) => (
          <circle
            key={idx}
            data-vertex-idx={idx}
            cx={x * 100}
            cy={y * 100}
            r="1.9"
            className={`zone-vertex ${draggingIdx === idx ? 'dragging' : ''}`}
            onPointerDown={(e) => {
              e.stopPropagation();
              setDraggingIdx(idx);
            }}
          />
        ))}
      </svg>

      <div className="zone-editor-toolbar">
        <span className="zone-editor-hint">
          Click canvas to add points · Drag handles to reshape ({points.length} pts)
        </span>
        <div className="zone-editor-actions">
          <button
            type="button"
            className="zone-btn"
            onClick={() => onChange(points.slice(0, -1))}
            disabled={points.length === 0}
            title="Undo last point"
          >
            <Undo2 size={13} /> Undo
          </button>
          <button
            type="button"
            className="zone-btn"
            onClick={() =>
              onChange(
                Array.isArray(defaultPoints) && defaultPoints.length >= 3
                  ? defaultPoints
                  : DEFAULT_POLYGON
              )
            }
            title="Reset to default zone"
          >
            <RotateCcw size={13} /> Reset
          </button>
          <button
            type="button"
            className="zone-btn"
            onClick={() => onChange([])}
            disabled={points.length === 0}
            title="Clear all points"
          >
            <Trash2 size={13} /> Clear
          </button>
          <button type="button" className="zone-btn" onClick={onCancel}>
            <X size={13} /> Cancel
          </button>
          <button
            type="button"
            className="zone-btn zone-btn-apply"
            onClick={() => onApply(points)}
            disabled={!canApply}
            title={canApply ? 'Apply restricted zone to stream' : 'Add at least 3 points'}
          >
            <Check size={13} /> Apply Zone
          </button>
        </div>
      </div>
    </div>
  );
}
