import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AiTriagePanel from '../src/components/AiTriagePanel';

const TRIAGE = {
  alert_id: 7,
  risk_level: 'HIGH',
  risk_score: 0.9,
  recommendation: 'ESCALATE',
  rationale: 'Unbadged person in restricted zone.',
  drafted_manager_note: 'Verified intrusion on snapshot.',
  scene_description: 'A person near the door.',
  sop_citations: [{ doc_id: 'SOP-ZONE-01', section: '1.2', snippet: 'Immediate dispatch', score: 0.8 }],
  degraded: false,
  requires_human: true,
};

describe('AiTriagePanel', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders nothing while no triage exists (404)', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, json: async () => ({}) });
    vi.stubGlobal('fetch', fetchMock);
    const { container } = render(<AiTriagePanel alertId={7} apiBase="http://api" onUseNote={() => {}} />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('http://api/api/ai/triage/7'));
    expect(container).toBeEmptyDOMElement();
  });

  it('shows thinking state while waiting when showThinking is enabled', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, json: async () => ({}) });
    vi.stubGlobal('fetch', fetchMock);
    render(<AiTriagePanel alertId={7} apiBase="http://api" showThinking onUseNote={() => {}} />);
    expect(screen.getByTestId('ai-triage-thinking')).toBeInTheDocument();
    expect(screen.getByText(/thinking/i)).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('http://api/api/ai/triage/7'));
    expect(screen.getByTestId('ai-triage-thinking')).toBeInTheDocument();
  });

  it('shows risk, recommendation, citations and the AI disclaimer from props', () => {
    vi.stubGlobal('fetch', vi.fn());
    render(<AiTriagePanel alertId={7} triage={TRIAGE} apiBase="http://api" onUseNote={() => {}} />);
    expect(screen.getByText('HIGH risk')).toBeInTheDocument();
    expect(screen.getByText('Escalate immediately')).toBeInTheDocument();
    expect(screen.getByText(/SOP-ZONE-01 §1.2/)).toBeInTheDocument();
    expect(screen.getByText(/verify before acting/i)).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('loads triage lazily from the API when not provided', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => TRIAGE }));
    render(<AiTriagePanel alertId={7} apiBase="http://api" onUseNote={() => {}} />);
    expect(await screen.findByTestId('ai-triage-panel')).toBeInTheDocument();
  });

  it('flags degraded advice', () => {
    render(
      <AiTriagePanel alertId={7} triage={{ ...TRIAGE, degraded: true }} apiBase="http://api" onUseNote={() => {}} />
    );
    expect(screen.getByText(/degraded/i)).toBeInTheDocument();
  });

  it('"Use AI note" only fills the note (never decides)', () => {
    const onUseNote = vi.fn();
    render(<AiTriagePanel alertId={7} triage={TRIAGE} apiBase="http://api" onUseNote={onUseNote} />);
    fireEvent.click(screen.getByRole('button', { name: /use ai note/i }));
    expect(onUseNote).toHaveBeenCalledWith('Verified intrusion on snapshot.');
    expect(screen.queryByRole('button', { name: /approve|disapprove/i })).not.toBeInTheDocument();
  });

  it('hides the note button once the alert is no longer pending', () => {
    render(<AiTriagePanel alertId={7} triage={TRIAGE} apiBase="http://api" onUseNote={() => {}} disabled />);
    expect(screen.queryByRole('button', { name: /use ai note/i })).not.toBeInTheDocument();
  });

  it('shows the behavioral intent pill and the 1 -> 5 temporal progression', () => {
    render(
      <AiTriagePanel
        alertId={7}
        triage={{
          ...TRIAGE,
          behavioral_intent: 'weapon_or_sharp_object_held',
          temporal_progression: 'Subject draws a knife between frames 2 and 4.',
          vision_frames: 5,
        }}
        apiBase="http://api"
        onUseNote={() => {}}
      />
    );
    expect(screen.getByTestId('behavioral-intent-pill')).toHaveTextContent('Weapon / Sharp Object Held');
    expect(screen.getByTestId('behavioral-intent-pill')).toHaveClass('tone-threat');
    expect(screen.getByTestId('temporal-progression')).toHaveTextContent(/frames 1 → 5/i);
    expect(screen.getByText(/5-frame sequence/i)).toBeInTheDocument();
  });

  it('renders benign intent in a non-threat tone and omits pills for legacy triage', () => {
    const { rerender } = render(
      <AiTriagePanel
        alertId={7}
        triage={{ ...TRIAGE, behavioral_intent: 'benign_normal_activity' }}
        apiBase="http://api"
        onUseNote={() => {}}
      />
    );
    expect(screen.getByTestId('behavioral-intent-pill')).toHaveClass('tone-benign');
    rerender(<AiTriagePanel alertId={7} triage={TRIAGE} apiBase="http://api" onUseNote={() => {}} />);
    expect(screen.queryByTestId('behavioral-intent-pill')).not.toBeInTheDocument();
  });
});
