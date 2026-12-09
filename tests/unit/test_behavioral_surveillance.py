"""Unit tests for Stage-1 behavioral CV analytics, Stage-2 5-frame temporal privacy grid,
governance guardrails on the 4 new HIGH-severity rules, and new SOP knowledge base documents."""
import base64
from datetime import datetime

import cv2
import numpy as np
import pytest

from backend.ai.governance.policy import HIGH_SEVERITY_RULES, enforce
from backend.ai.schemas import TriageResult, VisionFinding
from backend.ai.vision import FaceBlurUnavailable, build_temporal_grid, prepare_temporal_grid
from backend.behavior import (
    KP_L_SHOULDER,
    KP_L_WRIST,
    KP_R_SHOULDER,
    KP_R_WRIST,
    AssetObservation,
    AssetZoneMonitor,
    FightDetector,
    PersistenceCounter,
    PersonPose,
    schedule_active,
    tripwire_crossing,
    weapon_hand_check,
)
from backend.clip_recorder import KeyframeSet, keyframe_store, wait_for_keyframes


# ============================================================== 1. Directional tripwire + schedule
def test_directional_tripwire_in_vs_out_and_parallel():
    # Horizontal gate line from left (100, 300) to right (500, 300).
    # In image coords (y down), "right" of P1->P2 is y > 300 (moving downward).
    p1, p2 = (100.0, 300.0), (500.0, 300.0)

    # Crossing top -> bottom enters the "right" side => IN
    assert tripwire_crossing((250.0, 270.0), (255.0, 330.0), p1, p2, in_side="right") == "IN"
    # Crossing bottom -> top exits => OUT
    assert tripwire_crossing((255.0, 330.0), (250.0, 270.0), p1, p2, in_side="right") == "OUT"

    # Flipping entry direction (`in_side="left"`) inverts IN and OUT
    assert tripwire_crossing((250.0, 270.0), (255.0, 330.0), p1, p2, in_side="left") == "OUT"
    assert tripwire_crossing((255.0, 330.0), (250.0, 270.0), p1, p2, in_side="left") == "IN"

    # Walking parallel to the line or crossing outside segment bounds must NOT trigger
    assert tripwire_crossing((150.0, 280.0), (450.0, 285.0), p1, p2, in_side="right") is None
    assert tripwire_crossing((20.0, 270.0), (40.0, 330.0), p1, p2, in_side="right") is None
    assert tripwire_crossing(None, (250.0, 330.0), p1, p2, in_side="right") is None


def test_tripwire_schedule_modes_always_and_overnight_after_hours():
    hours = {"start": "18:00", "end": "08:00"}
    assert schedule_active("ALWAYS", hours, datetime(2026, 12, 9, 13, 0)) is True

    # Overnight window 18:00 -> 08:00
    assert schedule_active("AFTER_HOURS", hours, datetime(2026, 12, 9, 21, 30)) is True
    assert schedule_active("AFTER_HOURS", hours, datetime(2026, 12, 9, 3, 15)) is True
    assert schedule_active("AFTER_HOURS", hours, datetime(2026, 12, 9, 12, 0)) is False
    assert schedule_active("AFTER_HOURS", hours, datetime(2026, 12, 9, 8, 0)) is False

    # Same-day custom window 09:00 -> 17:00
    day_hours = {"start": "09:00", "end": "17:00"}
    assert schedule_active("CUSTOM", day_hours, datetime(2026, 12, 9, 10, 30)) is True
    assert schedule_active("CUSTOM", day_hours, datetime(2026, 12, 9, 19, 0)) is False


# ============================================================== 2. Weapon wrist-proximity + persistence
def _make_keypoints(lw=(0.0, 0.0), rw=(0.0, 0.0), conf=0.9):
    kps = np.zeros((17, 2), dtype=np.float32)
    kconf = np.zeros(17, dtype=np.float32)
    kps[KP_L_WRIST] = lw
    kps[KP_R_WRIST] = rw
    kconf[KP_L_WRIST] = conf
    kconf[KP_R_WRIST] = conf
    return kps, kconf


