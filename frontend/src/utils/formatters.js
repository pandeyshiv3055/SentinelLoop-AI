export const RULE_LABELS = {
  RESTRICTED_ZONE_INTRUSION: 'Restricted zone entry',
  LOITERING_DETECTED: 'Loitering detected',
  UNATTENDED_OBJECT: 'Unattended bag',
  UNAUTHORIZED_GATE_ENTRY: 'Unauthorized gate entry',
  WEAPON_DETECTED: 'Weapon / sharp object',
  THEFT_DETECTED: 'Theft / asset removal',
  FIGHTING_DETECTED: 'Fighting / assault',
};

// Order + short labels used by the live rule toggles
export const RULE_TOGGLES = [
  { key: 'UNAUTHORIZED_GATE_ENTRY', label: 'Gate Entry', severity: 'high' },
  { key: 'WEAPON_DETECTED', label: 'Weapon/Sharp Object', severity: 'high' },
  { key: 'THEFT_DETECTED', label: 'Theft/Asset Removal', severity: 'high' },
  { key: 'FIGHTING_DETECTED', label: 'Fighting/Assault', severity: 'high' },
  { key: 'RESTRICTED_ZONE_INTRUSION', label: 'Restricted Zone', severity: 'high' },
  { key: 'UNATTENDED_OBJECT', label: 'Unattended Object', severity: 'high' },
  { key: 'LOITERING_DETECTED', label: 'Loitering', severity: 'medium' },
];

export const BEHAVIORAL_INTENT_LABELS = {
  authorized_entry: { label: 'Authorized Entry', tone: 'benign' },
  unauthorized_or_forced_entry: { label: 'Unauthorized Gate Entry', tone: 'threat' },
  weapon_or_sharp_object_held: { label: 'Weapon / Sharp Object Held', tone: 'threat' },
  theft_or_unauthorized_removal: { label: 'Theft / Unauthorized Removal', tone: 'threat' },
  physical_fighting_or_assault: { label: 'Physical Fighting', tone: 'threat' },
  suspicious_loitering_or_unattended_bag: { label: 'Suspicious Loitering / Bag', tone: 'caution' },
  benign_normal_activity: { label: 'Benign Normal Activity', tone: 'benign' },
};

export function formatBehavioralIntent(intent) {
  if (!intent) return null;
  return BEHAVIORAL_INTENT_LABELS[intent] || { label: String(intent).replace(/_/g, ' '), tone: 'caution' };
}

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
