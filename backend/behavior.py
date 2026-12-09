"""Pure behavioural-analytics logic for the Stage-1 edge CV pipeline.

Everything here is deterministic, dependency-light (numpy + OpenCV geometry only) and free of I/O so it
can be unit-tested without cameras or models. `backend/detector.py` feeds these analyzers per frame.

Coordinates are pixels in the (possibly downscaled) frame unless stated otherwise.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Deque, Dict, Iterable, List, Optional, Sequence, Set, Tuple

import cv2
import numpy as np

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]  # x1, y1, x2, y2

# COCO-17 keypoint indices
KP_L_SHOULDER, KP_R_SHOULDER = 5, 6
KP_L_ELBOW, KP_R_ELBOW = 7, 8
KP_L_WRIST, KP_R_WRIST = 9, 10
KP_L_HIP, KP_R_HIP = 11, 12


# ============================================================== geometry helpers
def box_wh(box: Box) -> Tuple[float, float]:
    return max(0.0, box[2] - box[0]), max(0.0, box[3] - box[1])


def box_center(box: Box) -> Point:
    return 0.5 * (box[0] + box[2]), 0.5 * (box[1] + box[3])


def foot_point(box: Box) -> Point:
    return 0.5 * (box[0] + box[2]), float(box[3])


def iou(a: Box, b: Box) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    ua = box_wh(a)[0] * box_wh(a)[1] + box_wh(b)[0] * box_wh(b)[1] - inter
    return inter / ua if ua > 0 else 0.0


def boxes_intersect(a: Box, b: Box) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def point_box_distance(pt: Point, box: Box) -> float:
    """0 when the point is inside the box, else the Euclidean distance to the nearest edge."""
    dx = max(box[0] - pt[0], 0.0, pt[0] - box[2])
    dy = max(box[1] - pt[1], 0.0, pt[1] - box[3])
    return math.hypot(dx, dy)


def expand_box(box: Box, pad_ratio: float, frame_wh: Optional[Tuple[int, int]] = None) -> Box:
    w, h = box_wh(box)
    x1, y1 = box[0] - w * pad_ratio, box[1] - h * pad_ratio
    x2, y2 = box[2] + w * pad_ratio, box[3] + h * pad_ratio
    if frame_wh is not None:
        fw, fh = frame_wh
        x1, y1 = max(0.0, x1), max(0.0, y1)
        x2, y2 = min(float(fw), x2), min(float(fh), y2)
    return x1, y1, x2, y2


def to_pixels(points_norm: Sequence[Sequence[float]], w: int, h: int) -> np.ndarray:
    return np.array([[int(round(float(x) * w)), int(round(float(y) * h))] for x, y in points_norm], dtype=np.int32)


def polygon_point_distance(polygon_px: np.ndarray, pt: Point) -> float:
    """0 when inside / on the polygon, else the distance in pixels to its boundary."""
    d = cv2.pointPolygonTest(polygon_px.reshape(-1, 1, 2).astype(np.float32), (float(pt[0]), float(pt[1])), True)
    return max(0.0, -float(d))


def polygon_box_distance(polygon_px: np.ndarray, box: Box) -> float:
    """Approximate gap between a bounding box and a polygon (0 when they touch/overlap)."""
    x1, y1, x2, y2 = box
    for vx, vy in polygon_px.reshape(-1, 2):
        if x1 <= vx <= x2 and y1 <= vy <= y2:
            return 0.0
    cx, cy = box_center(box)
    samples = [(x1, y1), (x2, y1), (x1, y2), (x2, y2), (cx, y1), (cx, y2), (x1, cy), (x2, cy), (cx, cy)]
    return min(polygon_point_distance(polygon_px, p) for p in samples)


# ============================================================== Use case A: directional tripwire
def _cross(p1: Point, p2: Point, pt: Point) -> float:
    """(pt - p1) . n  with  n = (-(y2 - y1), x2 - x1)  (== 2D cross product of P1->P2 and P1->pt).

    In image coordinates (y down) a positive value means `pt` lies on the RIGHT of the direction P1->P2.
    """
    return (p2[0] - p1[0]) * (pt[1] - p1[1]) - (p2[1] - p1[1]) * (pt[0] - p1[0])


def segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    """True when segment AB intersects segment CD (touching endpoints count)."""
    d1, d2 = _cross(c, d, a), _cross(c, d, b)
    d3, d4 = _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True

    def on_seg(p, q, r):  # r collinear with pq and within its bounding box
        return min(p[0], q[0]) - 1e-9 <= r[0] <= max(p[0], q[0]) + 1e-9 and min(p[1], q[1]) - 1e-9 <= r[1] <= max(
            p[1], q[1]
        ) + 1e-9

    return (
        (d1 == 0 and on_seg(c, d, a))
        or (d2 == 0 and on_seg(c, d, b))
        or (d3 == 0 and on_seg(a, b, c))
        or (d4 == 0 and on_seg(a, b, d))
    )


def tripwire_normal(p1: Point, p2: Point, in_side: str = "right") -> Point:
    """Unit normal pointing toward the protected/entry side."""
    nx, ny = -(p2[1] - p1[1]), (p2[0] - p1[0])
    norm = math.hypot(nx, ny) or 1.0
    sgn = 1.0 if str(in_side).lower() != "left" else -1.0
    return sgn * nx / norm, sgn * ny / norm


def tripwire_crossing(prev_pt: Optional[Point], cur_pt: Point, p1: Point, p2: Point, in_side: str = "right") -> Optional[str]:
    """Returns "IN" (crossed into `in_side`), "OUT" (crossed out of it) or None.

    Requires the foot-anchor movement segment F(t-1)->F(t) to intersect P1->P2 and the sign of
    (F - P1) . n to change, so walking parallel to / near the line never triggers.
    """
    if prev_pt is None:
        return None
    sgn = 1.0 if str(in_side).lower() != "left" else -1.0
    s_prev = sgn * _cross(p1, p2, prev_pt)
    s_cur = sgn * _cross(p1, p2, cur_pt)
    if not segments_intersect(prev_pt, cur_pt, p1, p2):
        return None
    if s_prev <= 0.0 < s_cur:
        return "IN"
    if s_prev >= 0.0 > s_cur:
        return "OUT"
    return None


def _hhmm_to_minutes(value: str, default: int) -> int:
    try:
        hh, mm = str(value).split(":")
        return (int(hh) % 24) * 60 + (int(mm) % 60)
    except Exception:
        return default


def schedule_active(schedule_mode: str, active_hours: Optional[dict], now: Optional[datetime] = None) -> bool:
    """Is the zone's guard schedule active right now (local time)? Windows may wrap midnight (18:00-08:00)."""
    mode = (schedule_mode or "ALWAYS").upper()
    if mode == "ALWAYS":
        return True
    hours = active_hours or {}
    start = _hhmm_to_minutes(hours.get("start", "18:00"), 18 * 60)
    end = _hhmm_to_minutes(hours.get("end", "08:00"), 8 * 60)
    now = now or datetime.now()
    t = now.hour * 60 + now.minute
    if start == end:
        return True
    if start < end:
        return start <= t < end
    return t >= start or t < end