def test_weapon_wrist_proximity_threshold_and_persistence():
    # Person box width = 200px => threshold = max(65, 0.35 * 200) = 70px
    person_box = (200.0, 100.0, 400.0, 500.0)
    kps, kconf = _make_keypoints(lw=(220.0, 320.0), rw=(380.0, 320.0), conf=0.92)

    # Weapon 25px from right wrist (< 70px) -> triggers
    near_weapon = (400.0, 310.0, 435.0, 335.0)
    hit, dist, method = weapon_hand_check(near_weapon, person_box, kps, kconf)
    assert hit is True and method == "wrist" and dist < 70.0

    # Weapon on floor 160px away from both wrists (> 70px) -> ignored
    far_weapon = (370.0, 490.0, 410.0, 520.0)
    hit_far, dist_far, method_far = weapon_hand_check(far_weapon, person_box, kps, kconf)
    assert hit_far is False and method_far == "wrist" and dist_far > 70.0

    # Low-confidence keypoints (< 0.3) fall back cleanly to upper-torso/arm region
    low_kps, low_conf = _make_keypoints(lw=(220.0, 320.0), rw=(380.0, 320.0), conf=0.1)
    hit_fb, _, method_fb = weapon_hand_check((260.0, 220.0, 300.0, 260.0), person_box, low_kps, low_conf)
    assert hit_fb is True and method_fb == "torso_region"

    # Persistence counter eliminates 1-2 frame flicker and fires on >= 3 consecutive frames
    counter = PersistenceCounter(required=3)
    assert counter.update(7, True) == 1 and not counter.confirmed(7)
    assert counter.update(7, True) == 2 and not counter.confirmed(7)
    assert counter.update(7, False) == 0 and not counter.confirmed(7)
    for _ in range(3):
        counter.update(7, True)
    assert counter.confirmed(7) is True


# ============================================================== 3. Asset zone removal -> THEFT_DETECTED
def test_asset_zone_disappearance_and_suspect_exit_triggers_theft():
    poly = np.array([[100, 100], [300, 100], [300, 300], [100, 300]], dtype=np.int32)
    mon = AssetZoneMonitor(
        zone_id=1,
        name="Cash Counter",
        polygon_px=poly,
        grace_seconds=3.0,
        calib_frames=30,
        min_seen=15,
        proximity_px=50.0,
        exfil_px=120.0,
        exfil_window=12.0,
    )

    laptop = AssetObservation(cls_name="laptop", center=(200.0, 200.0))
    # Phase 1: 30-frame baseline calibration with laptop stable inside zone
    for f in range(30):
        ev = mon.update(now=float(f) * 0.1, objects=[laptop], persons={})
        assert ev == []
    assert mon.state == "ARMED" and len(mon.baseline) == 1

    # Person #42 approaches within 50px of the asset zone right before taking the laptop
    near_box = (290.0, 150.0, 360.0, 380.0)
    assert mon.update(now=4.0, objects=[laptop], persons={42: near_box}) == []

    # Laptop disappears at t=4.5s; person #42 lingers near counter during grace period (< 3.0s)
    assert mon.update(now=4.5, objects=[], persons={42: near_box}) == []
    assert mon.update(now=6.5, objects=[], persons={42: near_box}) == []

    # Grace elapsed (>= 3.0s at t=7.6s), suspect #42 bound, still near zone -> not exfiltrated yet
    assert mon.update(now=7.6, objects=[], persons={42: near_box}) == []

    # Suspect #42 moves > 120px away from the zone (x1=500 -> 200px from x=300 edge) -> THEFT_DETECTED!
    far_box = (500.0, 150.0, 580.0, 380.0)
    events = mon.update(now=8.5, objects=[], persons={42: far_box})
    assert len(events) == 1
    assert events[0]["zone_name"] == "Cash Counter"
    assert events[0]["missing_asset"] == "laptop"
    assert events[0]["suspect_tracker_id"] == 42
    assert mon.state == "COOLDOWN"


