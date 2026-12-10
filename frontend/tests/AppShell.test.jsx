import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../src/App';

const SAMPLE_ALERTS = [
  {
    id: 101,
    rule_type: 'RESTRICTED_ZONE_INTRUSION',
    severity: 'HIGH',
    camera_source: '0',
    tracker_id: 4,
    confidence: 0.92,
    summary: 'Person entered Restricted Zone A.',
    thumbnail_url: '/media/101.jpg',
    clip_url: null,
    status: 'PENDING',
    manager_note: null,
    created_at: '2026-12-09T06:00:00Z',
    reviewed_at: null,
  },
  {
    id: 102,
    rule_type: 'LOITERING_DETECTED',
    severity: 'MEDIUM',
    camera_source: '0',
    tracker_id: 9,
    confidence: 0.81,
    summary: 'Person loitering near loading bay.',
    thumbnail_url: '/media/102.jpg',
    clip_url: null,
    status: 'APPROVED',
    manager_note: 'Verified with guard.',
    created_at: '2026-12-09T05:45:00Z',
    reviewed_at: '2026-12-09T05:50:00Z',
  },
];

function mockBackendFetch() {
  return vi.fn().mockImplementation((url, opts = {}) => {
    const u = String(url);
    const json = (data, status = 200) =>
      Promise.resolve({
        ok: status >= 200 && status < 300,
        status,
        headers: { get: () => 'application/json' },
        json: async () => data,
      });

    if (u.includes('/api/alerts/bulk-dismiss')) return json({ dismissed: 1, alert_ids: [101] });
    if (u.includes('/api/zones')) {
      if ((opts.method || 'GET') === 'POST') return json({ id: 77, ...JSON.parse(opts.body) }, 201);
      return json([]);
    }
    if (u.includes('/api/rules/toggles')) {
      return json({ enabled_rules: JSON.parse(opts.body).enabled_rules });
    }
    if (u.includes('/api/alerts')) return json(SAMPLE_ALERTS);
    if (u.includes('/api/stream/status')) {
      return json({ running: false, source: '', fps: 0, active_tracks: 0, error: null });
    }
    if (u.includes('/api/rules')) {
      return json({
        loiter_seconds: 12,
        unattended_seconds: 8,
        unattended_distance_px: 180,
        zone_consecutive_frames: 5,
        cooldown_seconds: 20,
        restricted_zone: [],
        enabled_rules: {
          RESTRICTED_ZONE_INTRUSION: true,
          UNATTENDED_OBJECT: true,
          LOITERING_DETECTED: true,
          UNAUTHORIZED_GATE_ENTRY: true,
          WEAPON_DETECTED: true,
          THEFT_DETECTED: true,
          FIGHTING_DETECTED: true,
        },
      });
    }
    if (u.includes('/api/ai/triage/')) return json({}, 404);
    if (u.includes('/api/governance/audit/')) return json([]);
    if (u.includes('/api/workflows/runs')) return json([]);
    if (u.includes('/api/workflows/playbooks')) return json([]);
    if (u.includes('/api/workflows/active')) return json({ name: 'security_ops', dry_run: true });
    if (u.includes('/api/governance/rule-changes')) return json([]);
    if (u.includes('/api/ops/telemetry')) {
      return json({
        cost_today_usd: 0.12,
        cost_per_alert_usd: 0.01,
        calls_today: 12,
        fallback_rate: 0,
        latency_p50_ms: 210,
        latency_p95_ms: 480,
        degraded_rate: 0,
        queue_depth: 0,
        dropped_jobs: 0,
      });
    }
    if (u.includes('/api/governance/summary')) {
      return json({
        triage_count: 10,
        degraded_triage: 0,
        human_reviews: 5,
        ai_human_agreement_rate: 0.8,
        guardrail_overrides: 0,
        rule_changes_pending: 0,
      });
    }
    if (u.includes('/api/ops/drift')) return json({ groups: [] });
    if (u.includes('/api/ai/gateway/health')) return json({ face_blur: { enabled: true, detector_available: true } });
    return json({});
  });
}