# ============================================================== Use case B: weapon in hand
def weapon_hand_check(
    weapon_box: Box,
    person_box: Box,
    keypoints: Optional[np.ndarray] = None,
    kp_conf: Optional[np.ndarray] = None,
    kp_min_conf: float = 0.3,
) -> Tuple[bool, float, str]:
    """Is the weapon held? Returns (near_hand, distance_px, method).

    Threshold = max(65px, 0.35 * person_width) from a confident wrist (kp 9/10). When wrists are not
    confident, fall back to the upper-torso / arm region of the person box.
    """
    pw, ph = box_wh(person_box)
    threshold = max(65.0, 0.35 * pw)
    wrists: List[Point] = []
    if keypoints is not None and len(keypoints) > KP_R_WRIST:
        for idx in (KP_L_WRIST, KP_R_WRIST):
            conf = float(kp_conf[idx]) if kp_conf is not None and len(kp_conf) > idx else 1.0
            x, y = float(keypoints[idx][0]), float(keypoints[idx][1])
            if conf >= kp_min_conf and (x > 0 or y > 0):
                wrists.append((x, y))
    if wrists:
        dist = min(point_box_distance(w, weapon_box) for w in wrists)
        return dist <= threshold, dist, "wrist"
    region = (person_box[0] - 0.25 * pw, person_box[1] + 0.12 * ph, person_box[2] + 0.25 * pw, person_box[1] + 0.68 * ph)
    dist = point_box_distance(box_center(weapon_box), region)
    return boxes_intersect(weapon_box, region), dist, "torso_region"


