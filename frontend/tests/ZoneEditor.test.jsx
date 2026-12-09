import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ZoneEditorToolbar } from '../src/components/ZoneEditorOverlay';
import {
  EMPTY_DRAFT,
  clientToNormalized,
  isDraftComplete,
  rectFromCorners,
  sourceKeyFor,
  tripwireNormal,
} from '../src/utils/zoneGeometry';

function fakeImg({ left = 0, top = 0, width, height, naturalWidth, naturalHeight }) {
  return {
    naturalWidth,
    naturalHeight,
    getBoundingClientRect: () => ({ left, top, width, height, right: left + width, bottom: top + height }),
  };
}

describe('letterbox-safe clientToNormalized', () => {
  it('maps exactly when the element matches the video aspect ratio', () => {
    const img = fakeImg({ left: 10, top: 20, width: 1280, height: 720, naturalWidth: 1280, naturalHeight: 720 });
    expect(clientToNormalized({ clientX: 10 + 640, clientY: 20 + 360 }, img)).toEqual([0.5, 0.5]);
  });

  it('compensates for horizontal black bars (pillarbox) of an object-fit: contain feed', () => {
    // 4:3 video inside a 16:9 box -> rendered 960x720 with 160px bars on each side
    const img = fakeImg({ width: 1280, height: 720, naturalWidth: 640, naturalHeight: 480 });
    expect(clientToNormalized({ clientX: 160, clientY: 0 }, img)).toEqual([0, 0]);
    expect(clientToNormalized({ clientX: 160 + 480, clientY: 360 }, img)).toEqual([0.5, 0.5]);
    expect(clientToNormalized({ clientX: 1120, clientY: 720 }, img)).toEqual([1, 1]);
    // clicks on the black bar clamp to the frame edge instead of producing negative coordinates
    expect(clientToNormalized({ clientX: 40, clientY: 100 }, img)[0]).toBe(0);
  });

  it('compensates for vertical black bars (letterbox) and rounds to 4 decimals', () => {
    // 21:9-ish video in a 16:9 box -> rendered 1280x548.57 with ~85.7px bars top/bottom
    const img = fakeImg({ width: 1280, height: 720, naturalWidth: 2100, naturalHeight: 900 });
    const [x, y] = clientToNormalized({ clientX: 320, clientY: 360 }, img);
    expect(x).toBe(0.25);
    expect(y).toBe(0.5);
  });
});

describe('zone helpers', () => {
  it('derives source keys that match the backend', () => {
    expect(sourceKeyFor({ sourceTab: 'webcam', webcamIndex: '1' })).toBe('webcam:1');
    expect(sourceKeyFor({ sourceTab: 'upload', uploadedName: 'lobby.mp4' })).toBe('file:lobby.mp4');
    expect(sourceKeyFor({ sourceTab: 'upload', uploadedName: '1733700000_lobby.mp4' })).toBe('file:lobby.mp4');
    expect(sourceKeyFor({ sourceTab: 'upload', uploadedName: '' })).toBe('default');
    expect(sourceKeyFor({ sourceTab: 'rtsp', rtspUrl: ' rtsp://cam/1 ' })).toBe('rtsp://cam/1');
  });

  it('computes the entry-side normal and flips it', () => {
    const [nx, ny] = tripwireNormal([0, 0.5], [1, 0.5], 'right');
    expect(nx).toBeCloseTo(0);
    expect(ny).toBeCloseTo(1); // y-down: right of a left->right line points down
    expect(tripwireNormal([0, 0.5], [1, 0.5], 'left')[1]).toBeCloseTo(-1);
  });

  it('builds rectangles and validates drafts per mode', () => {
    expect(rectFromCorners([0.6, 0.7], [0.2, 0.3])).toEqual([
      [0.2, 0.3],
      [0.6, 0.3],
      [0.6, 0.7],
      [0.2, 0.7],
    ]);
    expect(isDraftComplete('TRIPWIRE', { points: [[0, 0], [1, 1]], closed: false })).toBe(true);
    expect(isDraftComplete('RESTRICTED_POLYGON', { points: [[0, 0], [1, 0], [1, 1]], closed: false })).toBe(false);
    expect(isDraftComplete('RESTRICTED_POLYGON', { points: [[0, 0], [1, 0], [1, 1]], closed: true })).toBe(true);
    expect(isDraftComplete('ASSET_ZONE', EMPTY_DRAFT)).toBe(false);
  });
});

describe('ZoneEditorToolbar', () => {
  const baseProps = {
    mode: 'TRIPWIRE',
    onModeChange: vi.fn(),
    draft: { points: [[0.2, 0.5], [0.8, 0.5]], closed: false },
    zoneName: 'Front Gate',
    onZoneNameChange: vi.fn(),
    schedule: 'ALWAYS',
    onScheduleChange: vi.fn(),
    inSide: 'right',
    onFlipDirection: vi.fn(),
    onSave: vi.fn(),
    onClear: vi.fn(),
    zones: [],
    onDeleteZone: vi.fn(),
    sourceKey: 'webcam:0',
  };

  it('offers all four modes and enables Save only for a complete, named draft', () => {
    const { rerender } = render(<ZoneEditorToolbar {...baseProps} />);
    for (const label of ['View Only', 'Draw Gate Tripwire', 'Draw Restricted Zone', 'Draw Protected Asset Box']) {
      expect(screen.getByRole('button', { name: new RegExp(label, 'i') })).toBeInTheDocument();
    }
    const save = screen.getByRole('button', { name: /save zone/i });
    expect(save).toBeEnabled();
    fireEvent.click(save);
    expect(baseProps.onSave).toHaveBeenCalled();

    rerender(<ZoneEditorToolbar {...baseProps} zoneName="  " />);
    expect(screen.getByRole('button', { name: /save zone/i })).toBeDisabled();
  });

  it('flips the tripwire entry direction and switches schedule', () => {
    render(<ZoneEditorToolbar {...baseProps} />);
    fireEvent.click(screen.getByRole('button', { name: /flip entry direction/i }));
    expect(baseProps.onFlipDirection).toHaveBeenCalled();
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'AFTER_HOURS' } });
    expect(baseProps.onScheduleChange).toHaveBeenCalledWith('AFTER_HOURS');
  });

  it('lists saved zones with delete buttons', () => {
    const zone = {
      id: 9,
      name: 'Cash Counter',
      zone_type: 'ASSET_ZONE',
      points: [],
      schedule_mode: 'AFTER_HOURS',
      active_hours: { start: '18:00', end: '08:00' },
    };
    render(<ZoneEditorToolbar {...baseProps} mode="VIEW" zones={[zone]} />);
    expect(screen.getByText('Cash Counter')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /delete zone cash counter/i }));
    expect(baseProps.onDeleteZone).toHaveBeenCalledWith(zone);
  });
});