# ============================================================== 4. Pose wrist velocity + proximity -> FIGHTING_DETECTED
def _fighting_pose(box, wrist_x, shoulder_y=140.0):
    kps = np.zeros((17, 2), dtype=np.float32)
    kconf = np.ones(17, dtype=np.float32) * 0.95
    kps[KP_L_SHOULDER] = (box[0] + 20, shoulder_y)
    kps[KP_R_SHOULDER] = (box[2] - 20, shoulder_y)
    kps[KP_L_WRIST] = (box[0] + 15, shoulder_y + 60)
    kps[KP_R_WRIST] = (wrist_x, shoulder_y + 50)
    return PersonPose(box=box, keypoints=kps, kp_conf=kconf, fresh=True)


def test_pose_wrist_velocity_and_overlapping_boxes_trigger_fighting():
    det = FightDetector(wrist_speed_threshold=2.2, iou_threshold=0.12, min_frames=18, window_seconds=1.5)
    # Two overlapping persons (height = 200px)
    box_a = (200.0, 100.0, 300.0, 300.0)
    box_b = (250.0, 100.0, 350.0, 300.0)

    fired = []
    dt = 1.0 / 24.0  # 24 FPS
    # Oscillate person A's right wrist by 95px every 3 frames (~0.125s) -> speed ~ 95 / 0.125 / 200 = 3.8 body-heights/s (> 2.2)
    for frame_idx in range(25):
        t = frame_idx * dt
        swing = 220.0 + (95.0 if (frame_idx // 3) % 2 == 1 else 0.0)
        poses = {
            1: _fighting_pose(box_a, wrist_x=swing),
            2: _fighting_pose(box_b, wrist_x=300.0),
        }
        fired.extend(det.update(now=t, persons=poses, fps=24.0))

    assert len(fired) == 1
    assert fired[0]["involved_trackers"] == [1, 2]
    assert fired[0]["peak_wrist_velocity"] > 2.2
    assert fired[0]["interaction_type"] == "altercation_or_knockdown"


def test_distant_people_with_fast_wrists_do_not_trigger_fighting():
    det = FightDetector(wrist_speed_threshold=2.2, iou_threshold=0.12, min_frames=18, window_seconds=1.5)
    box_a = (50.0, 100.0, 130.0, 300.0)
    box_b = (500.0, 100.0, 580.0, 300.0)  # far apart: IoU=0 and center distance 450px >> 1.1*80
    dt = 1.0 / 24.0
    for frame_idx in range(26):
        swing = 60.0 + (95.0 if (frame_idx // 3) % 2 == 1 else 0.0)
        ev = det.update(
            now=frame_idx * dt,
            persons={1: _fighting_pose(box_a, swing), 2: _fighting_pose(box_b, 520.0)},
            fps=24.0,
        )
        assert ev == []


# ============================================================== 5. 5-frame temporal grid + fail-closed YuNet privacy
def test_temporal_grid_blurs_each_frame_and_stitches_5_keyframes():
    # Create 5 distinct 360x640 frames with a high-contrast synthetic "face" checkerboard patch
    frames = []
    for i in range(5):
        img = np.full((360, 640, 3), 40 + i * 20, dtype=np.uint8)
        patch = np.indices((80, 80)).sum(axis=0) % 2 * 255
        img[120:200, 240:320] = np.stack([patch] * 3, axis=-1).astype(np.uint8)
        frames.append((f"[{i + 1}] frame", img))

    blur_calls = []

    def fake_face_detector(gray):
        blur_calls.append(gray.shape)
        return [(240, 120, 80, 80)]

    grid = build_temporal_grid(frames, blur=True, detector=fake_face_detector)
    assert grid is not None
    # Must run face detection on ALL 5 individual frames BEFORE stitching
    assert len(blur_calls) == 5
    # 3 columns of 512px tiles + two 6px gaps = 1548px wide
    assert grid.shape[1] == 3 * 512 + 2 * 6

    b64 = prepare_temporal_grid(frames, blur=True, detector=fake_face_detector)
    assert b64 is not None
    decoded = cv2.imdecode(np.frombuffer(base64.b64decode(b64), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None and decoded.shape[1] == grid.shape[1]


def test_temporal_grid_fails_closed_when_face_detector_errors_on_any_frame(monkeypatch):
    frames = [np.full((240, 320, 3), 120, dtype=np.uint8) for _ in range(5)]
    calls = {"n": 0}

    def flaky_detector(_gray):
        calls["n"] += 1
        if calls["n"] == 4:  # fails on frame 4 of 5 -> entire grid MUST be suppressed
            raise RuntimeError("YuNet ONNX inference error")
        return []

    assert build_temporal_grid(frames, blur=True, detector=flaky_detector) is None
    calls["n"] = 0
    assert prepare_temporal_grid(frames, blur=True, detector=flaky_detector) is None

    # Also verify real YuNet path fail-closed when FACE_MODEL_PATH points to a missing file
    from backend import config

    monkeypatch.setenv("FACE_BLUR_ENABLED", "true")
    monkeypatch.setenv("FACE_MODEL_PATH", "models/does_not_exist_yunet.onnx")
    config.reset_settings_cache()
    try:
        import cv2 as _cv2

        monkeypatch.delattr(_cv2, "CascadeClassifier", raising=False)
        assert prepare_temporal_grid(frames, blur=True) is None
    finally:
        monkeypatch.delenv("FACE_MODEL_PATH", raising=False)
        config.reset_settings_cache()


async def test_keyframe_store_collects_5_chronological_frames():
    keyframe_store.clear()
    base = 100.0
    frame = lambda val: np.full((120, 160, 3), val, dtype=np.uint8)
    pre = [(base - 3.0, frame(10)), (base - 1.5, frame(20)), (base - 0.2, frame(25))]
    kf = KeyframeSet(alert_id=555, t0=base, trigger_bgr=frame(30), pre=pre)
    keyframe_store.register(kf)
    assert not kf.complete.is_set()

    kf.offer(base + 1.5, frame(40))
    assert not kf.complete.is_set()
    kf.offer(base + 3.0, frame(50))
    assert kf.complete.is_set()

    ordered = await wait_for_keyframes(555, timeout=0.2)
    assert [label for label, _ in ordered] == [
        "[1] t-3.0s",
        "[2] t-1.5s",
        "[3] t0 TRIGGER",
        "[4] t+1.5s",
        "[5] t+3.0s",
    ]
    assert [int(img[0, 0, 0]) for _, img in ordered] == [10, 20, 30, 40, 50]
    keyframe_store.clear()


# ============================================================== 6. Governance guardrails & new SOP RAG
@pytest.mark.parametrize(
    "rule_type",
    ["UNAUTHORIZED_GATE_ENTRY", "WEAPON_DETECTED", "THEFT_DETECTED", "FIGHTING_DETECTED"],
)
def test_new_high_severity_rules_cannot_be_downgraded_below_0_8_false_alarm(rule_type):
    assert rule_type in HIGH_SEVERITY_RULES
    low = TriageResult(alert_id=1, risk_level="LOW", risk_score=0.15, recommendation="LIKELY_FALSE_ALARM")
    enforced, overrides = enforce(
        low,
        {"rule_type": rule_type, "severity": "HIGH"},
        VisionFinding(scene_summary="Unclear motion", false_alarm_likelihood=0.4),
    )
    assert enforced.risk_level == "MEDIUM"
    assert enforced.recommendation == "NEEDS_REVIEW"
    assert enforced.requires_human is True
    assert len(overrides) == 2

    # Allowed only when VLM false_alarm_likelihood >= 0.8
    low_ok = TriageResult(alert_id=2, risk_level="LOW", risk_score=0.1, recommendation="LIKELY_FALSE_ALARM")
    enforced_ok, overrides_ok = enforce(
        low_ok,
        {"rule_type": rule_type, "severity": "HIGH"},
        VisionFinding(scene_summary="Clearly benign umbrella", false_alarm_likelihood=0.85),
    )
    assert enforced_ok.risk_level == "LOW" and enforced_ok.recommendation == "LIKELY_FALSE_ALARM"
    assert overrides_ok == []


def test_new_sops_indexed_and_retrieved_for_behavioral_rules(tmp_path, monkeypatch):
    from backend import config
    from backend.ai.rag import ingest, retriever, store

    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "chroma").replace("\\", "/"))
    monkeypatch.setenv("EMBEDDER", "hash")
    monkeypatch.setenv("SOP_DIR", "knowledge/sops")
    config.reset_settings_cache()
    store.reset_caches()
    try:
        count = ingest.ingest_sops()
        assert count >= 20
        cases = [
            ("WEAPON_DETECTED", "person holding knife near entrance", "SOP-WEAPON-01"),
            ("THEFT_DETECTED", "protected laptop disappeared from counter and suspect exited", "SOP-THEFT-01"),
            ("FIGHTING_DETECTED", "two people striking and grappling in corridor", "SOP-FIGHT-01"),
            ("UNAUTHORIZED_GATE_ENTRY", "crossed gate tripwire after hours", "SOP-ACCESS-01"),
        ]
        for rule_type, summary, expected_doc in cases:
            hits = retriever.retrieve({"rule_type": rule_type, "summary": summary}, k=4)
            assert any(h.doc_id == expected_doc for h in hits), (rule_type, [h.doc_id for h in hits])
    finally:
        store.reset_caches()
        config.reset_settings_cache()


# ============================================================== 7. VideoMonitorService frame analysis & overlays
def test_video_monitor_service_tripwire_and_overlay_pipeline(tmp_path):
    import supervision as sv

    from backend.detector import VideoMonitorService

    svc = VideoMonitorService(clips_dir=str(tmp_path / "clips"))
    zones = [
        {
            "id": 10,
            "source_key": "webcam:0",
            "name": "Front Gate",
            "zone_type": "TRIPWIRE",
            "points": [[0.1, 0.5], [0.9, 0.5]],
            "meta": {"in_side": "right", "entry_direction": "IN"},
            "schedule_mode": "ALWAYS",
            "active_hours": {"start": "18:00", "end": "08:00"},
            "enabled": True,
        },
        {
            "id": 11,
            "source_key": "webcam:0",
            "name": "Server Rack",
            "zone_type": "ASSET_ZONE",
            "points": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4], [0.1, 0.4]],
            "meta": {"monitored_classes": ["laptop"], "grace_seconds": 3.0},
            "schedule_mode": "ALWAYS",
            "active_hours": {"start": "18:00", "end": "08:00"},
            "enabled": True,
        },
    ]
    svc.reload_zones(zones)
    frame = np.zeros((400, 600, 3), dtype=np.uint8)
    geom = svc._build_geometry(svc.get_zone_defs(), 600, 400)

    # Frame 1: person #5 stands above horizontal tripwire (y=200) -> foot at y=180
    det1 = sv.Detections(
        xyxy=np.array([[260.0, 80.0, 320.0, 180.0]], dtype=np.float32),
        confidence=np.array([0.92], dtype=np.float32),
        class_id=np.array([0], dtype=int),
        tracker_id=np.array([5], dtype=int),
    )
    a1 = svc._analyze_frame(frame, det1, det1, geom, now_ts=10.0, fps=24.0)
    assert a1["pending"] == []

    # Frame 2: person #5 steps across tripwire to y=230 (into 'right' side of left->right segment)
    det2 = sv.Detections(
        xyxy=np.array([[260.0, 130.0, 320.0, 230.0]], dtype=np.float32),
        confidence=np.array([0.93], dtype=np.float32),
        class_id=np.array([0], dtype=int),
        tracker_id=np.array([5], dtype=int),
    )
    a2 = svc._analyze_frame(frame, det2, det2, geom, now_ts=10.2, fps=24.0)
    rules_fired = [p[0] for p in a2["pending"]]
    assert "UNAUTHORIZED_GATE_ENTRY" in rules_fired

    # Rendering overlays (tripwire + arrow + asset box + bounding boxes) succeeds cleanly
    annotated = svc._annotate(
        frame,
        det2,
        a2,
        geom,
        sv.BoxAnnotator(thickness=2),
        sv.LabelAnnotator(text_scale=0.5, text_thickness=1, text_padding=5),
        now_ts=10.2,
    )
    assert annotated.shape == frame.shape and int(annotated.sum()) > 0
