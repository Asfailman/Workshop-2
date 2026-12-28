import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.services.pose_gesture_logic import (  # noqa: E402
    GestureDecision,
    PoseGestureTracker,
    TrackedPersonPose,
)


def _make_person(
    track_id: int,
    cx: float,
    top_y: float,
    height: float,
    timestamp_s: float,
    left_wrist_rel: tuple[float, float] = (-0.55, 0.30),
    right_wrist_rel: tuple[float, float] = (0.55, 0.30),
    left_elbow_rel: tuple[float, float] = (-0.55, 0.05),
    right_elbow_rel: tuple[float, float] = (0.55, 0.05),
    conf: float = 0.9,
) -> TrackedPersonPose:
    """Create a synthetic COCO-17 person centered horizontally at cx."""
    shoulder_w = height * 0.22
    shoulder_y = top_y + height * 0.18
    nose_y = top_y + height * 0.08
    hip_y = top_y + height * 0.48
    half_s = shoulder_w * 0.5

    def _pt(rx: float, ry: float, c: float = conf) -> tuple[float, float, float]:
        return (cx + rx * shoulder_w, shoulder_y + ry * shoulder_w, c)

    kp = [(cx, shoulder_y, conf) for _ in range(17)]
    kp[0] = (cx, nose_y, conf)  # nose
    kp[5] = (cx - half_s, shoulder_y, conf)  # left shoulder
    kp[6] = (cx + half_s, shoulder_y, conf)  # right shoulder
    kp[7] = _pt(*left_elbow_rel)  # left elbow
    kp[8] = _pt(*right_elbow_rel)  # right elbow
    kp[9] = _pt(*left_wrist_rel)  # left wrist
    kp[10] = _pt(*right_wrist_rel)  # right wrist
    kp[11] = (cx - half_s * 0.8, hip_y, conf)  # left hip
    kp[12] = (cx + half_s * 0.8, hip_y, conf)  # right hip

    bbox = (cx - half_s * 1.3, top_y, cx + half_s * 1.3, top_y + height)
    return TrackedPersonPose(
        track_id=track_id,
        bbox_xyxy=bbox,
        keypoints=kp,
        timestamp_s=timestamp_s,
    )


