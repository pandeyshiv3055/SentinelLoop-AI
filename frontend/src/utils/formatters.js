export const RULE_LABELS = {
  RESTRICTED_ZONE_INTRUSION: 'Restricted zone entry',
  LOITERING_DETECTED: 'Loitering detected',
  UNATTENDED_OBJECT: 'Unattended bag',
};

export const RULE_FIELD_LABELS = {
  loiter_seconds: { label: 'Loitering threshold', unit: 'sec', min: 1, max: 600, step: 1 },
  unattended_seconds: { label: 'Unattended bag threshold', unit: 'sec', min: 1, max: 600, step: 1 },
  unattended_distance_px: { label: 'Unattended bag distance', unit: 'px', min: 30, max: 1000, step: 10 },
  zone_consecutive_frames: { label: 'Zone entry confirmation', unit: 'frames', min: 1, max: 120, step: 1 },
  cooldown_seconds: { label: 'Alert cooldown', unit: 'sec', min: 1, max: 600, step: 1 },
};

export function formatRuleLabel(ruleType) {
  return RULE_LABELS[ruleType] || ruleType || 'Unknown rule';
}

export function formatTimestamp(isoString) {
  if (!isoString) return '';
  try {
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) return isoString;
    return `${dt.toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })}, ${dt.toLocaleDateString([], { month: 'short', day: 'numeric' })}`;
  } catch {
    return isoString;
  }
}

export function formatRelativeTime(isoString) {
  if (!isoString) return '';
  try {
    const diffSec = Math.floor((Date.now() - new Date(isoString).getTime()) / 1000);
    if (Number.isNaN(diffSec) || diffSec < 0) return formatTimestamp(isoString);
    if (diffSec < 60) return `${diffSec}s ago`;
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    return `${Math.floor(diffHr / 24)}d ago`;
  } catch {
    return isoString;
  }
}

export function formatCameraSource(source) {
  if (!source) return 'Unknown camera';
  if (source === '0') return 'Primary camera';
  if (source === '1') return 'Secondary camera';
  if (source === '2') return 'Camera 3';
  if (source.startsWith('rtsp://')) return 'RTSP stream';
  const parts = source.split(/[\\/]/);
  return parts[parts.length - 1] || source;
}

export function formatCurrency(amount) {
  const num = Number(amount || 0);
  if (num === 0) return '$0.00';
  if (num < 0.01) return `$${num.toFixed(4)}`;
  return `$${num.toFixed(2)}`;
}