describe('SentinelLoop AI App Shell', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    document.documentElement.removeAttribute('data-theme');
    vi.stubGlobal('fetch', mockBackendFetch());
    vi.stubGlobal(
      'WebSocket',
      class MockWS {
        static OPEN = 1;
        static CONNECTING = 0;
        readyState = 0;
        close() {}
      }
    );
  });

  it('renders SentinelLoop AI branding and toggles light/dark theme', async () => {
    render(<App />);
    expect(screen.getByText('SentinelLoop AI')).toBeInTheDocument();
    expect(document.documentElement.getAttribute('data-theme')).toBe('light');

    fireEvent.click(screen.getByRole('button', { name: /switch to dark theme/i }));
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    expect(localStorage.getItem('sentinelloop-theme')).toBe('dark');
  });

  it('navigates between Live Monitor, Incidents, Playbooks & Rules, and AI Operations', async () => {
    render(<App />);
    // Review Queue starts collapsed below the camera; expand it to see pending alerts
    fireEvent.click(screen.getByRole('button', { name: /review queue/i }));
    await waitFor(() => {
      expect(screen.getByText('Person entered Restricted Zone A.')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /incidents/i }));
    expect(screen.getByLabelText(/search incidents/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /playbooks & rules/i }));
    expect(
      await screen.findByRole('heading', { name: /post-incident automated workflows/i })
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /ai operations/i }));
    expect(
      await screen.findByRole('heading', { name: /sop knowledge base/i })
    ).toBeInTheDocument();
  });

  it('opens and closes the slide-over AI Copilot from the topbar', () => {
    render(<App />);
    expect(screen.queryByTestId('copilot-drawer')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /ai copilot/i }));
    expect(screen.getByTestId('copilot-drawer')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /close ai copilot/i }));
    expect(screen.queryByTestId('copilot-drawer')).not.toBeInTheDocument();
  });

  it('collapses and expands the sidebar when pressing the sidebar toggle button', () => {
    render(<App />);
    const sidebar = screen.getByRole('complementary', { name: /primary navigation/i });
    expect(sidebar).not.toHaveClass('collapsed');

    fireEvent.click(screen.getByRole('button', { name: /collapse sidebar/i }));
    expect(sidebar).toHaveClass('collapsed');
    expect(localStorage.getItem('sentinelloop-sidebar-collapsed')).toBe('true');

    fireEvent.click(screen.getByRole('button', { name: /expand sidebar/i }));
    expect(sidebar).not.toHaveClass('collapsed');
    expect(localStorage.getItem('sentinelloop-sidebar-collapsed')).toBe('false');
  });

  it('opens the interactive restricted zone editor with presets, toggles settings, and renders timeline', async () => {
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: /edit.*zone/i }));
    expect(screen.getByLabelText(/restricted zone polygon canvas/i)).toBeInTheDocument();

    // Quick preset works and Apply Zone closes editor
    fireEvent.click(screen.getByRole('button', { name: /center box/i }));
    fireEvent.click(screen.getByRole('button', { name: /apply zone/i }));
    expect(screen.queryByLabelText(/restricted zone polygon canvas/i)).not.toBeInTheDocument();

    // Camera settings panel collapses and expands
    fireEvent.click(screen.getByRole('button', { name: /hide camera settings/i }));
    expect(screen.queryByRole('complementary', { name: /camera settings/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /show camera settings/i }));
    expect(screen.getByRole('complementary', { name: /camera settings/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /incidents/i }));
    expect(await screen.findByLabelText(/incident activity timeline/i)).toBeInTheDocument();
  });

  it('toggles behavioral rules, switches zone draw modes, fetches zones per source and clears pending', async () => {
    render(<App />);
    // zones fetched for the default webcam source
    await waitFor(() => {
      expect(fetch.mock.calls.some(([u]) => String(u).includes('/api/zones?source_key=webcam%3A0'))).toBe(true);
    });

    // 7 live rule toggles
    const weapon = await screen.findByRole('switch', { name: /weapon\/sharp object detector/i });
    expect(screen.getAllByRole('switch')).toHaveLength(7);
    fireEvent.click(weapon);
    await waitFor(() => {
      const call = fetch.mock.calls.find(([u]) => String(u).includes('/api/rules/toggles'));
      expect(call).toBeTruthy();
      expect(JSON.parse(call[1].body)).toEqual({ enabled_rules: { WEAPON_DETECTED: false } });
    });

    // drawing modes + canvas overlay
    fireEvent.click(screen.getByRole('button', { name: /draw gate tripwire/i }));
    expect(screen.getByLabelText(/interactive zone drawing canvas/i)).toHaveAttribute('data-mode', 'TRIPWIRE');
    expect(screen.getByRole('button', { name: /flip entry direction/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /draw protected asset box/i }));
    expect(screen.getByLabelText(/interactive zone drawing canvas/i)).toHaveAttribute('data-mode', 'ASSET_ZONE');
    fireEvent.click(screen.getByRole('button', { name: /view only/i }));
    expect(screen.queryByLabelText(/interactive zone drawing canvas/i)).not.toBeInTheDocument();

    // switching to an RTSP source re-fetches zones for that source key
    fireEvent.click(screen.getByRole('tab', { name: /rtsp/i }));
    await waitFor(() => {
      expect(
        fetch.mock.calls.some(([u]) => String(u).includes(`/api/zones?source_key=${encodeURIComponent('rtsp://127.0.0.1:8554/live')}`))
      ).toBe(true);
    });

    // bulk noise cleanup with confirmation
    fireEvent.click(await screen.findByRole('button', { name: /clear pending/i }));
    fireEvent.click(screen.getByRole('button', { name: /^confirm$/i }));
    await waitFor(() => {
      expect(fetch.mock.calls.some(([u, o]) => String(u).includes('/api/alerts/bulk-dismiss') && o?.method === 'POST')).toBe(true);
    });
  });

  it('supports Command Palette (Ctrl+K), Alert Snooze, Grid/Split toggle, Bulk selection, and Ask Copilot context', async () => {
    render(<App />);
    // Guided setup checklist renders when standby
    expect(screen.getByLabelText(/quick start checklist/i)).toBeInTheDocument();

    // Command Palette opens with Ctrl+K and navigates to Incidents
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(screen.getByRole('dialog', { name: /command palette/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('option', { name: /go to incidents & timeline/i }));
    expect(screen.queryByRole('dialog', { name: /command palette/i })).not.toBeInTheDocument();

    // Snooze popover activates 15m snooze
    fireEvent.click(screen.getByRole('button', { name: /alert sound and snooze options/i }));
    fireEvent.click(screen.getByRole('button', { name: /snooze for 15 minutes/i }));
    expect(screen.getByText('15m')).toBeInTheDocument();

    // Shift summary strip + Grid/Split toggle + Bulk selection + Ask Copilot context
    expect(screen.getByLabelText(/shift summary metrics/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /grid view/i }));
    expect(screen.getByLabelText(/incidents thumbnail grid/i)).toBeInTheDocument();

    fireEvent.click(await screen.findByLabelText(/select alert #101/i));
    expect(screen.getByRole('region', { name: /bulk incident actions/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /split view/i }));
    fireEvent.click(screen.getByRole('button', { name: /ask copilot/i }));
    expect(screen.getByText(/focused incident/i)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /ask about alert #101/i })).toBeInTheDocument();
  });
});
