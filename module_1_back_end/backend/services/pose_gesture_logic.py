"""Pure-Python torso-relative raised-hand and wave gesture tracker.

Designed for tracked COCO-17 person keypoints (e.g., YOLO11-Pose + ByteTrack)
at 1 m–10 m range while the robot is moving or turning. Zero external ML deps.
"""

from collections import deque
from dataclasses import dataclass, field
import math
from typing import Deque, Dict, List, Literal, Optional, Sequence, Tuple

Keypoint = Tuple[float, float, float]  # (x_px, y_px, confidence)
ActionType = Literal["raise_hand", "wave_summon"]

# COCO-17 keypoint indices
KP_NOSE = 0
KP_LEFT_SHOULDER = 5
KP_RIGHT_SHOULDER = 6
KP_LEFT_ELBOW = 7
KP_RIGHT_ELBOW = 8
KP_LEFT_WRIST = 9
KP_RIGHT_WRIST = 10

MIN_SHOULDER_CONF = 0.25
MIN_ELBOW_CONF = 0.25
MIN_ELBOW_RAISED_CONF = 0.35
MIN_WRIST_CONF = 0.28
MIN_WRIST_CONF_ELEVATED_ELBOW = 0.18
MIN_NOSE_CONF = 0.25


@dataclass(frozen=True)
class TrackedPersonPose:
    track_id: int
    bbox_xyxy: Tuple[float, float, float, float]
    keypoints: Sequence[Keypoint]
    timestamp_s: float


@dataclass(frozen=True)
class GestureDecision:
    track_id: int
    action: ActionType
    confidence: float
    bearing_deg: float
    estimated_distance_m: float


@dataclass
class _TrackState:
    last_seen_s: float
    hits: Deque[Optional[ActionType]] = field(default_factory=deque)
    left_wave: Deque[Tuple[float, float]] = field(default_factory=deque)
    right_wave: Deque[Tuple[float, float]] = field(default_factory=deque)


