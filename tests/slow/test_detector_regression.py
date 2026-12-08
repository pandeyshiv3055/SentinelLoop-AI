import os
import time

import cv2
import numpy as np
import pytest

pytestmark = pytest.mark.slow


@pytest.fixture()
def synthetic_video(tmp_path):
    path = str(tmp_path / "synthetic.mp4").replace("\\", "/")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 15, (640, 360))
    for i in range(60):
        frame = np.full((360, 640, 3), 90, dtype=np.uint8)
        cv2.rectangle(frame, (50 + i * 3, 100), (130 + i * 3, 300), (30, 160, 220), -1)
        writer.write(frame)
    writer.release()
    assert os.path.getsize(path) > 0
    return path


def test_detector_runs_headless_on_video_without_errors(app_module, synthetic_video):
    """Regression guard: the YOLO + ByteTrack loop starts, produces frames and stops cleanly.

    (A synthetic clip has no real people, so we assert health, not alert counts.)
    """
    svc = app_module.monitor_service
    svc.start(source=synthetic_video, loiter_seconds=5)
    try:
        deadline = time.time() + 60
        frame_seen = False
        while time.time() < deadline:
            status = svc.get_status()
            assert status["error"] is None, status
            seq, jpg = svc.get_latest_jpeg()
            if jpg:
                frame_seen = True
                if status["fps"] > 0:
                    break
            time.sleep(0.5)
        assert frame_seen, "no annotated frame was produced"
        time.sleep(2)
        assert svc.get_status()["error"] is None
    finally:
        svc.stop()
    assert svc.get_status()["running"] is False
