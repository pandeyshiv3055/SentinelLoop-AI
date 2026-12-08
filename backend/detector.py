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

from backend.clip_recorder import ClipRecorder
from backend.database import SessionLocal
from backend.models import Alert
from backend.schemas import AlertResponse

logger = logging.getLogger(__name__)

DEFAULT_NORMALIZED_ZONE: List[Tuple[float, float]] = [
    (0.45, 0.20),
    (0.95, 0.20),
    (0.95, 0.90),
    (0.45, 0.90),
]

PERSON_CLASS_ID = 0
BAG_CLASS_NAMES: Dict[int, str] = {
    24: "Backpack",
    28: "Suitcase",
}
MONITORED_CLASSES: List[int] = [PERSON_CLASS_ID, 24, 28]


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
    cap = None
    try:
        cap = cv2.VideoCapture(cleaned)
        if cap is not None and cap.isOpened():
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
    Threaded real-time YOLO + ByteTrack + PolygonZone anomaly detection service.
    Implements:
      1. RESTRICTED_ZONE_INTRUSION (High): person inside polygon >= 5 consecutive frames
      2. LOITERING_DETECTED (Medium): person visible > loiter_threshold_sec (default 10s)
      3. UNATTENDED_OBJECT (High): backpack/suitcase > 8s with all persons > 180px away
    Enforces a 20-second cooldown per (rule_type, tracker_id).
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

        # Rule state dictionaries
        self.zone_consecutive_counts: Dict[int, int] = {}
        self.zone_entry_timestamps: Dict[int, float] = {}
        self.person_first_seen: Dict[int, float] = {}
        self.person_last_seen: Dict[int, float] = {}
        self.bag_unattended_since: Dict[int, float] = {}
        self.bag_last_seen: Dict[int, float] = {}
        self.last_alert_time: Dict[Tuple[str, int], float] = {}

        # Latest MJPEG frame buffer
        self._frame_lock = threading.Lock()
        self._latest_jpeg: Optional[bytes] = None
        self._frame_seq: int = 0

    def _reset_tracking_state(self) -> None:
        self.zone_consecutive_counts.clear()
        self.zone_entry_timestamps.clear()
        self.person_first_seen.clear()
        self.person_last_seen.clear()
        self.bag_unattended_since.clear()
        self.bag_last_seen.clear()
        self.last_alert_time.clear()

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
            return {
                "running": active,
                "source": self._source,
                "fps": round(self._fps, 1) if active else 0.0,
                "active_tracks": self._active_tracks if active else 0,
                "loiter_seconds": self.loiter_threshold_sec,
                "error": self._last_error,
            }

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
    ) -> None:
        cooldown_key = (rule_type, int(tracker_id))
        last_ts = self.last_alert_time.get(cooldown_key)
        if last_ts is not None and (now_ts - last_ts) < self.cooldown_seconds:
            return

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
            return
        finally:
            db.close()

        logger.info(
            "Triggered %s [%s] for tracker #%s -> Alert #%s",
            rule_type,
            severity,
            tracker_id,
            alert_id,
        )
        self._emit_event("NEW_ALERT", alert_payload)
        self.clip_recorder.start_clip_recording(
            alert_id=alert_id,
            trigger_bgr=annotated_frame,
            on_clip_ready=self._handle_clip_ready,
        )

    def _prune_stale_state(self, now_ts: float, stale_after: float = 5.0) -> None:
        stale_persons = [
            tid for tid, seen_ts in self.person_last_seen.items() if (now_ts - seen_ts) > stale_after
        ]
        for tid in stale_persons:
            self.person_last_seen.pop(tid, None)
            self.person_first_seen.pop(tid, None)
            self.zone_consecutive_counts.pop(tid, None)
            self.zone_entry_timestamps.pop(tid, None)

        stale_bags = [
            tid for tid, seen_ts in self.bag_last_seen.items() if (now_ts - seen_ts) > stale_after
        ]
        for tid in stale_bags:
            self.bag_last_seen.pop(tid, None)
            self.bag_unattended_since.pop(tid, None)

    @staticmethod
    def _point_in_polygon(polygon_px: np.ndarray, pt: Tuple[float, float]) -> bool:
        return cv2.pointPolygonTest(polygon_px, (float(pt[0]), float(pt[1])), False) >= 0

    def _run_loop(self, stop_event: Optional[threading.Event] = None) -> None:
        if stop_event is None:
            stop_event = self._current_stop_event

        cap: Optional[cv2.VideoCapture] = None
        buffered_first_frame: Optional[np.ndarray] = None
        frame: Optional[np.ndarray] = None
        annotated: Optional[np.ndarray] = None
        try:
            model = self._load_model()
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
            target_frame_interval = 1.0 / min(max(native_fps, 15.0), 30.0)

            tracker = sv.ByteTrack()
            box_annotator = sv.BoxAnnotator(thickness=2)
            label_annotator = sv.LabelAnnotator(text_scale=0.5, text_thickness=1, text_padding=5)

            cached_wh: Tuple[int, int] = (0, 0)
            polygon_px: Optional[np.ndarray] = None
            polygon_zone: Optional[sv.PolygonZone] = None

            ema_fps = 0.0
            prev_loop_ts = time.monotonic()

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
                        tracker.reset()
                        self._reset_tracking_state()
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

                if (w, h) != cached_wh or polygon_px is None:
                    cached_wh = (w, h)
                    polygon_px = np.array(
                        [[int(round(nx * w)), int(round(ny * h))] for nx, ny in self.normalized_zone],
                        dtype=np.int32,
                    )
                    polygon_zone = sv.PolygonZone(polygon=polygon_px)

                now_ts = time.monotonic()

                # Run YOLO inference on monitored classes (person=0, backpack=24, suitcase=28)
                results = model.predict(
                    source=frame,
                    conf=0.30,
                    classes=MONITORED_CLASSES,
                    verbose=False,
                )[0]
                detections = sv.Detections.from_ultralytics(results)
                detections = tracker.update_with_detections(detections)

                # Evaluate PolygonZone membership via Supervision + center/foot check
                zone_mask = (
                    polygon_zone.trigger(detections=detections)
                    if (polygon_zone is not None and len(detections) > 0)
                    else np.zeros(len(detections), dtype=bool)
                )

                active_track_count = 0
                person_centers: List[Tuple[float, float]] = []
                persons_in_zone_this_frame = set()
                any_zone_intrusion_active = False

                # Pending anomaly alerts discovered on this frame (triggered right after annotation)
                pending_alerts: List[Tuple[str, str, int, float, str]] = []
                labels: List[str] = []

                has_tracks = detections.tracker_id is not None and len(detections) > 0

                if has_tracks:
                    # First pass: collect all person centers for unattended-bag distance checks
                    for idx in range(len(detections)):
                        cls_id = int(detections.class_id[idx])
                        tid = detections.tracker_id[idx]
                        if tid is None:
                            continue
                        active_track_count += 1
                        x1, y1, x2, y2 = detections.xyxy[idx]
                        cx = 0.5 * float(x1 + x2)
                        cy = 0.5 * float(y1 + y2)
                        if cls_id == PERSON_CLASS_ID:
                            person_centers.append((cx, cy))

                    # Second pass: evaluate the 3 anomaly rules and build rich detection labels
                    for idx in range(len(detections)):
                        cls_id = int(detections.class_id[idx])
                        raw_tid = detections.tracker_id[idx]
                        conf = float(detections.confidence[idx]) if detections.confidence is not None else 0.0
                        x1, y1, x2, y2 = detections.xyxy[idx]
                        cx = 0.5 * float(x1 + x2)
                        cy = 0.5 * float(y1 + y2)
                        foot_pt = (cx, float(y2))

                        if raw_tid is None:
                            labels.append(f"Obj {conf:.0%}")
                            continue

                        tid = int(raw_tid)

                        if cls_id == PERSON_CLASS_ID:
                            # Track visibility duration for Rule 2 (Loitering)
                            if tid not in self.person_first_seen:
                                self.person_first_seen[tid] = now_ts
                            self.person_last_seen[tid] = now_ts
                            dwell_total = now_ts - self.person_first_seen[tid]

                            # Check Rule 1 (Restricted Zone Intrusion): polygon trigger OR center/foot inside
                            inside_zone = bool(zone_mask[idx]) or self._point_in_polygon(
                                polygon_px, (cx, cy)
                            ) or self._point_in_polygon(polygon_px, foot_pt)

                            status_tags: List[str] = [f"{dwell_total:.1f}s"]

                            if inside_zone:
                                persons_in_zone_this_frame.add(tid)
                                prev_frames = self.zone_consecutive_counts.get(tid, 0)
                                consec_frames = prev_frames + 1
                                self.zone_consecutive_counts[tid] = consec_frames
                                if tid not in self.zone_entry_timestamps:
                                    self.zone_entry_timestamps[tid] = now_ts
                                zone_dwell = now_ts - self.zone_entry_timestamps[tid]

                                if consec_frames >= self.zone_consecutive_threshold:
                                    any_zone_intrusion_active = True
                                    status_tags.append("INTRUSION")
                                    summary = (
                                        f"Person #{tid} entered Restricted Zone A and remained for "
                                        f"{max(zone_dwell, consec_frames / 15.0):.1f}s "
                                        f"({consec_frames} consecutive frames)."
                                    )
                                    pending_alerts.append(
                                        ("RESTRICTED_ZONE_INTRUSION", "HIGH", tid, conf, summary)
                                    )
                                else:
                                    status_tags.append(f"ZONE {consec_frames}/{self.zone_consecutive_threshold}f")
                            else:
                                self.zone_consecutive_counts[tid] = 0
                                self.zone_entry_timestamps.pop(tid, None)

                            # Evaluate Rule 2 (Loitering > loiter_threshold_sec)
                            if dwell_total >= self.loiter_threshold_sec:
                                status_tags.append("LOITERING")
                                summary = (
                                    f"Person #{tid} remained in the monitored scene for "
                                    f"{dwell_total:.1f}s (threshold: {self.loiter_threshold_sec:.0f}s)."
                                )
                                pending_alerts.append(
                                    ("LOITERING_DETECTED", "MEDIUM", tid, conf, summary)
                                )

                            labels.append(f"#{tid} Person {conf:.0%} [{' | '.join(status_tags)}]")

                        elif cls_id in BAG_CLASS_NAMES:
                            bag_name = BAG_CLASS_NAMES[cls_id]
                            self.bag_last_seen[tid] = now_ts

                            if person_centers:
                                min_dist = min(
                                    math.hypot(cx - px, cy - py) for (px, py) in person_centers
                                )
                            else:
                                min_dist = float("inf")

                            if min_dist > self.unattended_distance_px:
                                if tid not in self.bag_unattended_since:
                                    self.bag_unattended_since[tid] = now_ts
                                unattended_sec = now_ts - self.bag_unattended_since[tid]

                                if unattended_sec >= self.unattended_threshold_sec:
                                    dist_label = (
                                        "no person in scene"
                                        if math.isinf(min_dist)
                                        else f"nearest person {min_dist:.0f}px away"
                                    )
                                    summary = (
                                        f"Unattended {bag_name.lower()} #{tid} detected for "
                                        f"{unattended_sec:.1f}s ({dist_label}, threshold >180px)."
                                    )
                                    pending_alerts.append(
                                        ("UNATTENDED_OBJECT", "HIGH", tid, conf, summary)
                                    )
                                    labels.append(
                                        f"#{tid} {bag_name} {conf:.0%} [UNATTENDED {unattended_sec:.1f}s]"
                                    )
                                else:
                                    labels.append(
                                        f"#{tid} {bag_name} {conf:.0%} [Alone {unattended_sec:.1f}s]"
                                    )
                            else:
                                # Owner is within 180px -> reset unattended timer
                                self.bag_unattended_since.pop(tid, None)
                                labels.append(f"#{tid} {bag_name} {conf:.0%} [Attended]")
                        else:
                            labels.append(f"#{tid} Class {cls_id} {conf:.0%}")

                # Reset consecutive zone counts for any person not inside the polygon on this frame
                for tracked_pid in list(self.zone_consecutive_counts.keys()):
                    if tracked_pid not in persons_in_zone_this_frame:
                        self.zone_consecutive_counts[tracked_pid] = 0
                        self.zone_entry_timestamps.pop(tracked_pid, None)

                self._prune_stale_state(now_ts)

                # Render detection overlays onto a copy of the frame
                annotated = frame.copy()

                # 1. Draw Restricted Zone polygon overlay + border
                zone_overlay = annotated.copy()
                zone_color = (38, 38, 220) if any_zone_intrusion_active else (37, 99, 235)
                cv2.fillPoly(zone_overlay, [polygon_px], zone_color)
                cv2.addWeighted(zone_overlay, 0.18 if any_zone_intrusion_active else 0.11, annotated, 0.82 if any_zone_intrusion_active else 0.89, 0, annotated)
                cv2.polylines(annotated, [polygon_px], isClosed=True, color=zone_color, thickness=2, lineType=cv2.LINE_AA)

                zx, zy = int(polygon_px[0][0]), max(24, int(polygon_px[0][1]) - 8)
                zone_title = (
                    "RESTRICTED ZONE A - INTRUSION!"
                    if any_zone_intrusion_active
                    else "RESTRICTED ZONE A"
                )
                (tw, th), _ = cv2.getTextSize(zone_title, cv2.FONT_HERSHEY_SIMPLEX, 0.52, 2)
                cv2.rectangle(annotated, (zx, zy - th - 10), (zx + tw + 14, zy + 2), zone_color, -1)
                cv2.putText(
                    annotated,
                    zone_title,
                    (zx + 7, zy - 4),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.52,
                    (255, 255, 255),
                    2,
                    cv2.LINE_AA,
                )

                # 2. Draw tracked bounding boxes and labels with Supervision
                if len(detections) > 0:
                    annotated = box_annotator.annotate(scene=annotated, detections=detections)
                    if len(labels) == len(detections):
                        annotated = label_annotator.annotate(
                            scene=annotated,
                            detections=detections,
                            labels=labels,
                        )

                # 3. Compute smoothed FPS & render compact top-left telemetry HUD
                loop_now = time.monotonic()
                dt = max(loop_now - prev_loop_ts, 1e-4)
                prev_loop_ts = loop_now
                inst_fps = 1.0 / dt
                ema_fps = inst_fps if ema_fps == 0.0 else (0.85 * ema_fps + 0.15 * inst_fps)

                hud_text = (
                    f"GUARDVISION LIVE | {self._display_source} | "
                    f"{ema_fps:.1f} FPS | Tracks: {active_track_count}"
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

                # 4. Feed pre/post circular clip buffer (15 FPS RGB)
                self.clip_recorder.add_frame(annotated)

                # 5. Fire any triggered alerts (after frame is annotated so thumbnail shows full evidence)
                for rule_type, severity, tid, conf, summary in pending_alerts:
                    self._maybe_trigger_alert(
                        rule_type=rule_type,
                        severity=severity,
                        tracker_id=tid,
                        confidence=conf,
                        summary=summary,
                        now_ts=now_ts,
                        annotated_frame=annotated,
                    )

                # 6. Update status & MJPEG output buffer
                ok, jpg_buf = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
                if ok:
                    with self._frame_lock:
                        self._latest_jpeg = jpg_buf.tobytes()
                        self._frame_seq += 1

                with self._state_lock:
                    self._fps = ema_fps
                    self._active_tracks = active_track_count

                # Pace local MP4 files so real-time durations (10s loitering, 8s unattended) stay accurate
                if is_local_file:
                    elapsed = time.monotonic() - frame_start_ts
                    sleep_rem = target_frame_interval - elapsed
                    if sleep_rem > 0.002:
                        stop_event.wait(timeout=sleep_rem)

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