class PersistenceCounter:
    """Counts consecutive positive inspections per key (kills 1-frame flicker)."""

    def __init__(self, required: int = 3):
        self.required = int(required)
        self.counts: Dict[object, int] = {}

    def update(self, key, hit: bool) -> int:
        if hit:
            self.counts[key] = self.counts.get(key, 0) + 1
        else:
            self.counts.pop(key, None)
        return self.counts.get(key, 0)

    def confirmed(self, key) -> bool:
        return self.counts.get(key, 0) >= self.required

    def discard(self, keys: Iterable) -> None:
        for k in list(keys):
            self.counts.pop(k, None)


# ============================================================== Use case C: theft from a protected asset zone
@dataclass
class _Candidate:
    cls_name: str
    center: Point
    seen: int = 1


@dataclass
class BaselineAsset:
    cls_name: str
    center: Point
    missing_since: Optional[float] = None
    suspect_tid: Optional[int] = None


@dataclass
class AssetObservation:
    cls_name: str
    center: Point


class AssetZoneMonitor:
    """Per-ASSET_ZONE state machine: CALIBRATING -> ARMED -> (theft) -> COOLDOWN -> CALIBRATING.

    1. Calibration (first `calib_frames` frames): objects of monitored classes whose centre lies in the zone
       for >= `min_seen` frames become baseline assets.
    2. Removal: a baseline asset missing for >= `grace_seconds` binds the person (tracker) that touched or
       stood within `proximity_px` of the zone during the `prebind_window` seconds before it vanished.
    3. Exfiltration: if that suspect moves > `exfil_px` away, crosses any tripwire, or leaves the view within
       `exfil_window` seconds of the disappearance -> THEFT event.
    """

    def __init__(
        self,
        zone_id: int,
        name: str,
        polygon_px: np.ndarray,
        monitored_classes: Iterable[str] = ("laptop", "backpack", "handbag", "suitcase", "cell phone"),
        grace_seconds: float = 3.0,
        calib_frames: int = 30,
        min_seen: int = 15,
        proximity_px: float = 50.0,
        exfil_px: float = 120.0,
        exfil_window: float = 12.0,
        prebind_window: float = 3.0,
        cooldown_seconds: float = 20.0,
        match_px: float = 80.0,
        left_view_seconds: float = 1.0,
    ):
        self.zone_id = zone_id
        self.name = name
        self.polygon_px = np.asarray(polygon_px, dtype=np.int32)
        self.monitored = {c.lower() for c in monitored_classes}
        self.grace_seconds = float(grace_seconds)
        self.calib_frames = int(calib_frames)
        self.min_seen = int(min_seen)
        self.proximity_px = float(proximity_px)
        self.exfil_px = float(exfil_px)
        self.exfil_window = float(exfil_window)
        self.prebind_window = float(prebind_window)
        self.cooldown_seconds = float(cooldown_seconds)
        self.match_px = float(match_px)
        self.left_view_seconds = float(left_view_seconds)
        self.reset()

    # ---------------------------------------------------------------- state
    def reset(self) -> None:
        self.state = "CALIBRATING"
        self.calib_count = 0
        self.candidates: List[_Candidate] = []
        self.baseline: List[BaselineAsset] = []
        self.cooldown_until = 0.0
        self.near_log: Dict[int, float] = {}  # tid -> last time it touched/was near the zone
        self.person_last_seen: Dict[int, float] = {}

    def inside(self, pt: Point) -> bool:
        return polygon_point_distance(self.polygon_px, pt) <= 0.0

    # ---------------------------------------------------------------- per frame
    def update(
        self,
        now: float,
        objects: Sequence[AssetObservation],
        persons: Dict[int, Box],
        tripwire_crossers: Optional[Set[int]] = None,
    ) -> List[dict]:
        tripwire_crossers = tripwire_crossers or set()
        in_zone = [o for o in objects if o.cls_name.lower() in self.monitored and self.inside(o.center)]

        for tid, box in persons.items():
            self.person_last_seen[tid] = now
            if polygon_box_distance(self.polygon_px, box) <= self.proximity_px:
                self.near_log[tid] = now
        horizon = now - max(self.exfil_window, self.prebind_window) - 5.0
        for tid in [t for t, ts in self.person_last_seen.items() if ts < horizon]:
            self.person_last_seen.pop(tid, None)
            self.near_log.pop(tid, None)

        if self.state == "COOLDOWN":
            if now >= self.cooldown_until:
                self.reset()
            return []
        if self.state == "CALIBRATING":
            self._calibrate(in_zone)
            return []
        return self._armed(now, in_zone, persons, tripwire_crossers)

    def _calibrate(self, in_zone: Sequence[AssetObservation]) -> None:
        self.calib_count += 1
        for obs in in_zone:
            best, best_d = None, self.match_px
            for cand in self.candidates:
                if cand.cls_name != obs.cls_name:
                    continue
                d = math.dist(cand.center, obs.center)
                if d <= best_d:
                    best, best_d = cand, d
            if best is None:
                self.candidates.append(_Candidate(obs.cls_name, obs.center))
            else:
                n = best.seen
                best.center = ((best.center[0] * n + obs.center[0]) / (n + 1), (best.center[1] * n + obs.center[1]) / (n + 1))
                best.seen += 1
        if self.calib_count >= self.calib_frames:
            self.baseline = [BaselineAsset(c.cls_name, c.center) for c in self.candidates if c.seen >= self.min_seen]
            self.candidates = []
            self.state = "ARMED"

    def _suspect_left(self, tid: int, now: float, persons: Dict[int, Box], crossers: Set[int]) -> Optional[str]:
        if tid in crossers:
            return "crossed_tripwire"
        if tid in persons:
            if polygon_box_distance(self.polygon_px, persons[tid]) > self.exfil_px:
                return "moved_away"
            return None
        last = self.person_last_seen.get(tid)
        if last is None or (now - last) >= self.left_view_seconds:
            return "left_camera_view"
        return None

    def _armed(self, now: float, in_zone: Sequence[AssetObservation], persons: Dict[int, Box], crossers: Set[int]) -> List[dict]:
        events: List[dict] = []
        unmatched = list(in_zone)
        for asset in self.baseline:
            match_idx, best_d = None, float("inf")
            for i, obs in enumerate(unmatched):
                if obs.cls_name != asset.cls_name:
                    continue
                d = math.dist(obs.center, asset.center)
                if d < best_d:
                    match_idx, best_d = i, d
            if match_idx is not None:
                unmatched.pop(match_idx)
                asset.missing_since = None  # present (or returned)
                asset.suspect_tid = None
                continue
            if asset.missing_since is None:
                asset.missing_since = now
        survivors: List[BaselineAsset] = []
        for asset in self.baseline:
            if asset.missing_since is None:
                survivors.append(asset)
                continue
            gone_for = now - asset.missing_since
            if gone_for > self.exfil_window:
                continue  # removed without an attributable exit: drop it from the baseline
            if gone_for >= self.grace_seconds and asset.suspect_tid is None:
                window_start = asset.missing_since - self.prebind_window
                near = [(ts, tid) for tid, ts in self.near_log.items() if ts >= window_start]
                if near:
                    asset.suspect_tid = max(near)[1]
            if asset.suspect_tid is not None:
                how = self._suspect_left(asset.suspect_tid, now, persons, crossers)
                if how is not None:
                    events.append(
                        {
                            "zone_id": self.zone_id,
                            "zone_name": self.name,
                            "missing_asset": asset.cls_name,
                            "suspect_tracker_id": int(asset.suspect_tid),
                            "exit_mode": how,
                            "seconds_since_removal": round(gone_for, 1),
                        }
                    )
                    continue
            survivors.append(asset)
        self.baseline = survivors
        if events:
            self.state = "COOLDOWN"  # re-arm (re-calibrate) after cooldown so remaining items stay protected
            self.cooldown_until = now + self.cooldown_seconds
        return events


