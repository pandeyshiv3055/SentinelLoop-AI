"""Image preparation for LLM calls: safe path resolution, downscale, face blur, base64.

PRIVACY: face blur FAILS CLOSED. If FACE_BLUR_ENABLED=true and faces cannot be blurred (no detector
available / detector crashed), no image is sent to any model; triage continues text-only.
"""
import base64
import logging
import os
import threading
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from backend.config import get_settings

logger = logging.getLogger("guardvision.vision")

STORAGE_ROOT = "storage"
MAX_SIDE = 768
_detect_lock = threading.Lock()


class FaceBlurUnavailable(RuntimeError):
    """No usable face detector (or it failed): the image must not be sent anywhere."""


def resolve_storage_path(url: str, root: str = STORAGE_ROOT) -> Optional[str]:
    """Map '/storage/clips/alert_1.jpg' to a real file path; reject traversal."""
    if not url:
        return None
    rel = url.split("?", 1)[0].lstrip("/")
    if rel.startswith("storage/"):
        rel = rel[len("storage/") :]
    root_abs = os.path.abspath(root)
    full = os.path.abspath(os.path.join(root_abs, rel))
    if os.path.commonpath([root_abs, full]) != root_abs:
        return None
    return full if os.path.isfile(full) else None


def downscale(img: np.ndarray, max_side: int = MAX_SIDE) -> np.ndarray:
    h, w = img.shape[:2]
    scale = max_side / float(max(h, w))
    if scale >= 1.0:
        return img
    return cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)


# ------------------------------------------------------------------ detectors
def _quiet_opencv_logs() -> None:
    """OpenCV's DNN prints a harmless warning to stderr on every YuNet creation; keep errors only."""
    try:
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    except Exception:
        pass


def _detect_yunet(img: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """YuNet (OpenCV FaceDetectorYN). Works on OpenCV 4.5.4+ and 5.x."""
    path = get_settings().FACE_MODEL_PATH
    if not os.path.isfile(path) or not hasattr(cv2, "FaceDetectorYN"):
        raise FaceBlurUnavailable(f"YuNet model not found at '{path}'")
    h, w = img.shape[:2]
    _quiet_opencv_logs()
    with _detect_lock:  # detector instances are not thread-safe; creation is cheap
        detector = cv2.FaceDetectorYN.create(path, "", (w, h), 0.6, 0.3, 5000)
        detector.setInputSize((w, h))
        _, faces = detector.detect(img)
    if faces is None:
        return []
    return [(int(f[0]), int(f[1]), int(f[2]), int(f[3])) for f in faces]


def _detect_haar(img: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Legacy Haar cascade (removed from the OpenCV 5 main module)."""
    if not hasattr(cv2, "CascadeClassifier") or not hasattr(cv2, "data"):
        raise FaceBlurUnavailable("Haar cascade not available in this OpenCV build")
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if cascade.empty():
        raise FaceBlurUnavailable("Haar cascade file could not be loaded")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return [tuple(map(int, f)) for f in cascade.detectMultiScale(gray, 1.1, 4, minSize=(24, 24))]


def detect_faces(img: np.ndarray) -> List[Tuple[int, int, int, int]]:
    errors = []
    for fn in (_detect_yunet, _detect_haar):
        try:
            return fn(img)
        except FaceBlurUnavailable as exc:
            errors.append(str(exc))
    raise FaceBlurUnavailable("; ".join(errors))


def face_blur_available() -> bool:
    try:
        detect_faces(np.zeros((32, 32, 3), dtype=np.uint8))
        return True
    except Exception:
        return False


def blur_faces(img: np.ndarray, detector: Optional[Callable] = None) -> np.ndarray:
    """Blur detected faces. Raises FaceBlurUnavailable when detection cannot run (fail closed).

    `detector(gray_image) -> [(x, y, w, h), ...]` can be injected (tests).
    """
    try:
        if detector is not None:
            faces = detector(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        else:
            faces = detect_faces(img)
    except FaceBlurUnavailable:
        raise
    except Exception as exc:
        raise FaceBlurUnavailable(f"face detector failed: {exc}") from exc

    out = img.copy()
    h_img, w_img = out.shape[:2]
    for (x, y, w, h) in faces:
        pad_x, pad_y = int(w * 0.2), int(h * 0.2)
        x1, y1 = max(0, x - pad_x), max(0, y - pad_y)
        x2, y2 = min(w_img, x + w + pad_x), min(h_img, y + h + pad_y)
        roi = out[y1:y2, x1:x2]
        if roi.size:
            k = max(3, (max(roi.shape[:2]) // 3) | 1)
            out[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (k, k), 0)
    return out


def prepare_image_b64(thumbnail_url: str, blur: bool = True) -> Optional[str]:
    """Load, downscale, (blur) and base64-encode a snapshot. Returns None if it must not be sent."""
    path = resolve_storage_path(thumbnail_url)
    if path is None:
        return None
    img = cv2.imread(path)
    if img is None:
        return None
    img = downscale(img)
    if blur:
        try:
            img = blur_faces(img)
        except FaceBlurUnavailable as exc:
            logger.error("Face blur unavailable - NOT sending image to any model (fail closed): %s", exc)
            return None
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")