class PoseGestureTracker:
    """Evaluates multi-person COCO-17 poses relative to each person's torso."""

    def __init__(
        self,
        min_box_height_px: float = 40.0,
        hfov_deg: float = 62.0,
        confirm_hits: int = 4,
        confirm_window: int = 6,
        wave_window_s: float = 1.2,
        stale_track_s: float = 2.0,
        invert_bearing: bool = False,
    ) -> None:
        self.min_box_height_px = float(min_box_height_px)
        self.hfov_deg = float(hfov_deg)
        self.confirm_hits = max(1, int(confirm_hits))
        self.confirm_window = max(self.confirm_hits, int(confirm_window))
        self.wave_window_s = float(wave_window_s)
        self.stale_track_s = float(stale_track_s)
        self.invert_bearing = bool(invert_bearing)
        self._tracks: Dict[int, _TrackState] = {}

    def reset(self) -> None:
        self._tracks.clear()

    def update(
        self,
        poses: Sequence[TrackedPersonPose],
        frame_width: int,
        timestamp_s: float,
        frame_height: Optional[int] = None,
    ) -> Optional[GestureDecision]:
        self._prune_stale(timestamp_s)

        candidates: List[GestureDecision] = []
        safe_width = max(1.0, float(frame_width))
        safe_height = float(frame_height) if frame_height and frame_height > 0 else None

        for pose in poses:
            x1, y1, x2, y2 = pose.bbox_xyxy
            box_h = max(0.0, y2 - y1)
            if box_h < self.min_box_height_px or len(pose.keypoints) < 11:
                continue

            is_very_close = safe_height is not None and box_h >= 0.60 * safe_height

            state = self._tracks.get(pose.track_id)
            if state is None:
                state = _TrackState(
                    last_seen_s=timestamp_s,
                    hits=deque(maxlen=self.confirm_window),
                )
                self._tracks[pose.track_id] = state
            state.last_seen_s = timestamp_s

            action, conf, shoulder_mid_x = self._classify_person(
                pose,
                state,
                box_h,
                timestamp_s,
                is_very_close=is_very_close,
                frame_height=safe_height,
            )
            state.hits.append(action)

            active_hits = [a for a in state.hits if a is not None]
            if len(active_hits) < self.confirm_hits or action is None:
                continue

            # Upgrade to wave_summon if wave appeared in the confirmation window
            resolved_action: ActionType = (
                "wave_summon" if "wave_summon" in active_hits else "raise_hand"
            )
            center_x = shoulder_mid_x if shoulder_mid_x is not None else (x1 + x2) * 0.5
            center_x_norm = max(0.0, min(1.0, center_x / safe_width))
            bearing_deg = ((0.5 - center_x_norm) / 0.5) * (self.hfov_deg / 2.0)
            if self.invert_bearing:
                bearing_deg = -bearing_deg
            distance_m = self._estimate_distance_m(box_h, safe_width)
            if is_very_close:
                distance_m = min(distance_m, 1.2)

            candidates.append(
                GestureDecision(
                    track_id=pose.track_id,
                    action=resolved_action,
                    confidence=conf,
                    bearing_deg=bearing_deg,
                    estimated_distance_m=distance_m,
                )
            )

        if not candidates:
            return None

        # Pick closest confirmed person; tie-break wave over static raise_hand, then confidence
        candidates.sort(
            key=lambda d: (
                d.estimated_distance_m,
                0 if d.action == "wave_summon" else 1,
                -d.confidence,
            )
        )
        return candidates[0]

    def _classify_person(
        self,
        pose: TrackedPersonPose,
        state: _TrackState,
        box_h: float,
        timestamp_s: float,
        is_very_close: bool = False,
        frame_height: Optional[float] = None,
    ) -> Tuple[Optional[ActionType], float, Optional[float]]:
        kp = pose.keypoints
        nose = kp[KP_NOSE]
        ls = kp[KP_LEFT_SHOULDER]
        rs = kp[KP_RIGHT_SHOULDER]
        le = kp[KP_LEFT_ELBOW]
        re = kp[KP_RIGHT_ELBOW]
        lw = kp[KP_LEFT_WRIST]
        rw = kp[KP_RIGHT_WRIST]

        has_ls = ls[2] >= MIN_SHOULDER_CONF
        has_rs = rs[2] >= MIN_SHOULDER_CONF
        has_nose = nose[2] >= MIN_NOSE_CONF

        # Very close user (< 1.5m): allow palm/wrist detection even when shoulders/nose are cropped
        if is_very_close and frame_height is not None:
            upper_limit_y = 0.75 * frame_height
            close_wrist = None
            if lw[2] >= 0.40 and lw[1] <= upper_limit_y:
                close_wrist = lw
            if rw[2] >= 0.40 and rw[1] <= upper_limit_y:
                if close_wrist is None or rw[2] > close_wrist[2]:
                    close_wrist = rw
            if close_wrist is not None and not ((has_ls and has_rs) or (has_nose and (has_ls or has_rs))):
                return "raise_hand", float(close_wrist[2]), float(close_wrist[0])

        # Require valid upper body (both shoulders, or nose + one shoulder)
        if not ((has_ls and has_rs) or (has_nose and (has_ls or has_rs))):
            self._prune_wave_histories(state, timestamp_s)
            return None, 0.0, None

        if has_ls and has_rs:
            shoulder_mid_x = (ls[0] + rs[0]) * 0.5
            shoulder_scale = max(math.hypot(ls[0] - rs[0], ls[1] - rs[1]), box_h * 0.12, 1.0)
        else:
            ref_s = ls if has_ls else rs
            shoulder_mid_x = (ref_s[0] + nose[0]) * 0.5
            shoulder_scale = max(box_h * 0.22, 1.0)

        left_raised, left_raise_conf = (
            self._eval_arm_raised(lw, ls, le, shoulder_scale) if has_ls else (False, 0.0)
        )
        right_raised, right_raise_conf = (
            self._eval_arm_raised(rw, rs, re, shoulder_scale) if has_rs else (False, 0.0)
        )

        left_elbow_elevated = (
            has_ls and le[2] >= MIN_ELBOW_CONF and le[1] <= ls[1] + 0.15 * shoulder_scale
        )
        right_elbow_elevated = (
            has_rs and re[2] >= MIN_ELBOW_CONF and re[1] <= rs[1] + 0.15 * shoulder_scale
        )
        left_min_wave_conf = MIN_WRIST_CONF_ELEVATED_ELBOW if left_elbow_elevated else MIN_WRIST_CONF
        right_min_wave_conf = MIN_WRIST_CONF_ELEVATED_ELBOW if right_elbow_elevated else MIN_WRIST_CONF

        left_wave_ok = has_ls and lw[2] >= left_min_wave_conf and lw[1] <= ls[1] + 0.20 * shoulder_scale
        right_wave_ok = has_rs and rw[2] >= right_min_wave_conf and rw[1] <= rs[1] + 0.20 * shoulder_scale

        self._update_wave_queue(
            state.left_wave,
            timestamp_s,
            (lw[0] - shoulder_mid_x) / shoulder_scale if left_wave_ok else None,
        )
        self._update_wave_queue(
            state.right_wave,
            timestamp_s,
            (rw[0] - shoulder_mid_x) / shoulder_scale if right_wave_ok else None,
        )

        left_waving = left_wave_ok and self._is_oscillating(state.left_wave)
        right_waving = right_wave_ok and self._is_oscillating(state.right_wave)

        if left_waving or right_waving:
            conf = max(lw[2] if left_waving else 0.0, rw[2] if right_waving else 0.0)
            return "wave_summon", float(conf), shoulder_mid_x

        if left_raised or right_raised:
            conf = max(left_raise_conf if left_raised else 0.0, right_raise_conf if right_raised else 0.0)
            return "raise_hand", float(conf), shoulder_mid_x

        return None, 0.0, shoulder_mid_x

    @staticmethod
    def _eval_arm_raised(
        wrist: Keypoint,
        shoulder: Keypoint,
        elbow: Keypoint,
        scale: float,
    ) -> Tuple[bool, float]:
        # Standard wrist-above-shoulder check
        if wrist[2] >= MIN_WRIST_CONF and wrist[1] < shoulder[1] - 0.18 * scale:
            if elbow[2] < MIN_ELBOW_CONF or wrist[1] < elbow[1] + 0.10 * scale:
                return True, float(wrist[2])

        # Long-sleeve relaxed wrist check when elbow is already elevated
        elbow_elevated = elbow[2] >= MIN_ELBOW_CONF and elbow[1] < shoulder[1] + 0.05 * scale
        if elbow_elevated and wrist[2] >= MIN_WRIST_CONF_ELEVATED_ELBOW:
            if wrist[1] < shoulder[1] - 0.15 * scale and wrist[1] < elbow[1] + 0.10 * scale:
                return True, float(max(wrist[2], elbow[2]))

        # Sleeve-agnostic raised-elbow fallback when wrist is completely occluded/low-conf
        if elbow[2] >= MIN_ELBOW_RAISED_CONF and elbow[1] < shoulder[1] - 0.12 * scale:
            wrist_clearly_down = wrist[2] >= MIN_WRIST_CONF and wrist[1] > shoulder[1] + 0.10 * scale
            if not wrist_clearly_down:
                return True, float(elbow[2])

        return False, 0.0

    def _update_wave_queue(
        self,
        queue: Deque[Tuple[float, float]],
        timestamp_s: float,
        rel_x: Optional[float],
    ) -> None:
        cutoff = timestamp_s - self.wave_window_s
        while queue and queue[0][0] < cutoff:
            queue.popleft()
        if rel_x is not None:
            queue.append((timestamp_s, rel_x))

    def _prune_wave_histories(self, state: _TrackState, timestamp_s: float) -> None:
        self._update_wave_queue(state.left_wave, timestamp_s, None)
        self._update_wave_queue(state.right_wave, timestamp_s, None)

    @staticmethod
    def _is_oscillating(history: Deque[Tuple[float, float]]) -> bool:
        if len(history) < 4:
            return False
        xs = [pt[1] for pt in history]
        span = max(xs) - min(xs)
        if span < 0.35:
            return False

        path_len = 0.0
        reversals = 0
        prev_dir = 0
        for i in range(1, len(xs)):
            delta = xs[i] - xs[i - 1]
            path_len += abs(delta)
            if abs(delta) < 0.08:
                continue
            direction = 1 if delta > 0 else -1
            if prev_dir != 0 and direction != prev_dir:
                reversals += 1
            prev_dir = direction

        return path_len >= 1.6 * span and reversals >= 2

    def _estimate_distance_m(self, box_height_px: float, frame_width: float) -> float:
        half_fov_rad = math.radians(self.hfov_deg * 0.5)
        focal_px = frame_width / max(2.0 * math.tan(half_fov_rad), 1e-6)
        raw_m = 1.7 * focal_px / max(box_height_px, 1.0) * 0.75
        return max(0.5, min(12.0, raw_m))

    def _prune_stale(self, timestamp_s: float) -> None:
        stale_ids = [
            tid
            for tid, st in self._tracks.items()
            if timestamp_s - st.last_seen_s > self.stale_track_s
        ]
        for tid in stale_ids:
            del self._tracks[tid]
