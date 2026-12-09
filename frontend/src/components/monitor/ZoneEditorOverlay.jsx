import { useCallback, useRef, useState } from 'react';

const VB_W = 1600;
const VB_H = 900;

function clamp01(val) {
  return Math.max(0.01, Math.min(0.99, Number(val.toFixed(4))));
}

/**
 * Pixel-accurate 16:9 interactive Restricted Zone polygon editor.
 * - True circular handles (1600x900 viewBox matches 16:9 container — zero oval stretching).
 * - Drag corner handles to reshape; drag polygon body to move whole zone.
 * - Click edge midpoint "+" handles to insert a new vertex.
 * - Right-click or double-click a corner handle to remove it (keeps min 3 points).
 * - When < 3 points (after Clear), click anywhere on the canvas to place points.
 * - Zero overlapping toolbars inside the video: all buttons live in the Camera Settings panel.
 */
export default function ZoneEditorOverlay({
  points,
  onChange,
  showGrid = false,
}) {
  const svgRef = useRef(null);
  const [dragState, setDragState] = useState(null); // { type: 'vertex', idx } | { type: 'poly', startPt, originPoints }
  const [hoveredIdx, setHoveredIdx] = useState(null);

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

  const handleCanvasClick = (e) => {
    if (dragState) return;
    if (e.target.dataset?.handleType) return;
    // Allow free point placement when user cleared the zone (< 3 points)
    if (points.length < 3) {
      const pt = getNormalizedPoint(e.clientX, e.clientY);
      if (pt) onChange([...points, pt]);
    }
  };

  const handlePointerMove = (e) => {
    if (!dragState) return;
    const pt = getNormalizedPoint(e.clientX, e.clientY);
    if (!pt) return;

    if (dragState.type === 'vertex') {
      onChange(points.map((p, idx) => (idx === dragState.idx ? pt : p)));
    } else if (dragState.type === 'poly') {
      const rawDx = pt[0] - dragState.startPt[0];
      const rawDy = pt[1] - dragState.startPt[1];
      const xs = dragState.originPoints.map((p) => p[0]);
      const ys = dragState.originPoints.map((p) => p[1]);
      const minDx = 0.01 - Math.min(...xs);
      const maxDx = 0.99 - Math.max(...xs);
      const minDy = 0.01 - Math.min(...ys);
      const maxDy = 0.99 - Math.max(...ys);
      const dx = Math.max(minDx, Math.min(maxDx, rawDx));
      const dy = Math.max(minDy, Math.min(maxDy, rawDy));
      onChange(
        dragState.originPoints.map(([x, y]) => [clamp01(x + dx), clamp01(y + dy)])
      );
    }
  };

  const handlePointerUp = () => {
    if (dragState) setDragState(null);
  };

  const insertMidpoint = (edgeIndex, midPt) => {
    const next = [...points];
    next.splice(edgeIndex + 1, 0, midPt);
    onChange(next);
  };

  const removeVertex = (idx) => {
    if (points.length <= 3) return;
    onChange(points.filter((_, i) => i !== idx));
  };

  const polygonStr = points.map(([x, y]) => `${x * VB_W},${y * VB_H}`).join(' ');

  const midpoints =
    points.length >= 3
      ? points.map((pt, i) => {
          const next = points[(i + 1) % points.length];
          return {
            edgeIndex: i,
            pt: [clamp01((pt[0] + next[0]) / 2), clamp01((pt[1] + next[1]) / 2)],
          };
        })
      : [];

  // Centroid for the subtle "Restricted Zone" label
  const centroid =
    points.length >= 3
      ? [
          (points.reduce((acc, p) => acc + p[0], 0) / points.length) * VB_W,
          (points.reduce((acc, p) => acc + p[1], 0) / points.length) * VB_H,
        ]
      : null;

  return (
    <div
      className="zone-editor-layer"
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerLeave={handlePointerUp}
    >
      <svg
        ref={svgRef}
        className={`zone-editor-svg ${points.length < 3 ? 'placing' : ''}`}
        viewBox={`0 0 ${VB_W} ${VB_H}`}
        preserveAspectRatio="xMidYMid meet"
        onClick={handleCanvasClick}
        aria-label="Restricted zone polygon canvas"
      >
        <defs>
          <pattern
            id="zone-align-grid"
            width="100"
            height="100"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M 100 0 L 0 0 0 100"
              fill="none"
              stroke="rgba(148, 163, 184, 0.14)"
              strokeWidth="1.2"
            />
          </pattern>
        </defs>

        {showGrid && (
          <rect x="0" y="0" width={VB_W} height={VB_H} fill="url(#zone-align-grid)" />
        )}

        {/* Polygon fill & draggable body */}
        {points.length >= 3 && (
          <polygon
            data-handle-type="poly"
            points={polygonStr}
            className={`zone-polygon-shape ${dragState?.type === 'poly' ? 'moving' : ''}`}
            onPointerDown={(e) => {
              e.stopPropagation();
              const startPt = getNormalizedPoint(e.clientX, e.clientY);
              if (startPt) {
                setDragState({ type: 'poly', startPt, originPoints: points });
              }
            }}
          />
        )}

        {/* Open polyline preview when placing first 2 points */}
        {points.length === 2 && (
          <line
            x1={points[0][0] * VB_W}
            y1={points[0][1] * VB_H}
            x2={points[1][0] * VB_W}
            y2={points[1][1] * VB_H}
            className="zone-preview-line"
          />
        )}

        {/* Zone label at centroid */}
        {centroid && (
          <g className="zone-centroid-label" pointerEvents="none">
            <rect
              x={centroid[0] - 110}
              y={centroid[1] - 20}
              width="220"
              height="40"
              rx="20"
              fill="rgba(15, 23, 42, 0.78)"
              stroke="rgba(239, 68, 68, 0.6)"
              strokeWidth="1.5"
            />
            <text
              x={centroid[0]}
              y={centroid[1] + 6}
              textAnchor="middle"
              fill="#F8FAFC"
              fontSize="20"
              fontWeight="600"
              fontFamily="Inter, sans-serif"
            >
              Restricted Zone
            </text>
          </g>
        )}

        {/* Edge midpoint "+" handles to insert vertices */}
        {midpoints.map(({ edgeIndex, pt }) => (
          <g
            key={`mid-${edgeIndex}`}
            data-handle-type="midpoint"
            className="zone-midpoint-group"
            transform={`translate(${pt[0] * VB_W}, ${pt[1] * VB_H})`}
            onClick={(e) => {
              e.stopPropagation();
              insertMidpoint(edgeIndex, pt);
            }}
          >
            <circle data-handle-type="midpoint" r="14" className="zone-midpoint-circle" />
            <line data-handle-type="midpoint" x1="-5.5" y1="0" x2="5.5" y2="0" className="zone-midpoint-plus" />
            <line data-handle-type="midpoint" x1="0" y1="-5.5" x2="0" y2="5.5" className="zone-midpoint-plus" />
          </g>
        ))}

        {/* Corner vertex handles — true circles */}
        {points.map(([x, y], idx) => {
          const isDragging = dragState?.type === 'vertex' && dragState.idx === idx;
          const isHovered = hoveredIdx === idx;
          return (
            <g
              key={`v-${idx}`}
              data-handle-type="vertex"
              transform={`translate(${x * VB_W}, ${y * VB_H})`}
              onPointerEnter={() => setHoveredIdx(idx)}
              onPointerLeave={() => setHoveredIdx((curr) => (curr === idx ? null : curr))}
              onPointerDown={(e) => {
                if (e.button === 2) return;
                e.stopPropagation();
                setDragState({ type: 'vertex', idx });
              }}
              onDoubleClick={(e) => {
                e.stopPropagation();
                removeVertex(idx);
              }}
              onContextMenu={(e) => {
                e.preventDefault();
                e.stopPropagation();
                removeVertex(idx);
              }}
            >
              {/* Invisible generous hit target */}
              <circle data-handle-type="vertex" r="28" fill="transparent" className="zone-vertex-hit" />
              <circle
                data-handle-type="vertex"
                r={isDragging || isHovered ? 16 : 13}
                className={`zone-vertex ${isDragging ? 'dragging' : ''}`}
              />
              <circle
                data-handle-type="vertex"
                r="4.5"
                fill={isDragging ? '#FFFFFF' : '#EF4444'}
                pointerEvents="none"
              />
            </g>
          );
        })}
      </svg>

      {points.length < 3 && (
        <div className="zone-empty-pill" pointerEvents="none">
          Click on the frame to place {3 - points.length} more corner
          {3 - points.length === 1 ? '' : 's'} — or choose a preset in Camera Settings
        </div>
      )}
    </div>
  );
}
