import gc
import logging
import math
import os
import tempfile
import textwrap
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np
import supervision as sv

# Ensure Ultralytics config path is readable/writable even in restricted environments
if "YOLO_CONFIG_DIR" not in os.environ:
    _appdata = os.environ.get("APPDATA", "")
    _default_ultra_cfg = os.path.join(_appdata, "Ultralytics", "settings.json") if _appdata else ""
    if _default_ultra_cfg:
        try:
            os.stat(_default_ultra_cfg)
            with open(_default_ultra_cfg, "rb"):
                pass
        except FileNotFoundError:
            pass
        except OSError:
            os.environ["YOLO_CONFIG_DIR"] = os.path.join(tempfile.gettempdir(), "Ultralytics")

from ultralytics import YOLO

import json
from collections import defaultdict
from datetime import datetime

from backend.behavior import (
    AssetObservation,
    AssetZoneMonitor,
    FightDetector,
    PersistenceCounter,
    PersonPose,
    box_center,
    box_wh,
    boxes_intersect,
    expand_box,
    foot_point,
    iou,
    schedule_active,
    to_pixels,
    tripwire_crossing,
    tripwire_normal,
    weapon_hand_check,
)
from backend.clip_recorder import ClipRecorder
from backend.database import SessionLocal
from backend.models import ALL_RULE_TYPES, Alert
from backend.schemas import AlertResponse
from backend.zones import DEFAULT_SOURCE_KEY, load_enabled_rules, load_zone_dicts, source_key_for

logger = logging.getLogger(__name__)

DEFAULT_NORMALIZED_ZONE: List[Tuple[float, float]] = [
    (0.45, 0.20),
    (0.95, 0.20),
    (0.95, 0.90),
    (0.45, 0.90),
]

PERSON_CLASS_ID = 0
# COCO classes inspected by the primary full-frame detector
COCO_NAMES: Dict[int, str] = {
    0: "person",
    24: "backpack",
    26: "handbag",
    28: "suitcase",
    34: "baseball bat",
    39: "bottle",
    43: "knife",
    63: "laptop",
    67: "cell phone",
    76: "scissors",
}
BAG_CLASS_NAMES: Dict[int, str] = {
    24: "Backpack",
    28: "Suitcase",
}
ASSET_CLASS_IDS = {24, 26, 28, 63, 67}
DEFAULT_ASSET_CLASSES = ["laptop", "backpack", "handbag", "suitcase", "cell phone"]
# Out-of-the-box weapon fallback when models/weapon_detector.pt is absent
COCO_WEAPON_CLASSES: Dict[int, str] = {34: "baseball bat", 43: "knife", 76: "scissors"}
MONITORED_CLASSES: List[int] = sorted(COCO_NAMES)

WEAPON_CONF = 0.35
WEAPON_CROP_PAD = 0.15
WEAPON_CROP_IMGSZ = 416
WEAPON_PERSISTENCE_FRAMES = 3
MAX_WEAPON_CROPS = 6
POSE_CONF = 0.35
POSE_MATCH_IOU = 0.3
POSE_STALE_SEC = 0.5

# BGR colours
COLOR_RESTRICTED = (37, 99, 235)
COLOR_ALARM = (38, 38, 220)
COLOR_TRIPWIRE = (0, 176, 255)  # amber
COLOR_TRIPWIRE_ARROW = (255, 212, 34)  # cyan
COLOR_ASSET = (129, 185, 16)  # emerald
COLOR_WEAPON = (0, 0, 255)


