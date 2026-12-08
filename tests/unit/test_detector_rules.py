import numpy as np
import pytest

from backend.detector import DEFAULT_NORMALIZED_ZONE, VideoMonitorService


def _polygon(w=1280, h=720):
    return np.array(
        [[int(round(x * w)), int(round(y * h))] for x, y in DEFAULT_NORMALIZED_ZONE],
        dtype=np.int32,
    )


def test_point_inside_polygon():
    poly = _polygon()
    assert VideoMonitorService._point_in_polygon(poly, (0.7 * 1280, 0.5 * 720)) is True


def test_point_outside_polygon():
    poly = _polygon()
    assert VideoMonitorService._point_in_polygon(poly, (0.1 * 1280, 0.5 * 720)) is False


def test_point_on_edge_counts_as_inside():
    poly = _polygon()
    assert VideoMonitorService._point_in_polygon(poly, (poly[0][0], poly[0][1])) is True


@pytest.fixture()
def service(tmp_path, monkeypatch):
    events = []
    svc = VideoMonitorService(
        clips_dir=str(tmp_path / "clips"),
        event_callback=lambda t, p: events.append((t, p)),
    )
    monkeypatch.setattr(svc.clip_recorder, "save_thumbnail", lambda aid, frame: f"/storage/clips/alert_{aid}.jpg")
    monkeypatch.setattr(svc.clip_recorder, "start_clip_recording", lambda **kw: None)
    svc._events = events
    return svc


def _trigger(svc, tid, now_ts, rule="LOITERING_DETECTED"):
    svc._maybe_trigger_alert(
        rule_type=rule,
        severity="MEDIUM",
        tracker_id=tid,
        confidence=0.8,
        summary="test",
        now_ts=now_ts,
        annotated_frame=np.zeros((10, 10, 3), dtype=np.uint8),
    )


def _count_alerts():
    from backend.database import SessionLocal
    from backend.models import Alert

    db = SessionLocal()
    try:
        return db.query(Alert).count()
    finally:
        db.close()


def test_cooldown_blocks_duplicate_same_rule_and_tracker(service, app_module):
    _trigger(service, 1, 100.0)
    _trigger(service, 1, 110.0)
    assert _count_alerts() == 1
    assert [e[0] for e in service._events] == ["NEW_ALERT"]


def test_cooldown_allows_different_tracker(service, app_module):
    _trigger(service, 1, 100.0)
    _trigger(service, 2, 101.0)
    assert _count_alerts() == 2


def test_cooldown_expires_after_20s(service, app_module):
    _trigger(service, 1, 100.0)
    _trigger(service, 1, 121.0)
    assert _count_alerts() == 2


def test_prune_stale_state_removes_old_entries(service):
    service.person_last_seen[1] = 0.0
    service.person_first_seen[1] = 0.0
    service.zone_consecutive_counts[1] = 3
    service.bag_last_seen[9] = 0.0
    service.bag_unattended_since[9] = 0.0
    service.person_last_seen[2] = 99.0
    service.person_first_seen[2] = 90.0
    service._prune_stale_state(now_ts=100.0)
    assert 1 not in service.person_last_seen and 1 not in service.zone_consecutive_counts
    assert 9 not in service.bag_last_seen and 9 not in service.bag_unattended_since
    assert 2 in service.person_last_seen


def test_open_video_capture_missing_file_returns_none():
    from backend.detector import _open_video_capture

    cap, frame, is_file, idx = _open_video_capture("definitely_missing_file.mp4")
    assert cap is None and frame is None and is_file is False and idx is None
