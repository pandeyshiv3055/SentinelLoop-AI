"""Image preparation for LLM calls: safe path resolution, downscale, face blur, base64.

PRIVACY: face blur FAILS CLOSED. If FACE_BLUR_ENABLED=true and faces cannot be blurred (no detector
available / detector crashed), no image is sent to any model; triage continues text-only.
"""
import base64
import logging
import math
import os
import threading
from typing import Callable, List, Optional, Sequence, Tuple, Union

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


def format_evidence(alert: dict) -> str:
    """Compact, prompt-safe rendering of the detector metadata attached to an alert."""
    import json

    meta = alert.get("metadata")
    if meta is None and alert.get("meta_json"):
        try:
            meta = json.loads(alert["meta_json"])
        except Exception:
            meta = None
    if not meta:
        return "none"
    try:
        return json.dumps(meta, default=str)[:400]
    except Exception:
        return "none"


def build_vision_messages(alert: dict, image_b64: str, temporal: bool) -> List[dict]:
    """System + user messages for the VLM. Images use the OpenAI-compatible `image_url` data-URI content
    part, which LiteLLM translates natively for gemini/*, openai/* and ollama/* vision models."""
    from backend.ai import prompts
    from backend.ai.governance.policy import sanitize_for_prompt

    rule = alert.get("rule_type", "")
    summary = sanitize_for_prompt(alert.get("summary", ""))
    if temporal:
        text = prompts.VISION_TEMPORAL_PROMPT.format(
            rule_type=rule, summary=summary, evidence=sanitize_for_prompt(format_evidence(alert), 400)
        )
    else:
        text = prompts.VISION_PROMPT.format(rule_type=rule, summary=summary)
    return [
        {"role": "system", "content": prompts.SYSTEM_GUARD},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ],
        },
    ]


# ------------------------------------------------------------------ temporal multi-frame grid
GRID_TILE_WIDTH = 512
GRID_COLUMNS = 3
GRID_JPEG_QUALITY = 82
DEFAULT_TEMPORAL_LABELS = ("[1] t-3.0s", "[2] t-1.5s", "[3] t0 TRIGGER", "[4] t+1.5s", "[5] t+3.0s")


def _stamp_label(tile: np.ndarray, label: str, highlight: bool) -> None:
    scale, thick = 0.62, 2
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)
    bg = (38, 38, 220) if highlight else (42, 23, 15)
    cv2.rectangle(tile, (0, 0), (tw + 18, th + 16), bg, -1)
    cv2.putText(tile, label, (9, th + 8), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), thick, cv2.LINE_AA)


def build_temporal_grid(
    frames: Sequence[Union[np.ndarray, Tuple[str, np.ndarray]]],
    blur: bool = True,
    detector: Optional[Callable] = None,
    tile_width: int = GRID_TILE_WIDTH,
    columns: int = GRID_COLUMNS,
) -> Optional[np.ndarray]:
    """Blur faces on EACH frame first (fail closed), then resize/label/tile into one composite image.

    `frames` are BGR arrays or (label, BGR) tuples in chronological order. Returns None when nothing may
    be sent (any frame's face detection failed while blurring is required, or no usable frames).
    """
    items: List[Tuple[str, np.ndarray]] = []
    for i, entry in enumerate(frames):
        if isinstance(entry, tuple):
            label, img = entry
        else:
            label = DEFAULT_TEMPORAL_LABELS[i] if i < len(DEFAULT_TEMPORAL_LABELS) else f"[{i + 1}]"
            img = entry
        if img is None or getattr(img, "size", 0) == 0:
            continue
        items.append((str(label), img))
    if not items:
        return None

    tiles: List[np.ndarray] = []
    for label, img in items:
        work = img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        work = downscale(work, max_side=1280)
        if blur:
            try:
                work = blur_faces(work, detector=detector)  # PRIVACY: per-frame, before stitching
            except FaceBlurUnavailable as exc:
                logger.error(
                    "Face blur failed on temporal frame %s - NOT sending any image (fail closed): %s", label, exc
                )
                return None
        h, w = work.shape[:2]
        tile_h = max(2, int(round(h * tile_width / float(w))))
        tile = cv2.resize(work, (tile_width, tile_h), interpolation=cv2.INTER_AREA)
        _stamp_label(tile, label, highlight="TRIGGER" in label.upper())
        tiles.append(tile)

    if len(tiles) == 1:
        return tiles[0]
    cols = max(1, min(columns, len(tiles)))
    rows = int(math.ceil(len(tiles) / float(cols)))
    cell_h = max(t.shape[0] for t in tiles)
    gap = 6
    canvas = np.full(
        (rows * cell_h + (rows - 1) * gap, cols * tile_width + (cols - 1) * gap, 3), (42, 23, 15), dtype=np.uint8
    )
    for idx, tile in enumerate(tiles):
        r, c = divmod(idx, cols)
        y, x = r * (cell_h + gap), c * (tile_width + gap)
        canvas[y : y + tile.shape[0], x : x + tile_width] = tile
    if len(tiles) < rows * cols:  # legend in the spare cell
        r, c = divmod(len(tiles), cols)
        y, x = r * (cell_h + gap), c * (tile_width + gap)
        for j, line in enumerate(("GuardVision temporal sequence", "Read frames 1 -> 5 in order", "Faces blurred")):
            cv2.putText(canvas, line, (x + 16, y + 40 + 30 * j), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (226, 232, 240), 1,
                        cv2.LINE_AA)
    return canvas


def prepare_temporal_grid(
    frames: Sequence[Union[np.ndarray, Tuple[str, np.ndarray]]],
    blur: Optional[bool] = None,
    detector: Optional[Callable] = None,
) -> Optional[str]:
    """Base64 JPEG (quality 82) of the face-blurred numbered 1..5 timeline grid, or None (fail closed)."""
    if blur is None:
        blur = get_settings().FACE_BLUR_ENABLED
    try:
        grid = build_temporal_grid(frames, blur=blur, detector=detector)
    except Exception as exc:  # any unexpected failure must not leak an unblurred image
        logger.error("Temporal grid build failed - NOT sending image: %s", exc)
        return None
    if grid is None:
        return None
    ok, buf = cv2.imencode(".jpg", grid, [int(cv2.IMWRITE_JPEG_QUALITY), GRID_JPEG_QUALITY])
    if not ok:
        return None
    return base64.b64encode(buf.tobytes()).decode("ascii")
