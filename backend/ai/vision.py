"""Image preparation for LLM calls: safe path resolution, downscale, face blur, base64."""
import base64
import logging
import os
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("guardvision.vision")

STORAGE_ROOT = "storage"
MAX_SIDE = 768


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


_cascade = None


def _get_cascade():
    global _cascade
    if _cascade is None:
        _cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _cascade


def blur_faces(img: np.ndarray, detector=None) -> np.ndarray:
    """Blur detected faces. `detector(gray)->list[(x,y,w,h)]` may be injected for tests.

    Limitation: Haar cascades miss profile/small faces.
    """
    out = img.copy()
    try:
        gray = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
        if detector is not None:
            faces = detector(gray)
        else:
            cascade = _get_cascade()
            if cascade.empty():
                return out
            faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(24, 24))
        h_img, w_img = out.shape[:2]
        for (x, y, w, h) in faces:
            pad_x, pad_y = int(w * 0.2), int(h * 0.2)
            x1, y1 = max(0, x - pad_x), max(0, y - pad_y)
            x2, y2 = min(w_img, x + w + pad_x), min(h_img, y + h + pad_y)
            roi = out[y1:y2, x1:x2]
            if roi.size:
                k = max(3, (max(roi.shape[:2]) // 3) | 1)
                out[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (k, k), 0)
    except Exception as exc:  # never fail the pipeline because of blur
        logger.warning("Face blur failed: %s", exc)
    return out


def prepare_image_b64(thumbnail_url: str, blur: bool = True) -> Optional[str]:
    path = resolve_storage_path(thumbnail_url)
    if path is None:
        return None
    img = cv2.imread(path)
    if img is None:
        return None
    img = downscale(img)
    if blur:
        img = blur_faces(img)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")
