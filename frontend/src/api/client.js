export const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000';
export const WS_URL = `${API_BASE.replace(/^http/, 'ws')}/ws/notifications`;
export const WS_FALLBACK_URL = WS_URL.replace('//localhost', '//127.0.0.1');

export function resolveMediaUrl(url) {
  if (!url) return '';
  if (url.startsWith('http://') || url.startsWith('https://')) return url;
  return `${API_BASE}${url}`;
}

export class ApiError extends Error {
  constructor(message, status, detail = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export async function apiRequest(path, options = {}) {
  const { method = 'GET', body, headers = {}, signal } = options;
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;

  const finalHeaders = { ...headers };
  if (body && !isFormData && !finalHeaders['Content-Type']) {
    finalHeaders['Content-Type'] = 'application/json';
  }

  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers: finalHeaders,
      body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
      signal,
    });
  } catch {
    throw new ApiError('Unable to reach the SentinelLoop server. Check that the backend is running.', 0);
  }

  let data = null;
  const contentType = res.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    try {
      data = await res.json();
    } catch {
      data = null;
    }
  }

  if (!res.ok) {
    const detail = data?.detail || `Request failed (${res.status})`;
    throw new ApiError(detail, res.status, data);
  }

  return data;
}

// --- Stream & Rules ---
export const getRules = () => apiRequest('/api/rules');
export const getStreamStatus = () => apiRequest('/api/stream/status');
export const startStream = ({ source, loiter_seconds, restricted_zone = null }) =>
  apiRequest('/api/stream/start', {
    method: 'POST',
    body: restricted_zone
      ? { source, loiter_seconds, restricted_zone }
      : { source, loiter_seconds },
  });
export const stopStream = () => apiRequest('/api/stream/stop', { method: 'POST' });
export const updateRuleToggles = (enabledRules) =>
  apiRequest('/api/rules/toggles', { method: 'PUT', body: { enabled_rules: enabledRules } });

// --- Camera zones (tripwires / restricted polygons / protected asset areas) ---
export const getZones = (sourceKey = 'default') =>
  apiRequest(`/api/zones?source_key=${encodeURIComponent(sourceKey)}`);
export const createZone = (zone) => apiRequest('/api/zones', { method: 'POST', body: zone });
export const updateZone = (zoneId, patch) =>
  apiRequest(`/api/zones/${zoneId}`, { method: 'PUT', body: patch });
export const deleteZone = (zoneId) => apiRequest(`/api/zones/${zoneId}`, { method: 'DELETE' });
export const uploadVideoFile = (file) => {
  const formData = new FormData();
  formData.append('file', file);
  return apiRequest('/api/stream/upload', { method: 'POST', body: formData });
};

// --- Alerts ---
export const getAlerts = (status = 'ALL') =>
  apiRequest(`/api/alerts?status=${encodeURIComponent(status)}`);
export const bulkDismissAlerts = ({ alert_ids = null, rule_type = null, manager_note } = {}) =>
  apiRequest('/api/alerts/bulk-dismiss', {
    method: 'POST',
    body: {
      ...(alert_ids ? { alert_ids } : {}),
      ...(rule_type ? { rule_type } : {}),
      ...(manager_note ? { manager_note } : {}),
    },
  });
export const reviewAlert = (alertId, { decision, manager_note }) =>
  apiRequest(`/api/alerts/${alertId}/review`, {
    method: 'POST',
    body: { decision, manager_note: manager_note || null },
  });

// --- AI Triage, Gateway & SOP RAG ---
export const getAlertTriage = (alertId) => apiRequest(`/api/ai/triage/${alertId}`);
export const rerunAlertTriage = (alertId) =>
  apiRequest(`/api/ai/triage/${alertId}/rerun`, { method: 'POST' });
export const getGatewayHealth = () => apiRequest('/api/ai/gateway/health');
export const searchSopKnowledge = (q, ruleType = 'RESTRICTED_ZONE_INTRUSION', k = 5) =>
  apiRequest(
    `/api/ai/rag/search?q=${encodeURIComponent(q)}&rule_type=${encodeURIComponent(ruleType)}&k=${k}`
  );
export const reindexSopKnowledge = () =>
  apiRequest('/api/ai/rag/reindex', { method: 'POST' });

// --- Copilot ---
export const sendCopilotMessage = (message, history = []) =>
  apiRequest('/api/copilot/chat', {
    method: 'POST',
    body: { message, history },
  });

// --- Governance & Audit ---
export const getAuditLineage = (alertId) => apiRequest(`/api/governance/audit/${alertId}`);
export const getGovernanceSummary = () => apiRequest('/api/governance/summary');
export const getRuleChanges = (status = '') =>
  apiRequest(
    status ? `/api/governance/rule-changes?status=${encodeURIComponent(status)}` : '/api/governance/rule-changes'
  );
export const createRuleChangeProposal = ({ field, new_value, reason = '', requested_by = 'manager-console' }) =>
  apiRequest('/api/governance/rule-changes', {
    method: 'POST',
    body: { field, new_value, reason, requested_by },
  });
export const decideRuleChange = (changeId, verb) =>
  apiRequest(`/api/governance/rule-changes/${changeId}/${verb}`, { method: 'POST' });

// --- Operations & Drift ---
export const getOpsTelemetry = () => apiRequest('/api/ops/telemetry');
export const getOpsDrift = () => apiRequest('/api/ops/drift');
export const createDriftProposals = () =>
  apiRequest('/api/ops/drift/propose', { method: 'POST' });

// --- Workflows / Playbooks ---
export const getPlaybooks = () => apiRequest('/api/workflows/playbooks');
export const getActivePlaybook = () => apiRequest('/api/workflows/active');
export const setActivePlaybook = (name) =>
  apiRequest('/api/workflows/active', { method: 'POST', body: { name } });
export const getWorkflowRuns = (alertId = null) =>
  apiRequest(alertId != null ? `/api/workflows/runs?alert_id=${alertId}` : '/api/workflows/runs');
export const dryRunWorkflow = (alertId) =>
  apiRequest(`/api/workflows/dry-run/${alertId}`, { method: 'POST' });
