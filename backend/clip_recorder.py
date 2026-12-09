import asyncio
import collections
import logging
import os
import threading
import time
from typing import Callable, Deque, Dict, List, Optional, Tuple

import cv2
import imageio
import numpy as np

logger = logging.getLogger(__name__)

# Chronological keyframe offsets (seconds relative to the trigger) sent to the VLM as a numbered grid.
KEYFRAME_OFFSETS: Tuple[float, ...] = (-3.0, -1.5, 0.0, 1.5, 3.0)
KEYFRAME_LABELS: Tuple[str, ...] = ("[1] t-3.0s", "[2] t-1.5s", "[3] t0 TRIGGER", "[4] t+1.5s", "[5] t+3.0s")
KEYFRAME_TTL_SEC = 600.0
MAX_KEYFRAME_SETS = 48
KEYFRAME_SAMPLE_INTERVAL = 0.25
KEYFRAME_MAX_WIDTH = 960


def _keyframe_copy(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    if w <= KEYFRAME_MAX_WIDTH:
        return bgr.copy()
    scale = KEYFRAME_MAX_WIDTH / float(w)
    return cv2.resize(bgr, (KEYFRAME_MAX_WIDTH, max(2, int(round(h * scale)))), interpolation=cv2.INTER_AREA)


class KeyframeSet:
    """Five timestamped BGR keyframes around one alert trigger. Filled by the CV thread, read by AI workers."""

    def __init__(self, alert_id: int, t0: float, trigger_bgr: np.ndarray, pre: List[Tuple[float, np.ndarray]]):
        self.alert_id = alert_id
        self.t0 = t0
        self.created = time.monotonic()
        self.frames: Dict[float, np.ndarray] = {0.0: trigger_bgr}
        for offset in (o for o in KEYFRAME_OFFSETS if o < 0):
            target = t0 + offset
            if pre:
                ts, img = min(pre, key=lambda item: abs(item[0] - target))
                if abs(ts - target) <= 0.75:  # never substitute a frame far from the requested instant
                    self.frames[offset] = img
        self.complete = threading.Event()
        self._check_complete()

    def _check_complete(self) -> None:
        if all(o in self.frames for o in KEYFRAME_OFFSETS if o > 0):
            self.complete.set()

    def offer(self, ts: float, bgr: np.ndarray) -> None:
        for offset in (o for o in KEYFRAME_OFFSETS if o > 0):
            if offset not in self.frames and ts >= self.t0 + offset:
                self.frames[offset] = bgr
        self._check_complete()

    def ordered(self) -> List[Tuple[str, np.ndarray]]:
        return [(label, self.frames[o]) for o, label in zip(KEYFRAME_OFFSETS, KEYFRAME_LABELS) if o in self.frames]


class KeyframeStore:
    """Process-wide registry so the LangGraph worker can fetch keyframes without touching the CV thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sets: Dict[int, KeyframeSet] = {}

    def register(self, kf: KeyframeSet) -> None:
        with self._lock:
            self._sets[kf.alert_id] = kf
            self._evict_locked()

    def _evict_locked(self) -> None:
        now = time.monotonic()
        for aid in [a for a, s in self._sets.items() if now - s.created > KEYFRAME_TTL_SEC]:
            self._sets.pop(aid, None)
        while len(self._sets) > MAX_KEYFRAME_SETS:
            oldest = min(self._sets.values(), key=lambda s: s.created)
            self._sets.pop(oldest.alert_id, None)

    def pending(self) -> List[KeyframeSet]:
        with self._lock:
            return [s for s in self._sets.values() if not s.complete.is_set()]

    def get(self, alert_id: int) -> Optional[KeyframeSet]:
        with self._lock:
            return self._sets.get(int(alert_id))

    def flush(self) -> None:
        """Stream stopped: release waiters with whatever frames exist."""
        with self._lock:
            for s in self._sets.values():
                s.complete.set()

    def clear(self) -> None:
        with self._lock:
            self._sets.clear()


keyframe_store = KeyframeStore()


async def wait_for_keyframes(alert_id: int, timeout: float = 3.6) -> List[Tuple[str, np.ndarray]]:
    """Await (without blocking the event loop or the CV thread) the post-trigger keyframes of an alert.

    Returns [(label, bgr), ...] in chronological order, or [] when the alert has no live keyframes
    (e.g. created in tests, before a restart, or by a re-run long after the event).
    """
    kf = keyframe_store.get(alert_id)
    if kf is None:
        return []
    if not kf.complete.is_set():
        await asyncio.to_thread(kf.complete.wait, max(0.0, float(timeout)))
    return kf.ordered()


class PendingClipJob:
    """Tracks post-trigger frames for a single anomaly alert."""

    def __init__(self, alert_id: int, pre_frames: List[np.ndarray], target_post_frames: int = 75):
        self.alert_id = alert_id
        self.pre_frames = pre_frames
        self.post_frames: List[np.ndarray] = []
        self.target_post_frames = target_post_frames
        self.ready_event = threading.Event()


class ClipRecorder:
    """
    Maintains a 5-second circular pre-trigger buffer (75 RGB frames @ 15 FPS).
    On anomaly trigger:
      1. Saves immediate JPEG thumbnail to storage/clips/alert_<id>.jpg
      2. Collects 75 post-trigger RGB frames (5 seconds) asynchronously
      3. Encodes H.264 yuv420p MP4 clip to storage/clips/alert_<id>.mp4
      4. Invokes completion callback to update DB and broadcast ALERT_CLIP_READY
    """

    def __init__(self, clips_dir: str = "storage/clips", fps: int = 15, buffer_seconds: int = 5):
        self.clips_dir = clips_dir
        self.fps = fps
        self.buffer_frames = fps * buffer_seconds  # 75 frames = 5 seconds @ 15 FPS
        os.makedirs(self.clips_dir, exist_ok=True)

        self.pre_buffer: Deque[np.ndarray] = collections.deque(maxlen=self.buffer_frames)
        # Timestamped BGR copies for temporal VLM keyframes (4 FPS, <=960px, 5 s window)
        self.keyframe_buffer: Deque[Tuple[float, np.ndarray]] = collections.deque(
            maxlen=int(buffer_seconds / KEYFRAME_SAMPLE_INTERVAL) + 2
        )
        self._last_keyframe_ts: float = 0.0
        self._active_jobs: List[PendingClipJob] = []
        self._lock = threading.Lock()
        self._last_sample_ts: float = 0.0
        self._sample_interval: float = 1.0 / float(self.fps)

    def clear(self) -> None:
        """Flushes any active jobs and resets the pre-event buffer."""
        self.flush_active_jobs()
        with self._lock:
            self.pre_buffer.clear()
            self.keyframe_buffer.clear()
            self._last_keyframe_ts = 0.0
            self._last_sample_ts = 0.0

    def flush_active_jobs(self) -> None:
        """Signals all pending post-event jobs to finish encoding immediately."""
        with self._lock:
            jobs = list(self._active_jobs)
        for job in jobs:
            job.ready_event.set()
        keyframe_store.flush()

    async def wait_for_keyframes(self, alert_id: int, timeout: float = 3.6) -> List[Tuple[str, np.ndarray]]:
        """Await chronological keyframes for `alert_id` up to `timeout` seconds without blocking CV."""
        return await wait_for_keyframes(alert_id, timeout=timeout)

    def add_frame(self, annotated_bgr: np.ndarray) -> None:
        """
        Adds an annotated BGR frame (converted to RGB) into the 15 FPS circular buffer
        and feeds any active post-event clip jobs.
        """
        now = time.monotonic()
        with self._lock:
            if self.pre_buffer and (now - self._last_sample_ts) < (self._sample_interval * 0.92):
                return
            self._last_sample_ts = now

        rgb_frame = cv2.cvtColor(annotated_bgr, cv2.COLOR_BGR2RGB)
        bgr_copy: Optional[np.ndarray] = None
        if (now - self._last_keyframe_ts) >= KEYFRAME_SAMPLE_INTERVAL:
            self._last_keyframe_ts = now
            bgr_copy = _keyframe_copy(annotated_bgr)

        with self._lock:
            self.pre_buffer.append(rgb_frame)
            if bgr_copy is not None:
                self.keyframe_buffer.append((now, bgr_copy))
            completed_jobs: List[PendingClipJob] = []
            for job in self._active_jobs:
                job.post_frames.append(rgb_frame)
                if len(job.post_frames) >= job.target_post_frames:
                    completed_jobs.append(job)

            for job in completed_jobs:
                self._active_jobs.remove(job)
                job.ready_event.set()

        if bgr_copy is not None:
            for kf in keyframe_store.pending():
                kf.offer(now, bgr_copy)

    def save_thumbnail(self, alert_id: int, annotated_bgr: np.ndarray) -> str:
        """Immediately writes storage/clips/alert_<id>.jpg and returns its public URL path."""
        os.makedirs(self.clips_dir, exist_ok=True)
        thumb_filename = f"alert_{alert_id}.jpg"
        thumb_path = os.path.join(self.clips_dir, thumb_filename)
        cv2.imwrite(thumb_path, annotated_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return f"/storage/clips/{thumb_filename}"

    def start_clip_recording(
        self,
        alert_id: int,
        trigger_bgr: np.ndarray,
        on_clip_ready: Optional[Callable[[int, str], None]] = None,
    ) -> None:
        """
        Snapshots the 75-frame pre-trigger buffer, collects 75 post-trigger frames,
        and encodes the stitched H.264 MP4 in a background daemon thread.
        """
        trigger_rgb = cv2.cvtColor(trigger_bgr, cv2.COLOR_BGR2RGB)
        with self._lock:
            pre_frames = list(self.pre_buffer)
            pre_keyframes = list(self.keyframe_buffer)
            if not pre_frames:
                pre_frames = [trigger_rgb]
            job = PendingClipJob(
                alert_id=alert_id,
                pre_frames=pre_frames,
                target_post_frames=self.buffer_frames,
            )
            self._active_jobs.append(job)
        try:
            keyframe_store.register(KeyframeSet(alert_id, time.monotonic(), _keyframe_copy(trigger_bgr), pre_keyframes))
        except Exception as exc:  # keyframes are best effort; the single thumbnail remains the fallback
            logger.warning("Keyframe capture failed for alert #%s: %s", alert_id, exc)

        worker = threading.Thread(
            target=self._encode_worker,
            args=(job, on_clip_ready),
            name=f"ClipEncoder-Alert-{alert_id}",
            daemon=True,
        )
        worker.start()

    def _encode_worker(
        self,
        job: PendingClipJob,
        on_clip_ready: Optional[Callable[[int, str], None]],
    ) -> None:
        # Wait up to 12 seconds for 75 post-event frames (or early stream stop flush)
        job.ready_event.wait(timeout=12.0)

        with self._lock:
            if job in self._active_jobs:
                self._active_jobs.remove(job)
            all_frames = list(job.pre_frames) + list(job.post_frames)

        if not all_frames:
            logger.warning("No frames captured for alert %s; skipping MP4 creation.", job.alert_id)
            return

        os.makedirs(self.clips_dir, exist_ok=True)
        clip_filename = f"alert_{job.alert_id}.mp4"
        final_path = os.path.join(self.clips_dir, clip_filename)
        tmp_path = os.path.join(self.clips_dir, f"alert_{job.alert_id}.tmp.mp4")

        try:
            first_h, first_w = all_frames[0].shape[:2]
            # H.264 yuv420p requires even width and height
            target_w = max(2, first_w - (first_w % 2))
            target_h = max(2, first_h - (first_h % 2))

            with imageio.get_writer(
                tmp_path,
                fps=self.fps,
                codec="libx264",
                pixelformat="yuv420p",
                macro_block_size=2,
                ffmpeg_params=["-movflags", "+faststart", "-preset", "ultrafast", "-crf", "23"],
            ) as writer:
                for frame in all_frames:
                    h, w = frame.shape[:2]
                    if w != target_w or h != target_h:
                        if w >= target_w and h >= target_h and (w - target_w) <= 1 and (h - target_h) <= 1:
                            frame = frame[:target_h, :target_w]
                        else:
                            frame = cv2.resize(frame, (target_w, target_h), interpolation=cv2.INTER_AREA)
                    writer.append_data(frame)

            os.replace(tmp_path, final_path)
            clip_url = f"/storage/clips/{clip_filename}"
            logger.info(
                "Encoded evidence clip for alert #%s (%d frames) -> %s",
                job.alert_id,
                len(all_frames),
                clip_url,
            )

            if on_clip_ready is not None:
                on_clip_ready(job.alert_id, clip_url)

        except Exception as exc:
            logger.exception("Failed encoding MP4 clip for alert #%s: %s", job.alert_id, exc)
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