def render_diagnostic_jpeg(
    title: str,
    subtitle: str = "",
    hint: str = "",
    is_error: bool = False,
) -> bytes:
    """Renders a clean 960x540 dark diagnostic JPEG frame for /api/stream/feed."""
    canvas = np.zeros((540, 960, 3), dtype=np.uint8)
    # Dark slate background (#0F172A in BGR -> (42, 23, 15))
    canvas[:] = (42, 23, 15)

    # Subtle inner diagnostic card (#1E293B border, #131C31 fill)
    cv2.rectangle(canvas, (56, 110), (904, 430), (49, 28, 19), -1)
    border_color = (68, 68, 239) if is_error else (235, 99, 37)
    cv2.rectangle(canvas, (56, 110), (904, 430), (59, 41, 30), 1)
    cv2.rectangle(canvas, (56, 110), (62, 430), border_color, -1)

    badge_text = "CAMERA DIAGNOSTIC" if is_error else "GUARDVISION AI STREAM"
    (bw, bh), _ = cv2.getTextSize(badge_text, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
    cv2.rectangle(canvas, (88, 142), (88 + bw + 18, 142 + bh + 14), border_color, -1)
    cv2.putText(
        canvas,
        badge_text,
        (97, 142 + bh + 7),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )

    y_cursor = 216
    for line in textwrap.wrap(title, width=54)[:3]:
        cv2.putText(
            canvas,
            line,
            (88, y_cursor),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.72,
            (248, 250, 252),
            2,
            cv2.LINE_AA,
        )
        y_cursor += 34

    if subtitle:
        y_cursor += 8
        for line in textwrap.wrap(subtitle, width=76)[:2]:
            cv2.putText(
                canvas,
                line,
                (88, y_cursor),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                (148, 163, 184),
                1,
                cv2.LINE_AA,
            )
            y_cursor += 26

    if hint:
        y_cursor += 10
        for line in textwrap.wrap(hint, width=78)[:2]:
            cv2.putText(
                canvas,
                line,
                (88, y_cursor),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (100, 116, 139),
                1,
                cv2.LINE_AA,
            )
            y_cursor += 24

    ok, encoded = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    return encoded.tobytes() if ok else b""


def _open_video_capture(
    source: str,
    stop_event: Optional[threading.Event] = None,
) -> Tuple[Optional[cv2.VideoCapture], Optional[np.ndarray], bool, Optional[int]]:
    """
    Opens a webcam index, local video file, or RTSP stream and validates frame reading.
    For digit strings ("0", "1", "2"):
      - Tries backends in exact order: CAP_MSMF -> CAP_ANY -> CAP_DSHOW
      - Verifies cap.isOpened() AND ret, frame = cap.read() (ret is True and frame is not None)
      - If index 0 fails across all backends, automatically probes indices 1 and 2
      - Aborts immediately if stop_event is set during probing
    Returns: (cap, initial_frame, is_local_file, resolved_webcam_index)
    """
    cleaned = source.strip()
    if cleaned.isdigit():
        requested_idx = int(cleaned)
        candidate_indices = [0, 1, 2] if requested_idx == 0 else [requested_idx]
        backends = [
            ("CAP_MSMF", cv2.CAP_MSMF),
            ("CAP_ANY", cv2.CAP_ANY),
            ("CAP_DSHOW", cv2.CAP_DSHOW),
        ]

        for cam_idx in candidate_indices:
            for backend_name, api_pref in backends:
                if stop_event is not None and stop_event.is_set():
                    return None, None, False, None

                cap: Optional[cv2.VideoCapture] = None
                try:
                    logger.info(
                        "Attempting webcam index %d with backend %s...",
                        cam_idx,
                        backend_name,
                    )
                    cap = cv2.VideoCapture(cam_idx, api_pref)
                    if stop_event is not None and stop_event.is_set():
                        if cap is not None:
                            cap.release()
                        return None, None, False, None

                    if cap is not None and cap.isOpened():
                        ret, frame = cap.read()
                        if (not ret or frame is None or frame.size == 0) and not (
                            stop_event is not None and stop_event.is_set()
                        ):
                            time.sleep(0.06)
                            ret, frame = cap.read()
                        if (
                            ret
                            and frame is not None
                            and frame.size > 0
                            and not (stop_event is not None and stop_event.is_set())
                        ):
                            logger.info(
                                "Webcam index %d opened cleanly via %s (%dx%d)",
                                cam_idx,
                                backend_name,
                                frame.shape[1],
                                frame.shape[0],
                            )
                            return cap, frame, False, cam_idx
                except Exception as exc:
                    logger.warning(
                        "Webcam index %d failed on %s: %s",
                        cam_idx,
                        backend_name,
                        exc,
                    )

                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                    cap = None

        return None, None, False, None

    if stop_event is not None and stop_event.is_set():
        return None, None, False, None

    is_file = os.path.isfile(cleaned)
    if cleaned.lower().startswith("rtsp://"):
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay")
    cap = None
    try:
        cap = cv2.VideoCapture(cleaned)
        if cap is not None and cap.isOpened():
            if not is_file:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ret, frame = cap.read()
            if (
                ret
                and frame is not None
                and frame.size > 0
                and not (stop_event is not None and stop_event.is_set())
            ):
                return cap, frame, is_file, None
    except Exception as exc:
        logger.warning("Failed opening video source '%s': %s", cleaned, exc)

    if cap is not None:
        try:
            cap.release()
        except Exception:
            pass
        cap = None
    return None, None, is_file, None


class VideoMonitorService:
    """
    Threaded real-time two-stage surveillance service (Stage 1 = fast edge CV).

    Models: primary COCO detector (yolo26n.pt / yolo11n.pt) + ByteTrack, optional pose estimator
    (yolo11n-pose.pt) and optional custom weapon detector (models/weapon_detector.pt).

    Rules (all toggleable live):
      1. RESTRICTED_ZONE_INTRUSION (High): person inside a restricted polygon >= min_frames consecutive frames
      2. LOITERING_DETECTED (Medium): person visible > loiter_threshold_sec (default 10s)
      3. UNATTENDED_OBJECT (High): backpack/suitcase > 8s with all persons > 180px away
      4. UNAUTHORIZED_GATE_ENTRY (High): foot anchor crosses a directional tripwire IN while its schedule is active
      5. WEAPON_DETECTED (High): weapon/sharp object near a wrist on person crops, persistent >= 3 inspections
      6. THEFT_DETECTED (High): protected asset vanishes and the bound person leaves / crosses a tripwire
      7. FIGHTING_DETECTED (High): proximate persons with sustained wrist-velocity spikes or a knockdown
    Enforces a cooldown per (rule_type, tracker_id). Heavy work (LLM/VLM) never happens on this thread.
    """

    def __init__(
        self,
        clips_dir: str = "storage/clips",
        event_callback: Optional[Callable[[str, dict], None]] = None,
    ):
        self.clips_dir = clips_dir
        self.event_callback = event_callback
        self.clip_recorder = ClipRecorder(clips_dir=clips_dir, fps=15, buffer_seconds=5)

        self._model: Optional[YOLO] = None
        self._model_name: str = "unloaded"
        self._model_lock = threading.Lock()
        self._pose_model: Optional[YOLO] = None
        self._pose_model_name: str = "disabled"
        self._weapon_model: Optional[YOLO] = None
        self._weapon_model_name: str = "coco-fallback"
        self._aux_models_attempted = False

        self._thread: Optional[threading.Thread] = None
        self._current_stop_event: threading.Event = threading.Event()
        self._active_cap: Optional[cv2.VideoCapture] = None
        self._lifecycle_lock = threading.Lock()
        self._state_lock = threading.Lock()

        self.running: bool = False
        self._source: str = ""
        self._display_source: str = ""
        self._fps: float = 0.0
        self._active_tracks: int = 0
        self._last_error: Optional[str] = None

        # Configurable rule parameters
        self.loiter_threshold_sec: float = 10.0
        self.unattended_threshold_sec: float = 8.0
        self.unattended_distance_px: float = 180.0
        self.zone_consecutive_threshold: int = 5
        self.cooldown_seconds: float = 20.0
        self.normalized_zone: List[Tuple[float, float]] = list(DEFAULT_NORMALIZED_ZONE)
        self.enabled_rules: Dict[str, bool] = {r: True for r in ALL_RULE_TYPES}

        # Interactive zones (live-reloadable from the REST API thread)
        self._zones_lock = threading.Lock()
        self._zone_defs: List[dict] = []
        self._zones_version: int = 0

        # Rule state dictionaries
        self.zone_consecutive_counts: Dict[int, int] = {}
        self.zone_entry_timestamps: Dict[int, float] = {}
        self.person_first_seen: Dict[int, float] = {}
        self.person_last_seen: Dict[int, float] = {}
        self.bag_unattended_since: Dict[int, float] = {}
        self.bag_last_seen: Dict[int, float] = {}
        self.last_alert_time: Dict[Tuple[str, int], float] = {}
        self.prev_foot: Dict[int, Tuple[float, float]] = {}
        # tid -> (keypoints[17,2], kp_conf[17], box_center_at_estimate, ts, frame_index)
        self.pose_cache: Dict[int, tuple] = {}
        self.weapon_hits = PersistenceCounter(required=WEAPON_PERSISTENCE_FRAMES)
        self.fight_detector = FightDetector()
        self.asset_monitors: Dict[int, AssetZoneMonitor] = {}
        self.tripwire_flash: Dict[int, Tuple[float, str]] = {}
        self.asset_alarm_until: Dict[int, float] = {}
        self._weapon_overlay: List[Tuple[tuple, str, int]] = []
        self._weapon_overlay_ts: float = 0.0
        self._frame_index: int = 0

        # Latest MJPEG frame buffer
        self._frame_lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._frame_seq: int = 0

    # ------------------------------------------------------------------ state
    def _reset_tracking_state(self) -> None:
        self.zone_consecutive_counts.clear()
        self.zone_entry_timestamps.clear()
        self.person_first_seen.clear()
        self.person_last_seen.clear()
        self.bag_unattended_since.clear()
        self.bag_last_seen.clear()
        self.last_alert_time.clear()
        self.prev_foot.clear()
        self.pose_cache.clear()
        self.weapon_hits.counts.clear()
        self.fight_detector.reset()
        for mon in self.asset_monitors.values():
            mon.reset()
        self.tripwire_flash.clear()
        self.asset_alarm_until.clear()
        self._weapon_overlay = []

    def _load_model(self) -> YOLO:
        with self._model_lock:
            if self._model is not None:
                return self._model
            try:
                logger.info("Loading YOLO model yolo26n.pt...")
                self._model = YOLO("yolo26n.pt")
                self._model_name = "yolo26n.pt"
            except Exception as exc:
                logger.warning("yolo26n.pt unavailable (%s); falling back to yolo11n.pt", exc)
                self._model = YOLO("yolo11n.pt")
                self._model_name = "yolo11n.pt"
            logger.info("Loaded YOLO model: %s", self._model_name)
            return self._model

    def _load_aux_models(self) -> None:
        """Pose + custom weapon weights. Missing/offline weights are logged, never fatal."""
        with self._model_lock:
            if self._aux_models_attempted:
                return
            self._aux_models_attempted = True
            pose_path = os.getenv("POSE_MODEL_PATH", "yolo11n-pose.pt")
            try:
                self._pose_model = YOLO(pose_path)
                self._pose_model_name = os.path.basename(pose_path)
                logger.info("Loaded pose model: %s", self._pose_model_name)
            except Exception as exc:
                self._pose_model = None
                self._pose_model_name = "unavailable"
                logger.warning(
                    "Pose model '%s' unavailable (%s). FIGHTING_DETECTED disabled and weapon checks use the "
                    "torso-region fallback. Run scripts/download_models.py to fetch it.",
                    pose_path,
                    exc,
                )
            weapon_path = os.getenv("WEAPON_MODEL_PATH", os.path.join("models", "weapon_detector.pt"))
            if os.path.isfile(weapon_path):
                try:
                    self._weapon_model = YOLO(weapon_path)
                    self._weapon_model_name = os.path.basename(weapon_path)
                    logger.info("Loaded custom weapon detector %s classes=%s", weapon_path, self._weapon_model.names)
                except Exception as exc:
                    self._weapon_model = None
                    self._weapon_model_name = "coco-fallback"
                    logger.warning("Weapon detector '%s' failed to load (%s); using COCO fallback.", weapon_path, exc)
            else:
                self._weapon_model = None
                self._weapon_model_name = "coco-fallback"

    def rule_enabled(self, rule_type: str) -> bool:
        return bool(self.enabled_rules.get(rule_type, True))

    def set_enabled_rules(self, enabled: Dict[str, bool]) -> None:
        merged = dict(self.enabled_rules)
        merged.update({k: bool(v) for k, v in (enabled or {}).items() if k in ALL_RULE_TYPES})
        self.enabled_rules = merged  # atomic swap; read lock-free by the CV thread

    def reload_zones(self, zones: Optional[List[dict]] = None) -> int:
        """Reload interactive zones for the current source (called by the REST API; no camera restart)."""
        if zones is None:
            key = source_key_for(self._source) if self._source else DEFAULT_SOURCE_KEY
            zones = load_zone_dicts(key)
        with self._zones_lock:
            self._zone_defs = [z for z in zones if z.get("enabled", True)]
            self._zones_version += 1
            count = len(self._zone_defs)
        logger.info("Reloaded %d camera zone(s) for source '%s'", count, self._source or DEFAULT_SOURCE_KEY)
        return count

    def get_zone_defs(self) -> List[dict]:
        with self._zones_lock:
            return list(self._zone_defs)

    @staticmethod
    def _format_source_label(source: str) -> str:
        s = source.strip()
        if s.isdigit():
            return f"Webcam {s}"
        if s.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
            return s
        return os.path.basename(s) or s

    def _publish_status_frame(
        self,
        title: str,
        subtitle: str = "",
        hint: str = "",
        is_error: bool = False,
    ) -> None:
        jpg_bytes = render_diagnostic_jpeg(
            title=title,
            subtitle=subtitle,
            hint=hint,
            is_error=is_error,
        )
        if jpg_bytes:
            with self._frame_lock:
                self._latest_jpeg = jpg_bytes
                self._frame_seq += 1

    def request_stop(self) -> None:
        """Non-blocking stop signal for fast Ctrl+C / Uvicorn exit hooks."""
        self._current_stop_event.set()
        with self._state_lock:
            self.running = False
            self._fps = 0.0
            self._active_tracks = 0
        self.clip_recorder.flush_active_jobs()

    def _stop_unlocked(self) -> None:
        """Internal stop implementation (caller holds _lifecycle_lock)."""
        self._current_stop_event.set()
        with self._state_lock:
            self.running = False

        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=6.0)
        self._thread = None

        # Safety fallback if a hung capture device did not release inside thread
        cap = self._active_cap
        self._active_cap = None
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
            del cap

        self.clip_recorder.flush_active_jobs()

        with self._state_lock:
            self.running = False
            self._fps = 0.0
            self._active_tracks = 0
            self._last_error = None

        with self._frame_lock:
            self._latest_jpeg = None
            self._frame_seq += 1

        gc.collect()

    def start(
        self,
        source: str = "0",
        loiter_seconds: float = 10.0,
        restricted_zone: Optional[List[Tuple[float, float]]] = None,
    ) -> None:
        """Stops any active stream and launches a fresh video detection loop."""
        with self._lifecycle_lock:
            self._stop_unlocked()

            run_stop_event = threading.Event()
            self._current_stop_event = run_stop_event

            with self._state_lock:
                self._source = source.strip()
                self._display_source = self._format_source_label(self._source)
                self.loiter_threshold_sec = float(loiter_seconds)
                if restricted_zone and len(restricted_zone) >= 3:
                    self.normalized_zone = [(float(x), float(y)) for x, y in restricted_zone]
                else:
                    self.normalized_zone = list(DEFAULT_NORMALIZED_ZONE)

                self._fps = 0.0
                self._active_tracks = 0
                self._last_error = None
                self.running = True

            self._reset_tracking_state()
            self.set_enabled_rules(load_enabled_rules())
            self.reload_zones()
            self.clip_recorder.clear()
            self._publish_status_frame(
                "Initializing GuardVision AI Stream...",
                f"Source: {self._display_source} | Loading YOLO & Opening Video Feed",
            )

            try:
                self._thread = threading.Thread(
                    target=self._run_loop,
                    args=(run_stop_event,),
                    name="VideoMonitorThread",
                    daemon=True,
                )
                self._thread.start()
            except Exception as exc:
                run_stop_event.set()
                with self._state_lock:
                    self.running = False
                    self._last_error = str(exc)
                self._thread = None
                raise

    def stop(self) -> None:
        """Stops the active monitoring loop cleanly and releases the camera hardware immediately."""
        self.request_stop()
        with self._lifecycle_lock:
            self._stop_unlocked()

    def get_status(self) -> dict:
        thread = self._thread
        with self._state_lock:
            active = bool(self.running and thread is not None and thread.is_alive())
            status = {
                "running": active,
                "source": self._source,
                "fps": round(self._fps, 1) if active else 0.0,
                "active_tracks": self._active_tracks if active else 0,
                "loiter_seconds": self.loiter_threshold_sec,
                "error": self._last_error,
            }
        status["source_key"] = source_key_for(self._source) if self._source else DEFAULT_SOURCE_KEY
        status["zones_active"] = len(self.get_zone_defs())
        status["models"] = {
            "detector": self._model_name,
            "pose": self._pose_model_name,
            "weapon": self._weapon_model_name,
        }
        status["enabled_rules"] = dict(self.enabled_rules)
        return status

    @property
    def is_running(self) -> bool:
        thread = self._thread
        with self._state_lock:
            return bool(self.running and thread is not None and thread.is_alive())

    def get_latest_jpeg(self) -> Tuple[int, Optional[bytes]]:
        with self._frame_lock:
            return self._frame_seq, self._latest_jpeg

    def get_feed_jpeg(self) -> Tuple[int, bytes]:
        """Returns the latest live or diagnostic JPEG frame so /api/stream/feed never breaks."""
        with self._frame_lock:
            seq, jpg = self._frame_seq, self._latest_jpeg
        if jpg is not None:
            return seq, jpg
        with self._state_lock:
            err = self._last_error
        if err:
            fallback = render_diagnostic_jpeg(
                title=err,
                subtitle="Check camera device index, permissions, or video source configuration.",
                hint="Windows 11: Settings > Privacy & security > Camera > Let desktop apps access your camera.",
                is_error=True,
            )
        else:
            fallback = render_diagnostic_jpeg(
                title="Stream Idle - Click Start Monitoring to begin detection",
                subtitle="Select Webcam (0), upload an MP4 test video, or enter an RTSP URL.",
                is_error=False,
            )
        return seq, fallback

    def _open_video_capture(
        self,
        source: str,
        stop_event: Optional[threading.Event] = None,
    ) -> Tuple[Optional[cv2.VideoCapture], Optional[np.ndarray], bool, Optional[int]]:
        return _open_video_capture(source, stop_event=stop_event)

    def _emit_event(self, event_type: str, alert_payload: dict) -> None:
        if self.event_callback is not None:
            try:
                self.event_callback(event_type, alert_payload)
            except Exception as exc:
                logger.exception("Failed emitting event %s: %s", event_type, exc)

    def _handle_clip_ready(self, alert_id: int, clip_url: str) -> None:
        db = SessionLocal()
        try:
            alert = db.query(Alert).filter(Alert.id == alert_id).first()
            if alert is None:
                return
            alert.clip_url = clip_url
            db.commit()
            db.refresh(alert)
            payload = AlertResponse.model_validate(alert).model_dump(mode="json")
        except Exception as exc:
            logger.exception("Database update failed for ALERT_CLIP_READY #%s: %s", alert_id, exc)
            db.rollback()
            return
        finally:
            db.close()

        self._emit_event("ALERT_CLIP_READY", payload)

    def _maybe_trigger_alert(
        self,
        rule_type: str,
        severity: str,
        tracker_id: int,
        confidence: float,
        summary: str,
        now_ts: float,
        annotated_frame: np.ndarray,
        metadata: Optional[dict] = None,
    ) -> Optional[int]:
        if not self.rule_enabled(rule_type):
            return None
        cooldown_key = (rule_type, int(tracker_id))
        last_ts = self.last_alert_time.get(cooldown_key)
        if last_ts is not None and (now_ts - last_ts) < self.cooldown_seconds:
            return None

        self.last_alert_time[cooldown_key] = now_ts

        db = SessionLocal()
        try:
            alert = Alert(
                rule_type=rule_type,
                severity=severity,
                camera_source=self._display_source,
                tracker_id=int(tracker_id),
                confidence=round(float(confidence), 4),
                summary=summary,
                thumbnail_url="",
                clip_url=None,
                status="PENDING",
                meta_json=json.dumps(metadata, default=str) if metadata else None,
            )
            db.add(alert)
            db.flush()  # Assign primary key ID prior to writing thumbnail
            alert_id = alert.id
            thumb_url = self.clip_recorder.save_thumbnail(alert_id, annotated_frame)
            alert.thumbnail_url = thumb_url
            db.commit()
            db.refresh(alert)
            alert_payload = AlertResponse.model_validate(alert).model_dump(mode="json")
        except Exception as exc:
            logger.exception("Failed persisting new alert (%s): %s", rule_type, exc)
            db.rollback()
            return None
        finally:
            db.close()

        if metadata:
            alert_payload["metadata"] = metadata  # extra context for the AI worker + UI (not in REST shape)
        logger.info(
            "Triggered %s [%s] for tracker #%s -> Alert #%s",
            rule_type,
            severity,
            tracker_id,
            alert_id,
        )
        # Register keyframe capture BEFORE notifying so the AI worker can wait for t+1.5s / t+3.0s frames.
        self.clip_recorder.start_clip_recording(
            alert_id=alert_id,
            trigger_bgr=annotated_frame,
            on_clip_ready=self._handle_clip_ready,
        )
        self._emit_event("NEW_ALERT", alert_payload)
        return alert_id

    def _prune_stale_state(self, now_ts: float, stale_after: float = 5.0) -> None:
        stale_persons = [
            tid for tid, seen_ts in self.person_last_seen.items() if (now_ts - seen_ts) > stale_after
        ]
        for tid in stale_persons:
            self.person_last_seen.pop(tid, None)
            self.person_first_seen.pop(tid, None)
            self.zone_consecutive_counts.pop(tid, None)
            self.zone_entry_timestamps.pop(tid, None)
            self.prev_foot.pop(tid, None)
            self.pose_cache.pop(tid, None)
        self.weapon_hits.discard(stale_persons)

        stale_bags = [
            tid for tid, seen_ts in self.bag_last_seen.items() if (now_ts - seen_ts) > stale_after
        ]
        for tid in stale_bags:
            self.bag_last_seen.pop(tid, None)
            self.bag_unattended_since.pop(tid, None)

    @staticmethod
    def _point_in_polygon(polygon_px: np.ndarray, pt: Tuple[float, float]) -> bool:
        return cv2.pointPolygonTest(polygon_px, (float(pt[0]), float(pt[1])), False) >= 0

    # ------------------------------------------------------------------ geometry
    def _build_geometry(self, zone_defs: List[dict], w: int, h: int) -> dict:
        restricted: List[dict] = []
        tripwires: List[dict] = []
        assets: List[dict] = []
        for z in zone_defs:
            pts = z.get("points") or []
            meta = z.get("meta") or {}
            zt = z.get("zone_type")
            try:
                if zt == "RESTRICTED_POLYGON" and len(pts) >= 3:
                    restricted.append(
                        {
                            "zone": z,
                            "poly": to_pixels(pts, w, h),
                            "min_frames": int(meta.get("min_frames", self.zone_consecutive_threshold)),
                        }
                    )
                elif zt == "TRIPWIRE" and len(pts) >= 2:
                    tripwires.append(
                        {
                            "zone": z,
                            "p1": (float(pts[0][0]) * w, float(pts[0][1]) * h),
                            "p2": (float(pts[1][0]) * w, float(pts[1][1]) * h),
                            "in_side": str(meta.get("in_side", "right")).lower(),
                        }
                    )
                elif zt == "ASSET_ZONE" and len(pts) >= 3:
                    assets.append({"zone": z, "poly": to_pixels(pts, w, h)})
            except Exception as exc:
                logger.warning("Skipping malformed zone %s: %s", z.get("id"), exc)
        if not zone_defs:
            # No zones configured at all (or DB unavailable): keep the classic single restricted polygon.
            restricted.append(
                {
                    "zone": {"id": 0, "name": "Restricted Zone A", "schedule_mode": "ALWAYS", "active_hours": {}},
                    "poly": to_pixels(self.normalized_zone, w, h),
                    "min_frames": self.zone_consecutive_threshold,
                }
            )
        monitors: Dict[int, AssetZoneMonitor] = {}
        for a in assets:
            z = a["zone"]
            meta = z.get("meta") or {}
            monitors[int(z["id"])] = AssetZoneMonitor(
                zone_id=int(z["id"]),
                name=z.get("name", "Protected Asset Area"),
                polygon_px=a["poly"],
                monitored_classes=meta.get("monitored_classes") or DEFAULT_ASSET_CLASSES,
                grace_seconds=float(meta.get("grace_seconds", 3.0)),
                cooldown_seconds=self.cooldown_seconds,
            )
        self.asset_monitors = monitors
        return {"restricted": restricted, "tripwires": tripwires, "assets": assets}

    # ------------------------------------------------------------------ models
    def _update_pose(self, frame: np.ndarray, persons: Dict[int, tuple], now_ts: float) -> None:
        try:
            res = self._pose_model.predict(source=frame, conf=POSE_CONF, verbose=False)[0]
        except Exception as exc:
            logger.warning("Pose inference failed: %s", exc)
            return
        if res.keypoints is None or res.boxes is None or len(res.boxes) == 0:
            return
        pboxes = res.boxes.xyxy.cpu().numpy()
        kxy = res.keypoints.xy.cpu().numpy()
        kconf = (
            res.keypoints.conf.cpu().numpy()
            if res.keypoints.conf is not None
            else np.ones(kxy.shape[:2], dtype=np.float32)
        )
        candidates = []
        for tid, box in persons.items():
            for j, pb in enumerate(pboxes):
                score = iou(box, tuple(float(v) for v in pb))
                if score >= POSE_MATCH_IOU:
                    candidates.append((score, tid, j))
        used_t, used_j = set(), set()
        for score, tid, j in sorted(candidates, reverse=True):
            if tid in used_t or j in used_j:
                continue
            used_t.add(tid)
            used_j.add(j)
            self.pose_cache[tid] = (kxy[j].copy(), kconf[j].copy(), box_center(persons[tid]), now_ts, self._frame_index)

    def _poses_for(self, persons: Dict[int, tuple], now_ts: float) -> Dict[int, PersonPose]:
        poses: Dict[int, PersonPose] = {}
        for tid, box in persons.items():
            cached = self.pose_cache.get(tid)
            if cached is None or (now_ts - cached[3]) > POSE_STALE_SEC:
                poses[tid] = PersonPose(box=box, fresh=False)
                continue
            kps, kconf, (cx0, cy0), _, frame_idx = cached
            cx, cy = box_center(box)
            shifted = kps + np.array([cx - cx0, cy - cy0], dtype=np.float32)  # carry pose with the track
            poses[tid] = PersonPose(box=box, keypoints=shifted, kp_conf=kconf, fresh=(frame_idx == self._frame_index))
        return poses

    def _weapon_pass(self, frame: np.ndarray, raw_detections: sv.Detections, persons: Dict[int, tuple]):
        """Two-pass inspection: weapon detector on padded person crops (+ full-frame COCO weapon boxes)."""
        fh, fw = frame.shape[:2]
        ordered = sorted(persons.items(), key=lambda kv: box_wh(kv[1])[0] * box_wh(kv[1])[1], reverse=True)
        crops, offsets, inspected = [], [], []
        for tid, box in ordered[:MAX_WEAPON_CROPS]:
            x1, y1, x2, y2 = (int(v) for v in expand_box(box, WEAPON_CROP_PAD, (fw, fh)))
            inspected.append(tid)
            if x2 - x1 < 16 or y2 - y1 < 16:
                continue
            crops.append(np.ascontiguousarray(frame[y1:y2, x1:x2]))
            offsets.append((x1, y1))
        weapons: List[Tuple[tuple, str, float]] = []
        if crops:
            try:
                if self._weapon_model is not None:
                    results = self._weapon_model.predict(
                        source=crops, conf=WEAPON_CONF, imgsz=WEAPON_CROP_IMGSZ, verbose=False
                    )
                    names = self._weapon_model.names or {}
                else:
                    results = self._model.predict(
                        source=crops,
                        conf=WEAPON_CONF,
                        classes=list(COCO_WEAPON_CLASSES),
                        imgsz=WEAPON_CROP_IMGSZ,
                        verbose=False,
                    )
                    names = COCO_WEAPON_CLASSES
                for res, (ox, oy) in zip(results, offsets):
                    if res.boxes is None or len(res.boxes) == 0:
                        continue
                    for b, c, k in zip(
                        res.boxes.xyxy.cpu().numpy(),
                        res.boxes.conf.cpu().numpy(),
                        res.boxes.cls.cpu().numpy().astype(int),
                    ):
                        label = str(names.get(int(k), k)) if isinstance(names, dict) else str(k)
                        if label.lower() == "person":
                            continue
                        weapons.append(((b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy), label, float(c)))
            except Exception as exc:
                logger.warning("Weapon crop inference failed: %s", exc)
        if raw_detections is not None and len(raw_detections) > 0:
            for i in range(len(raw_detections)):
                cls_id = int(raw_detections.class_id[i])
                conf = float(raw_detections.confidence[i]) if raw_detections.confidence is not None else 0.0
                if cls_id in COCO_WEAPON_CLASSES and conf >= WEAPON_CONF:
                    weapons.append((tuple(float(v) for v in raw_detections.xyxy[i]), COCO_WEAPON_CLASSES[cls_id], conf))
        return inspected, weapons

    # ------------------------------------------------------------------ per-frame analysis
    def _analyze_frame(
        self,
        frame: np.ndarray,
        raw_detections: sv.Detections,
        detections: sv.Detections,
        geometry: dict,
        now_ts: float,
        fps: float,
    ) -> dict:
        pending: List[Tuple[str, str, int, float, str, dict]] = []
        tags: Dict[int, List[str]] = defaultdict(list)
        bag_labels: Dict[int, str] = {}
        persons: Dict[int, tuple] = {}
        person_conf: Dict[int, float] = {}
        asset_obs: List[AssetObservation] = []
        intruded_zone_ids = set()
        active_track_count = 0

        has_tracks = detections.tracker_id is not None and len(detections) > 0
        if has_tracks:
            for idx in range(len(detections)):
                raw_tid = detections.tracker_id[idx]
                if raw_tid is None:
                    continue
                active_track_count += 1
                cls_id = int(detections.class_id[idx])
                box = tuple(float(v) for v in detections.xyxy[idx])
                conf = float(detections.confidence[idx]) if detections.confidence is not None else 0.0
                if cls_id == PERSON_CLASS_ID:
                    persons[int(raw_tid)] = box
                    person_conf[int(raw_tid)] = conf
                elif cls_id in ASSET_CLASS_IDS:
                    asset_obs.append(AssetObservation(COCO_NAMES[cls_id], box_center(box)))
        person_centers = [box_center(b) for b in persons.values()]

        # ---- Pose (even frames) / weapons (odd frames): spreads the extra inference load
        need_pose = self._pose_model is not None and persons and (
            self.rule_enabled("WEAPON_DETECTED") or self.rule_enabled("FIGHTING_DETECTED")
        )
        if need_pose and self._frame_index % 2 == 0:
            self._update_pose(frame, persons, now_ts)
        poses = self._poses_for(persons, now_ts)

        if self.rule_enabled("WEAPON_DETECTED") and persons and self._frame_index % 2 == 1:
            inspected, weapons = self._weapon_pass(frame, raw_detections, persons)
            overlay = []
            for tid in inspected:
                pbox = persons[tid]
                region = expand_box(pbox, WEAPON_CROP_PAD)
                best = None
                for wbox, label, wconf in weapons:
                    if not boxes_intersect(wbox, region):
                        continue
                    pose = poses.get(tid)
                    near, dist, method = weapon_hand_check(
                        wbox, pbox, pose.keypoints if pose else None, pose.kp_conf if pose else None
                    )
                    if near and (best is None or dist < best[1]):
                        best = (label, dist, wconf, method, wbox)
                count = self.weapon_hits.update(tid, best is not None)
                if best is None:
                    continue
                overlay.append((best[4], best[0], tid))
                tags[tid].append(f"{best[0].upper()} {count}/{WEAPON_PERSISTENCE_FRAMES}")
                if count >= WEAPON_PERSISTENCE_FRAMES:
                    label, dist, wconf, method, _ = best
                    summary = (
                        f"Person #{tid} appears to be holding a {label} "
                        f"({dist:.0f}px from {'wrist' if method == 'wrist' else 'hand/arm region'}, "
                        f"{count} consecutive inspections)."
                    )
                    pending.append(
                        (
                            "WEAPON_DETECTED",
                            "HIGH",
                            tid,
                            max(wconf, person_conf.get(tid, 0.0)),
                            summary,
                            {
                                "weapon_class": label,
                                "wrist_proximity_px": round(dist, 1),
                                "tracker_id": tid,
                                "proximity_method": method,
                                "weapon_model": self._weapon_model_name,
                            },
                        )
                    )
            self._weapon_overlay = overlay
            self._weapon_overlay_ts = now_ts

        # ---- Tripwires (directional gate entry)
        crossers = set()
        gate_enabled = self.rule_enabled("UNAUTHORIZED_GATE_ENTRY")
        for tid, box in persons.items():
            cur = foot_point(box)
            prev = self.prev_foot.get(tid)
            if gate_enabled:
                for tw in geometry["tripwires"]:
                    direction = tripwire_crossing(prev, cur, tw["p1"], tw["p2"], tw["in_side"])
                    if direction is None:
                        continue
                    zone = tw["zone"]
                    crossers.add(tid)
                    self.tripwire_flash[int(zone.get("id", 0))] = (now_ts, direction)
                    tags[tid].append(f"GATE {direction}")
                    mode = zone.get("schedule_mode", "ALWAYS")
                    hours = zone.get("active_hours") or {}
                    if direction == "IN" and schedule_active(mode, hours, datetime.now()):
                        window = "" if mode == "ALWAYS" else f" during restricted hours ({hours.get('start', '18:00')}-{hours.get('end', '08:00')})"
                        summary = f"Person #{tid} crossed gate tripwire '{zone.get('name', 'Gate')}' in the ENTRY (IN) direction{window}."
                        pending.append(
                            (
                                "UNAUTHORIZED_GATE_ENTRY",
                                "HIGH",
                                tid,
                                person_conf.get(tid, 0.0),
                                summary,
                                {"zone_name": zone.get("name"), "direction": "IN", "schedule_mode": mode},
                            )
                        )
            self.prev_foot[tid] = cur

        # ---- Restricted polygons + loitering
        persons_in_zone = set()
        restricted_enabled = self.rule_enabled("RESTRICTED_ZONE_INTRUSION")
        loitering_enabled = self.rule_enabled("LOITERING_DETECTED")
        for tid, box in persons.items():
            cx, cy = box_center(box)
            foot = foot_point(box)
            if tid not in self.person_first_seen:
                self.person_first_seen[tid] = now_ts
            self.person_last_seen[tid] = now_ts
            dwell_total = now_ts - self.person_first_seen[tid]
            tags[tid].insert(0, f"{dwell_total:.1f}s")

            if restricted_enabled:
                hit = None
                for rz in geometry["restricted"]:
                    zone = rz["zone"]
                    if not schedule_active(zone.get("schedule_mode", "ALWAYS"), zone.get("active_hours"), datetime.now()):
                        continue
                    if self._point_in_polygon(rz["poly"], (cx, cy)) or self._point_in_polygon(rz["poly"], foot):
                        hit = rz
                        break
                if hit is not None:
                    persons_in_zone.add(tid)
                    consec = self.zone_consecutive_counts.get(tid, 0) + 1
                    self.zone_consecutive_counts[tid] = consec
                    self.zone_entry_timestamps.setdefault(tid, now_ts)
                    zone_dwell = now_ts - self.zone_entry_timestamps[tid]
                    if consec >= hit["min_frames"]:
                        intruded_zone_ids.add(int(hit["zone"].get("id", 0)))
                        tags[tid].append("INTRUSION")
                        zname = hit["zone"].get("name", "Restricted Zone A")
                        summary = (
                            f"Person #{tid} entered {zname} and remained for "
                            f"{max(zone_dwell, consec / 15.0):.1f}s ({consec} consecutive frames)."
                        )
                        pending.append(
                            (
                                "RESTRICTED_ZONE_INTRUSION",
                                "HIGH",
                                tid,
                                person_conf.get(tid, 0.0),
                                summary,
                                {"zone_name": zname, "consecutive_frames": consec},
                            )
                        )
                    else:
                        tags[tid].append(f"ZONE {consec}/{hit['min_frames']}f")

            if loitering_enabled and dwell_total >= self.loiter_threshold_sec:
                tags[tid].append("LOITERING")
                summary = (
                    f"Person #{tid} remained in the monitored scene for "
                    f"{dwell_total:.1f}s (threshold: {self.loiter_threshold_sec:.0f}s)."
                )
                pending.append(
                    ("LOITERING_DETECTED", "MEDIUM", tid, person_conf.get(tid, 0.0), summary, {"dwell_seconds": round(dwell_total, 1)})
                )

        for tracked_pid in list(self.zone_consecutive_counts.keys()):
            if tracked_pid not in persons_in_zone:
                self.zone_consecutive_counts[tracked_pid] = 0
                self.zone_entry_timestamps.pop(tracked_pid, None)

        # ---- Unattended bags
        if has_tracks and self.rule_enabled("UNATTENDED_OBJECT"):
            for idx in range(len(detections)):
                cls_id = int(detections.class_id[idx])
                raw_tid = detections.tracker_id[idx]
                if raw_tid is None or cls_id not in BAG_CLASS_NAMES:
                    continue
                tid = int(raw_tid)
                conf = float(detections.confidence[idx]) if detections.confidence is not None else 0.0
                cx, cy = box_center(tuple(float(v) for v in detections.xyxy[idx]))
                bag_name = BAG_CLASS_NAMES[cls_id]
                self.bag_last_seen[tid] = now_ts
                min_dist = min((math.hypot(cx - px, cy - py) for (px, py) in person_centers), default=float("inf"))
                if min_dist > self.unattended_distance_px:
                    self.bag_unattended_since.setdefault(tid, now_ts)
                    unattended_sec = now_ts - self.bag_unattended_since[tid]
                    if unattended_sec >= self.unattended_threshold_sec:
                        dist_label = (
                            "no person in scene" if math.isinf(min_dist) else f"nearest person {min_dist:.0f}px away"
                        )
                        summary = (
                            f"Unattended {bag_name.lower()} #{tid} detected for "
                            f"{unattended_sec:.1f}s ({dist_label}, threshold >180px)."
                        )
                        pending.append(
                            ("UNATTENDED_OBJECT", "HIGH", tid, conf, summary, {"object_class": bag_name.lower()})
                        )
                        bag_labels[tid] = f"#{tid} {bag_name} {conf:.0%} [UNATTENDED {unattended_sec:.1f}s]"
                    else:
                        bag_labels[tid] = f"#{tid} {bag_name} {conf:.0%} [Alone {unattended_sec:.1f}s]"
                else:
                    self.bag_unattended_since.pop(tid, None)
                    bag_labels[tid] = f"#{tid} {bag_name} {conf:.0%} [Attended]"

        # ---- Protected asset zones (theft)
        if self.rule_enabled("THEFT_DETECTED"):
            for zid, mon in self.asset_monitors.items():
                for ev in mon.update(now_ts, asset_obs, persons, crossers):
                    self.asset_alarm_until[zid] = now_ts + 4.0
                    suspect = int(ev["suspect_tracker_id"])
                    how = {
                        "crossed_tripwire": "crossed a gate tripwire",
                        "moved_away": "moved away from the zone",
                        "left_camera_view": "left the camera view",
                    }.get(ev["exit_mode"], ev["exit_mode"])
                    summary = (
                        f"Protected {ev['missing_asset']} disappeared from '{ev['zone_name']}' and person #{suspect} "
                        f"(last near the zone) {how} {ev['seconds_since_removal']:.1f}s later."
                    )
                    pending.append(
                        (
                            "THEFT_DETECTED",
                            "HIGH",
                            suspect,
                            max(person_conf.get(suspect, 0.0), 0.6),
                            summary,
                            {
                                "zone_name": ev["zone_name"],
                                "missing_asset": ev["missing_asset"],
                                "suspect_tracker_id": suspect,
                                "exit_mode": ev["exit_mode"],
                            },
                        )
                    )

        # ---- Fighting / assault (pose kinematics)
        if self.rule_enabled("FIGHTING_DETECTED") and self._pose_model is not None and persons:
            for ev in self.fight_detector.update(now_ts, poses, fps=fps if fps > 0 else 24.0):
                ti, tj = ev["involved_trackers"]
                for t in (ti, tj):
                    tags[t].append("FIGHT")
                summary = (
                    f"Possible physical altercation between person #{ti} and person #{tj} "
                    f"(peak wrist speed {ev['peak_wrist_velocity']:.1f} body-heights/s, "
                    f"{ev['altercation_frames']} violent frames in 1.5s; signals: {', '.join(ev['signals'])})."
                )
                pending.append(
                    (
                        "FIGHTING_DETECTED",
                        "HIGH",
                        ti,
                        max(person_conf.get(ti, 0.0), person_conf.get(tj, 0.0)),
                        summary,
                        {
                            "involved_trackers": [ti, tj],
                            "peak_wrist_velocity": ev["peak_wrist_velocity"],
                            "interaction_type": ev["interaction_type"],
                            "signals": ev["signals"],
                        },
                    )
                )

        # ---- Labels in detection order (Supervision LabelAnnotator contract)
        labels: List[str] = []
        for idx in range(len(detections)):
            cls_id = int(detections.class_id[idx])
            raw_tid = detections.tracker_id[idx] if detections.tracker_id is not None else None
            conf = float(detections.confidence[idx]) if detections.confidence is not None else 0.0
            name = COCO_NAMES.get(cls_id, f"Class {cls_id}").title()
            if raw_tid is None:
                labels.append(f"{name} {conf:.0%}")
                continue
            tid = int(raw_tid)
            if cls_id == PERSON_CLASS_ID:
                labels.append(f"#{tid} Person {conf:.0%} [{' | '.join(tags[tid])}]")
            elif tid in bag_labels:
                labels.append(bag_labels[tid])
            else:
                labels.append(f"#{tid} {name} {conf:.0%}")

        return {
            "pending": pending,
            "labels": labels,
            "active_tracks": active_track_count,
            "intruded_zone_ids": intruded_zone_ids,
            "poses": poses,
        }

    # ------------------------------------------------------------------ rendering
    @staticmethod
    def _draw_tag(img: np.ndarray, text: str, org: Tuple[int, int], color: Tuple[int, int, int], scale: float = 0.5) -> None:
        x, y = int(org[0]), max(22, int(org[1]))
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
        x = max(0, min(x, img.shape[1] - tw - 14))
        cv2.rectangle(img, (x, y - th - 10), (x + tw + 14, y + 2), color, -1)
        cv2.putText(img, text, (x + 7, y - 4), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 2, cv2.LINE_AA)

    def _annotate(
        self,
        frame: np.ndarray,
        detections: sv.Detections,
        analysis: dict,
        geometry: dict,
        box_annotator,
        label_annotator,
        now_ts: float,
    ) -> np.ndarray:
        annotated = frame.copy()

        # 1. Restricted polygons
        if self.rule_enabled("RESTRICTED_ZONE_INTRUSION"):
            for rz in geometry["restricted"]:
                alarm = int(rz["zone"].get("id", 0)) in analysis["intruded_zone_ids"]
                color = COLOR_ALARM if alarm else COLOR_RESTRICTED
                overlay = annotated.copy()
                cv2.fillPoly(overlay, [rz["poly"]], color)
                alpha = 0.18 if alarm else 0.11
                cv2.addWeighted(overlay, alpha, annotated, 1.0 - alpha, 0, annotated)
                cv2.polylines(annotated, [rz["poly"]], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)
                title = str(rz["zone"].get("name", "Restricted Zone A")).upper()
                self._draw_tag(
                    annotated,
                    f"{title} - INTRUSION!" if alarm else title,
                    (int(rz["poly"][0][0]), int(rz["poly"][0][1]) - 8),
                    color,
                    0.52,
                )

        # 2. Protected asset zones (emerald)
        if self.rule_enabled("THEFT_DETECTED"):
            for a in geometry["assets"]:
                zid = int(a["zone"].get("id", 0))
                mon = self.asset_monitors.get(zid)
                alarm = self.asset_alarm_until.get(zid, 0.0) > now_ts
                color = COLOR_ALARM if alarm else COLOR_ASSET
                overlay = annotated.copy()
                cv2.fillPoly(overlay, [a["poly"]], color)
                cv2.addWeighted(overlay, 0.14, annotated, 0.86, 0, annotated)
                cv2.polylines(annotated, [a["poly"]], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)
                if mon is None:
                    state = ""
                elif mon.state == "ARMED":
                    state = f" [ARMED {len(mon.baseline)} item{'s' if len(mon.baseline) != 1 else ''}]"
                else:
                    state = f" [{mon.state}]"
                label = "THEFT ALERT" if alarm else f"PROTECTED ASSET: {a['zone'].get('name', '')}{state}"
                self._draw_tag(annotated, label, (int(a["poly"][0][0]), int(a["poly"][0][1]) - 8), color, 0.48)

        # 3. Directional tripwires (amber line + cyan arrow toward the ENTRY side)
        if self.rule_enabled("UNAUTHORIZED_GATE_ENTRY"):
            for tw in geometry["tripwires"]:
                zid = int(tw["zone"].get("id", 0))
                p1 = (int(tw["p1"][0]), int(tw["p1"][1]))
                p2 = (int(tw["p2"][0]), int(tw["p2"][1]))
                flash = self.tripwire_flash.get(zid)
                crossed_in = flash is not None and flash[1] == "IN" and (now_ts - flash[0]) < 1.5
                color = COLOR_ALARM if crossed_in else COLOR_TRIPWIRE
                cv2.line(annotated, p1, p2, color, 3, cv2.LINE_AA)
                for p in (p1, p2):
                    cv2.circle(annotated, p, 6, color, -1, cv2.LINE_AA)
                mx, my = (p1[0] + p2[0]) // 2, (p1[1] + p2[1]) // 2
                nx, ny = tripwire_normal(tw["p1"], tw["p2"], tw["in_side"])
                tip = (int(mx + 46 * nx), int(my + 46 * ny))
                cv2.arrowedLine(annotated, (mx, my), tip, COLOR_TRIPWIRE_ARROW, 3, cv2.LINE_AA, tipLength=0.35)
                cv2.putText(annotated, "ENTRY (IN)", (tip[0] + 6, tip[1] + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                            COLOR_TRIPWIRE_ARROW, 2, cv2.LINE_AA)
                self._draw_tag(
                    annotated,
                    f"GATE TRIPWIRE [ENTRY GUARD] {tw['zone'].get('name', '')}".strip(),
                    (min(p1[0], p2[0]), min(p1[1], p2[1]) - 10),
                    color,
                    0.46,
                )

        # 4. Tracked boxes + labels
        if len(detections) > 0:
            annotated = box_annotator.annotate(scene=annotated, detections=detections)
            labels = analysis["labels"]
            if len(labels) == len(detections):
                annotated = label_annotator.annotate(scene=annotated, detections=detections, labels=labels)

        # 5. Wrist keypoints (pose) for situational awareness
        for pose in analysis["poses"].values():
            if pose.keypoints is None:
                continue
            for idx in (9, 10):
                if pose.kp_conf is not None and float(pose.kp_conf[idx]) < 0.3:
                    continue
                x, y = pose.keypoints[idx]
                if x > 0 or y > 0:
                    cv2.circle(annotated, (int(x), int(y)), 5, (255, 0, 255), -1, cv2.LINE_AA)

        # 6. Weapon boxes from the latest crop pass
        if self._weapon_overlay and (now_ts - self._weapon_overlay_ts) < 0.4:
            for wbox, label, tid in self._weapon_overlay:
                x1, y1, x2, y2 = (int(v) for v in wbox)
                cv2.rectangle(annotated, (x1, y1), (x2, y2), COLOR_WEAPON, 3)
                self._draw_tag(annotated, f"WEAPON: {label} #{tid}", (x1, y1 - 6), COLOR_WEAPON, 0.45)
        return annotated

    # ------------------------------------------------------------------ main loop
    def _run_loop(self, stop_event: Optional[threading.Event] = None) -> None:
        if stop_event is None:
            stop_event = self._current_stop_event

        cap: Optional[cv2.VideoCapture] = None
        buffered_first_frame: Optional[np.ndarray] = None
        frame: Optional[np.ndarray] = None
        annotated: Optional[np.ndarray] = None
        try:
            model = self._load_model()
            self._load_aux_models()
            if stop_event.is_set():
                return

            cap, buffered_first_frame, is_local_file, resolved_cam_idx = self._open_video_capture(
                self._source,
                stop_event=stop_event,
            )
            self._active_cap = cap

            if stop_event.is_set():
                return

            if cap is None or buffered_first_frame is None:
                if self._source.isdigit():
                    probed_desc = (
                        "Probed webcam indices 0, 1, 2 across CAP_MSMF, CAP_ANY, and CAP_DSHOW."
                        if int(self._source) == 0
                        else f"Probed webcam index {self._source} across CAP_MSMF, CAP_ANY, and CAP_DSHOW."
                    )
                    err_msg = "Camera unavailable - check index or Windows Camera Privacy settings"
                    hint_msg = (
                        "Enable Windows Settings > Privacy & security > Camera for desktop apps, "
                        "close other camera apps, or upload an MP4 video."
                    )
                else:
                    probed_desc = f"Requested video source: {self._source}"
                    err_msg = f"Video source unavailable - unable to read frames from '{self._display_source}'"
                    hint_msg = "Verify the uploaded MP4 file or RTSP network camera URL and try again."

                logger.error("%s (%s)", err_msg, probed_desc)
                self._publish_status_frame(
                    title=err_msg,
                    subtitle=probed_desc,
                    hint=hint_msg,
                    is_error=True,
                )
                with self._state_lock:
                    self._last_error = err_msg
                    self.running = False
                return

            if resolved_cam_idx is not None:
                with self._state_lock:
                    self._display_source = f"Webcam {resolved_cam_idx}"

            native_fps = cap.get(cv2.CAP_PROP_FPS)
            if not native_fps or math.isnan(native_fps) or native_fps <= 1.0 or native_fps > 120.0:
                native_fps = 24.0
            target_frame_interval = 1.0 / min(max(native_fps, 20.0), 30.0)

            tracker = sv.ByteTrack()
            box_annotator = sv.BoxAnnotator(thickness=2)
            label_annotator = sv.LabelAnnotator(text_scale=0.5, text_thickness=1, text_padding=5)

            cached_wh: Tuple[int, int] = (0, 0)
            geometry: Optional[dict] = None
            geometry_version = -1

            ema_fps = 0.0
            prev_loop_ts = time.monotonic()

            # Decouple 25-30 FPS capture/display from CPU-bound YOLO/Pose/Weapon inference
            slot_lock = threading.Lock()
            frame_ready = threading.Event()
            pending_job: Optional[tuple] = None
            reset_requested = False
            latest_detections = sv.Detections.empty()
            latest_analysis: dict = {
                "intruded_zone_ids": set(),
                "labels": [],
                "poses": {},
                "active_tracks": 0,
                "pending": [],
            }
            inf_ema_fps = 0.0

            def _inference_worker() -> None:
                nonlocal pending_job, reset_requested, latest_detections, latest_analysis, inf_ema_fps
                worker_box_ann = sv.BoxAnnotator(thickness=2)
                worker_lbl_ann = sv.LabelAnnotator(text_scale=0.5, text_thickness=1, text_padding=5)
                prev_inf_ts = time.monotonic()
                while not stop_event.is_set():
                    frame_ready.wait(timeout=0.2)
                    if stop_event.is_set():
                        break
                    with slot_lock:
                        job = pending_job
                        pending_job = None
                        do_reset = reset_requested
                        reset_requested = False
                        frame_ready.clear()

                    if do_reset:
                        tracker.reset()
                        self._reset_tracking_state()
                        with slot_lock:
                            latest_detections = sv.Detections.empty()
                            latest_analysis = {
                                "intruded_zone_ids": set(),
                                "labels": [],
                                "poses": {},
                                "active_tracks": 0,
                                "pending": [],
                            }

                    if job is None:
                        continue

                    inf_frame, inf_geom, inf_ts = job
                    try:
                        self._frame_index += 1
                        results = model.predict(
                            source=inf_frame,
                            conf=0.30,
                            classes=MONITORED_CLASSES,
                            imgsz=640,
                            verbose=False,
                        )[0]
                        raw_det = sv.Detections.from_ultralytics(results)
                        det = tracker.update_with_detections(raw_det)

                        inf_now = time.monotonic()
                        inf_dt = max(inf_now - prev_inf_ts, 1e-4)
                        prev_inf_ts = inf_now
                        inst_inf = 1.0 / inf_dt
                        inf_ema_fps = inst_inf if inf_ema_fps == 0.0 else (0.8 * inf_ema_fps + 0.2 * inst_inf)

                        anal = self._analyze_frame(inf_frame, raw_det, det, inf_geom, inf_ts, inf_ema_fps)
                        self._prune_stale_state(inf_ts)

                        if anal["pending"]:
                            snap = self._annotate(
                                inf_frame, det, anal, inf_geom, worker_box_ann, worker_lbl_ann, inf_ts
                            )
                            for rule_type, severity, tid, conf, summary, meta in anal["pending"]:
                                self._maybe_trigger_alert(
                                    rule_type=rule_type,
                                    severity=severity,
                                    tracker_id=tid,
                                    confidence=conf,
                                    summary=summary,
                                    now_ts=inf_ts,
                                    annotated_frame=snap,
                                    metadata=meta,
                                )

                        with slot_lock:
                            latest_detections = det
                            latest_analysis = anal
                    except Exception as exc:
                        logger.warning("Async inference worker error: %s", exc)

            inf_thread = threading.Thread(target=_inference_worker, name="gv-inference", daemon=True)
            inf_thread.start()

            try:
                while not stop_event.is_set():
                    frame_start_ts = time.monotonic()
                    if buffered_first_frame is not None:
                        ret, frame = True, buffered_first_frame
                        buffered_first_frame = None
                    else:
                        ret, frame = cap.read()

                    if not ret or frame is None:
                        if is_local_file:
                            # Seamlessly loop uploaded MP4 test video for continuous inspection & post-trigger buffer
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            with slot_lock:
                                pending_job = None
                                reset_requested = True
                            frame_ready.set()
                            continue
                        else:
                            logger.warning("Video stream ended or failed reading frame from %s", self._source)
                            break

                    h, w = frame.shape[:2]
                    # Downscale oversized 4K/1080p frames slightly for responsive real-time CPU/GPU inference
                    if w > 1280:
                        scale = 1280.0 / float(w)
                        frame = cv2.resize(
                            frame,
                            (1280, max(2, int(round(h * scale)))),
                            interpolation=cv2.INTER_AREA,
                        )
                        h, w = frame.shape[:2]

                    with self._zones_lock:
                        zones_version = self._zones_version
                        zone_defs = list(self._zone_defs)
                    if (w, h) != cached_wh or geometry is None or zones_version != geometry_version:
                        cached_wh = (w, h)
                        geometry_version = zones_version
                        geometry = self._build_geometry(zone_defs, w, h)

                    now_ts = time.monotonic()
                    with slot_lock:
                        pending_job = (frame.copy(), geometry, now_ts)
                        cur_detections = latest_detections
                        cur_analysis = latest_analysis
                        cur_inf_fps = inf_ema_fps
                    frame_ready.set()

                    annotated = self._annotate(
                        frame, cur_detections, cur_analysis, geometry, box_annotator, label_annotator, now_ts
                    )
                    active_track_count = cur_analysis["active_tracks"]

                    # Compute smoothed display FPS & render compact top-left telemetry HUD
                    loop_now = time.monotonic()
                    dt = max(loop_now - prev_loop_ts, 1e-4)
                    prev_loop_ts = loop_now
                    inst_fps = 1.0 / dt
                    ema_fps = inst_fps if ema_fps == 0.0 else (0.85 * ema_fps + 0.15 * inst_fps)

                    hud_text = (
                        f"GUARDVISION LIVE | {self._display_source} | "
                        f"{ema_fps:.1f} FPS (AI {cur_inf_fps:.1f} Hz) | Tracks: {active_track_count} | "
                        f"Pose: {'ON' if self._pose_model is not None else 'OFF'}"
                    )
                    (hw, hh), _ = cv2.getTextSize(hud_text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
                    cv2.rectangle(annotated, (12, 12), (26 + hw, 26 + hh), (15, 23, 42), -1)
                    cv2.putText(
                        annotated,
                        hud_text,
                        (19, 19 + hh),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (248, 250, 252),
                        1,
                        cv2.LINE_AA,
                    )

                    # Feed pre/post circular clip buffer (15 FPS RGB) + temporal keyframe capture
                    self.clip_recorder.add_frame(annotated)

                    ok, jpg_buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                    if ok:
                        with self._frame_lock:
                            self._latest_jpeg = jpg_buf.tobytes()
                            self._frame_seq += 1

                    with self._state_lock:
                        self._fps = ema_fps
                        self._active_tracks = active_track_count

                    # Pace capture/display loop to smooth real-time cadence (20-30 FPS)
                    elapsed = time.monotonic() - frame_start_ts
                    sleep_rem = target_frame_interval - elapsed
                    if sleep_rem > 0.002:
                        stop_event.wait(timeout=sleep_rem)
            finally:
                frame_ready.set()
                inf_thread.join(timeout=2.0)

        except Exception as exc:
            logger.exception("Unhandled error in VideoMonitorService loop: %s", exc)
            err_text = f"Stream error: {exc}"
            self._publish_status_frame(
                title="Camera unavailable - check index or Windows Camera Privacy settings",
                subtitle=err_text,
                is_error=True,
            )
            with self._state_lock:
                self._last_error = err_text
        finally:
            buffered_first_frame = None
            frame = None
            annotated = None
            self._active_cap = None
            if cap is not None:
                try:
                    cap.release()
                    logger.info("Released video capture handle for '%s'.", self._display_source)
                except Exception:
                    pass
                cap = None
            try:
                cv2.destroyAllWindows()
            except Exception:
                pass
            gc.collect()
            self.clip_recorder.flush_active_jobs()
            if stop_event is self._current_stop_event:
                with self._state_lock:
                    self.running = False
                    self._fps = 0.0
                    self._active_tracks = 0
