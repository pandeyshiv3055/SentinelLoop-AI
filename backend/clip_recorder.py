import collections
import logging
import os
import threading
import time
from typing import Callable, Deque, List, Optional

import cv2
import imageio
import numpy as np

logger = logging.getLogger(__name__)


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
        self._active_jobs: List[PendingClipJob] = []
        self._lock = threading.Lock()
        self._last_sample_ts: float = 0.0
        self._sample_interval: float = 1.0 / float(self.fps)

    def clear(self) -> None:
        """Flushes any active jobs and resets the pre-event buffer."""
        self.flush_active_jobs()
        with self._lock:
            self.pre_buffer.clear()
            self._last_sample_ts = 0.0

    def flush_active_jobs(self) -> None:
        """Signals all pending post-event jobs to finish encoding immediately."""
        with self._lock:
            jobs = list(self._active_jobs)
        for job in jobs:
            job.ready_event.set()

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

        with self._lock:
            self.pre_buffer.append(rgb_frame)
            completed_jobs: List[PendingClipJob] = []
            for job in self._active_jobs:
                job.post_frames.append(rgb_frame)
                if len(job.post_frames) >= job.target_post_frames:
                    completed_jobs.append(job)

            for job in completed_jobs:
                self._active_jobs.remove(job)
                job.ready_event.set()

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
            if not pre_frames:
                pre_frames = [trigger_rgb]
            job = PendingClipJob(
                alert_id=alert_id,
                pre_frames=pre_frames,
                target_post_frames=self.buffer_frames,
            )
            self._active_jobs.append(job)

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