# ============================================================== Use case D: fighting / assault
@dataclass
class PoseSample:
    t: float
    l_wrist: Optional[Point]
    r_wrist: Optional[Point]
    shoulder_y: Optional[float]
    height: float


@dataclass
class PersonPose:
    box: Box
    keypoints: Optional[np.ndarray] = None  # (17, 2)
    kp_conf: Optional[np.ndarray] = None  # (17,)
    fresh: bool = True  # pose re-estimated on this frame (vs. carried over)


@dataclass
class _PairState:
    hits: Deque[float] = field(default_factory=deque)
    peak: float = 0.0
    kinds: Set[str] = field(default_factory=set)


class FightDetector:
    """Pose-kinematics altercation detector (wrist velocity spikes + proximity, or knockdown)."""

    def __init__(
        self,
        wrist_speed_threshold: float = 2.2,  # body-heights / second
        iou_threshold: float = 0.12,
        center_factor: float = 1.1,
        knockdown_drop: float = 0.45,
        knockdown_window: float = 0.6,
        window_seconds: float = 1.5,
        min_frames: int = 18,
        history: int = 24,
        kp_min_conf: float = 0.3,
        max_plausible_speed: float = 15.0,
        lag: int = 3,
    ):
        self.wrist_speed_threshold = wrist_speed_threshold
        self.iou_threshold = iou_threshold
        self.center_factor = center_factor
        self.knockdown_drop = knockdown_drop
        self.knockdown_window = knockdown_window
        self.window_seconds = window_seconds
        self.min_frames = min_frames
        self.kp_min_conf = kp_min_conf
        self.max_plausible_speed = max_plausible_speed
        self.lag = lag
        self.history: Dict[int, Deque[PoseSample]] = {}
        self._history_len = history
        self.pairs: Dict[Tuple[int, int], _PairState] = {}

    def reset(self) -> None:
        self.history.clear()
        self.pairs.clear()

    def required_frames(self, fps: float) -> int:
        """>= 18 frames at 24 FPS (0.75 s sustained), scaled for slower pipelines."""
        if fps <= 0:
            return self.min_frames
        return max(4, min(self.min_frames, int(round(self.min_frames * fps / 24.0))))

    def _kp(self, pose: PersonPose, idx: int) -> Optional[Point]:
        if pose.keypoints is None or len(pose.keypoints) <= idx:
            return None
        conf = float(pose.kp_conf[idx]) if pose.kp_conf is not None and len(pose.kp_conf) > idx else 1.0
        x, y = float(pose.keypoints[idx][0]), float(pose.keypoints[idx][1])
        if conf < self.kp_min_conf or (x <= 0 and y <= 0):
            return None
        return x, y

    def _record(self, tid: int, now: float, pose: PersonPose) -> None:
        if not pose.fresh or pose.keypoints is None:
            return
        ls, rs = self._kp(pose, KP_L_SHOULDER), self._kp(pose, KP_R_SHOULDER)
        ys = [p[1] for p in (ls, rs) if p is not None]
        sample = PoseSample(
            t=now,
            l_wrist=self._kp(pose, KP_L_WRIST),
            r_wrist=self._kp(pose, KP_R_WRIST),
            shoulder_y=(sum(ys) / len(ys)) if ys else None,
            height=max(1.0, box_wh(pose.box)[1]),
        )
        self.history.setdefault(tid, deque(maxlen=self._history_len)).append(sample)

    def wrist_speed(self, tid: int) -> float:
        """max over wrists of ||w_t - w_{t-lag}|| / dt / person_height (body-heights per second)."""
        hist = self.history.get(tid)
        if not hist or len(hist) <= self.lag:
            return 0.0
        cur, old = hist[-1], hist[-1 - self.lag]
        dt = cur.t - old.t
        if dt <= 1e-6:
            return 0.0
        h = max(cur.height, old.height)
        best = 0.0
        for a, b in ((cur.l_wrist, old.l_wrist), (cur.r_wrist, old.r_wrist)):
            if a is None or b is None:
                continue
            v = math.dist(a, b) / dt / h
            if v <= self.max_plausible_speed:  # tracker swaps / keypoint teleports are not punches
                best = max(best, v)
        return best

    def knockdown(self, tid: int, now: float) -> bool:
        hist = self.history.get(tid)
        if not hist or hist[-1].shoulder_y is None:
            return False
        recent = [s for s in hist if now - s.t <= self.knockdown_window and s.shoulder_y is not None]
        if len(recent) < 2:
            return False
        h = max(s.height for s in recent)
        drop = recent[-1].shoulder_y - min(s.shoulder_y for s in recent[:-1])
        return drop / h > self.knockdown_drop

    def proximate(self, a: Box, b: Box) -> bool:
        if iou(a, b) >= self.iou_threshold:
            return True
        (ax, ay), (bx, by) = box_center(a), box_center(b)
        return math.hypot(ax - bx, ay - by) < self.center_factor * max(box_wh(a)[0], box_wh(b)[0])

    def update(self, now: float, persons: Dict[int, PersonPose], fps: float = 24.0) -> List[dict]:
        for tid, pose in persons.items():
            self._record(tid, now, pose)
        for tid in [t for t in self.history if t not in persons and now - self.history[t][-1].t > 2.0]:
            self.history.pop(tid, None)

        speeds = {tid: self.wrist_speed(tid) for tid in persons}
        downs = {tid: self.knockdown(tid, now) for tid in persons}
        required = self.required_frames(fps)
        events: List[dict] = []
        tids = sorted(persons)
        live_pairs = set()
        for i, ti in enumerate(tids):
            for tj in tids[i + 1 :]:
                if not self.proximate(persons[ti].box, persons[tj].box):
                    continue
                key = (ti, tj)
                live_pairs.add(key)
                peak = max(speeds[ti], speeds[tj])
                violent = peak > self.wrist_speed_threshold
                knocked = downs[ti] or downs[tj]
                st = self.pairs.setdefault(key, _PairState())
                while st.hits and now - st.hits[0] > self.window_seconds:
                    st.hits.popleft()
                if not st.hits:
                    st.peak, st.kinds = 0.0, set()
                if violent or knocked:
                    st.hits.append(now)
                    st.peak = max(st.peak, peak)
                    st.kinds.add("knockdown" if knocked and not violent else "strike")
                if len(st.hits) >= required:
                    events.append(
                        {
                            "involved_trackers": [int(ti), int(tj)],
                            "peak_wrist_velocity": round(st.peak, 2),
                            "interaction_type": "altercation_or_knockdown",
                            "signals": sorted(st.kinds),
                            "altercation_frames": len(st.hits),
                        }
                    )
                    self.pairs.pop(key, None)
        for key in [k for k in self.pairs if k not in live_pairs]:
            st = self.pairs[key]
            while st.hits and now - st.hits[0] > self.window_seconds:
                st.hits.popleft()
            if not st.hits:
                self.pairs.pop(key, None)
        return events