class TestPoseGestureLogic(unittest.TestCase):
    def test_raise_hand_at_1m_5m_and_10m_scales_triggers(self) -> None:
        # 1m (~540px), 5m (~140px), 10m (~60px) in a 1280x720 frame
        for height in (540.0, 140.0, 60.0):
            tracker = PoseGestureTracker()
            decision = None
            for i in range(6):
                t = i * 0.1
                person = _make_person(
                    track_id=1,
                    cx=640.0,
                    top_y=120.0,
                    height=height,
                    timestamp_s=t,
                    right_elbow_rel=(0.55, -0.35),
                    right_wrist_rel=(0.60, -0.85),
                )
                decision = tracker.update([person], frame_width=1280, timestamp_s=t)
                if decision is not None:
                    break
            self.assertIsInstance(decision, GestureDecision, f"Expected trigger for height={height}")
            assert decision is not None
            self.assertEqual(decision.action, "raise_hand")
            self.assertEqual(decision.track_id, 1)
            self.assertAlmostEqual(decision.bearing_deg, 0.0, delta=2.0)

    def test_raise_hand_at_10m_scale_triggers(self) -> None:
        tracker = PoseGestureTracker(min_box_height_px=40.0)
        decision = None
        for i in range(6):
            t = i * 0.1
            person = _make_person(
                track_id=10,
                cx=960.0,  # right side -> negative bearing
                top_y=280.0,
                height=60.0,
                timestamp_s=t,
                left_elbow_rel=(-0.55, -0.35),
                left_wrist_rel=(-0.60, -0.80),
            )
            decision = tracker.update([person], frame_width=1280, timestamp_s=t)
            if decision is not None:
                break
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertEqual(decision.action, "raise_hand")
        self.assertLess(decision.bearing_deg, -10.0)
        self.assertGreaterEqual(decision.estimated_distance_m, 7.0)

    def test_wave_triggers_while_person_drifts(self) -> None:
        tracker = PoseGestureTracker()
        # Simulate robot turning/driving so person shifts +25px/frame across screen
        wave_offsets = [0.25, 0.85, 0.25, 0.85, 0.25, 0.85, 0.25, 0.85]
        actions = []
        for i, rx in enumerate(wave_offsets):
            t = i * 0.12
            person = _make_person(
                track_id=2,
                cx=400.0 + i * 25.0,
                top_y=200.0,
                height=200.0,
                timestamp_s=t,
                right_elbow_rel=(0.55, -0.25),
                right_wrist_rel=(rx, -0.55),
            )
            dec = tracker.update([person], frame_width=1280, timestamp_s=t)
            if dec is not None:
                actions.append(dec.action)
        self.assertIn("wave_summon", actions)

    def test_lateral_drift_without_wave_does_not_trigger(self) -> None:
        tracker = PoseGestureTracker()
        for i in range(12):
            t = i * 0.12
            person = _make_person(
                track_id=3,
                cx=300.0 + i * 40.0,
                top_y=200.0,
                height=220.0,
                timestamp_s=t,
                left_wrist_rel=(-0.55, 0.90),  # near waist
                right_wrist_rel=(0.55, 0.90),
            )
            dec = tracker.update([person], frame_width=1280, timestamp_s=t)
            self.assertIsNone(dec)

    def test_multi_person_selects_waving_background_person(self) -> None:
        tracker = PoseGestureTracker()
        wave_offsets = [0.25, 0.85, 0.25, 0.85, 0.25, 0.85, 0.25, 0.85]
        triggered = None
        for i, rx in enumerate(wave_offsets):
            t = i * 0.12
            fg_idle = _make_person(
                track_id=100,
                cx=640.0,
                top_y=100.0,
                height=480.0,  # very close
                timestamp_s=t,
            )
            bg_wave = _make_person(
                track_id=200,
                cx=280.0,
                top_y=250.0,
                height=110.0,  # far background
                timestamp_s=t,
                right_elbow_rel=(0.55, -0.25),
                right_wrist_rel=(rx, -0.60),
            )
            dec = tracker.update([fg_idle, bg_wave], frame_width=1280, timestamp_s=t)
            if dec is not None:
                triggered = dec
        self.assertIsNotNone(triggered)
        assert triggered is not None
        self.assertEqual(triggered.track_id, 200)
        self.assertIn(triggered.action, ("raise_hand", "wave_summon"))

    def test_simultaneous_triggers_pick_closest_then_wave(self) -> None:
        tracker = PoseGestureTracker()
        decision = None
        for i in range(6):
            t = i * 0.1
            far = _make_person(
                track_id=11,
                cx=300.0,
                top_y=260.0,
                height=100.0,
                timestamp_s=t,
                right_elbow_rel=(0.55, -0.35),
                right_wrist_rel=(0.60, -0.85),
            )
            near = _make_person(
                track_id=12,
                cx=900.0,
                top_y=150.0,
                height=320.0,
                timestamp_s=t,
                right_elbow_rel=(0.55, -0.35),
                right_wrist_rel=(0.60, -0.85),
            )
            decision = tracker.update([far, near], frame_width=1280, timestamp_s=t)
            if decision is not None:
                break
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertEqual(decision.track_id, 12)

    def test_confirmation_window_requires_4_of_6_hits(self) -> None:
        tracker = PoseGestureTracker(confirm_hits=4, confirm_window=6)
        # Only 3 raised-hand frames -> must not trigger
        for i in range(3):
            person = _make_person(
                track_id=5,
                cx=640.0,
                top_y=180.0,
                height=200.0,
                timestamp_s=i * 0.1,
                right_elbow_rel=(0.55, -0.35),
                right_wrist_rel=(0.60, -0.85),
            )
            self.assertIsNone(tracker.update([person], frame_width=1280, timestamp_s=i * 0.1))

        # 4th raised-hand frame -> triggers
        person4 = _make_person(
            track_id=5,
            cx=640.0,
            top_y=180.0,
            height=200.0,
            timestamp_s=0.3,
            right_elbow_rel=(0.55, -0.35),
            right_wrist_rel=(0.60, -0.85),
        )
        self.assertIsNotNone(tracker.update([person4], frame_width=1280, timestamp_s=0.3))

    def test_stale_track_history_is_cleaned_up(self) -> None:
        tracker = PoseGestureTracker(stale_track_s=2.0)
        p = _make_person(
            track_id=77,
            cx=640.0,
            top_y=180.0,
            height=200.0,
            timestamp_s=0.0,
            right_elbow_rel=(0.55, -0.35),
            right_wrist_rel=(0.60, -0.85),
        )
        tracker.update([p], frame_width=1280, timestamp_s=0.0)
        self.assertIn(77, tracker._tracks)
        tracker.update([], frame_width=1280, timestamp_s=3.0)
        self.assertNotIn(77, tracker._tracks)

    def test_long_sleeve_obscured_wrist_triggers_via_raised_elbow(self) -> None:
        tracker = PoseGestureTracker()
        decision = None
        for i in range(6):
            t = i * 0.1
            person = _make_person(
                track_id=88,
                cx=640.0,
                top_y=180.0,
                height=180.0,
                timestamp_s=t,
                right_elbow_rel=(0.60, -0.35),
                right_wrist_rel=(0.60, -0.80),
            )
            # Simulate long sleeve dropping wrist confidence to 0.10 while elbow stays visible
            kp = list(person.keypoints)
            kp[10] = (kp[10][0], kp[10][1], 0.10)
            person = TrackedPersonPose(
                track_id=person.track_id,
                bbox_xyxy=person.bbox_xyxy,
                keypoints=kp,
                timestamp_s=t,
            )
            decision = tracker.update([person], frame_width=1280, timestamp_s=t)
            if decision is not None:
                break
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertEqual(decision.action, "raise_hand")

    def test_long_sleeve_elbow_raised_but_wrist_clearly_down_does_not_trigger(self) -> None:
        tracker = PoseGestureTracker()
        for i in range(6):
            t = i * 0.1
            person = _make_person(
                track_id=89,
                cx=640.0,
                top_y=180.0,
                height=180.0,
                timestamp_s=t,
                right_elbow_rel=(0.60, -0.25),
                right_wrist_rel=(0.50, 0.35),  # clearly below shoulder
            )
            self.assertIsNone(tracker.update([person], frame_width=1280, timestamp_s=t))

    def test_long_sleeve_low_conf_wrist_waves_with_elevated_elbow(self) -> None:
        tracker = PoseGestureTracker()
        wave_offsets = [0.25, 0.85, 0.25, 0.85, 0.25, 0.85, 0.25, 0.85]
        actions = []
        for i, rx in enumerate(wave_offsets):
            t = i * 0.12
            person = _make_person(
                track_id=90,
                cx=500.0,
                top_y=180.0,
                height=180.0,
                timestamp_s=t,
                right_elbow_rel=(0.55, -0.10),
                right_wrist_rel=(rx, -0.55),
            )
            kp = list(person.keypoints)
            kp[10] = (kp[10][0], kp[10][1], 0.21)  # below 0.28, above 0.18
            person = TrackedPersonPose(
                track_id=person.track_id,
                bbox_xyxy=person.bbox_xyxy,
                keypoints=kp,
                timestamp_s=t,
            )
            dec = tracker.update([person], frame_width=1280, timestamp_s=t)
            if dec is not None:
                actions.append(dec.action)
        self.assertIn("wave_summon", actions)

    def test_very_close_user_palm_only_without_shoulders_triggers_near_distance(self) -> None:
        tracker = PoseGestureTracker()
        decision = None
        for i in range(6):
            t = i * 0.1
            kp = [(0.0, 0.0, 0.0) for _ in range(17)]
            # Only wrist/palm clearly visible in upper half of 1280x720 frame
            kp[10] = (640.0, 260.0, 0.85)
            close_person = TrackedPersonPose(
                track_id=99,
                bbox_xyxy=(200.0, 50.0, 1000.0, 650.0),  # box_h=600px >= 0.60 * 720
                keypoints=kp,
                timestamp_s=t,
            )
            decision = tracker.update(
                [close_person],
                frame_width=1280,
                timestamp_s=t,
                frame_height=720,
            )
            if decision is not None:
                break
        self.assertIsNotNone(decision)
        assert decision is not None
        self.assertEqual(decision.action, "raise_hand")
        self.assertLessEqual(decision.estimated_distance_m, 1.5)


if __name__ == "__main__":
    unittest.main()
