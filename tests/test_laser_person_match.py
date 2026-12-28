import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.services.pose_gesture_logic import PoseGestureTracker, TrackedPersonPose  # noqa: E402
from backend.services.robot_motion_service import RobotMotionService  # noqa: E402


class TestLaserPersonMatch(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = RobotMotionService()
        self.pose = {"x": 0.0, "y": 0.0, "theta": 0.0}

    def test_closer_table_ignored_when_expected_distance_is_8m(self) -> None:
        laser = [
            [2.0, 0.0],   # closer table straight ahead -> must be ignored
            [3.2, 0.1],   # closer chair -> must be ignored
            [7.8, 0.2],   # actual user waving at ~8m -> must be selected
        ]
        target = self.svc.find_nearest_person_from_laser(
            laser,
            self.pose,
            bearing_deg=0.0,
            expected_distance_m=8.0,
        )
        self.assertIsNotNone(target)
        assert target is not None
        self.assertAlmostEqual(target["x"], 7.8, places=2)

    def test_side_wall_outside_tight_10deg_cone_is_ignored(self) -> None:
        # 18 deg off axis at 8m: x=7.61, y=2.47
        laser = [[7.61, 2.47]]
        target = self.svc.find_nearest_person_from_laser(
            laser,
            self.pose,
            bearing_deg=0.0,
            expected_distance_m=8.0,
        )
        self.assertIsNone(target)

    def test_returns_none_when_only_far_closer_obstacles_exist(self) -> None:
        # Triggers direct YOLO11-Pose (bearing, distance) fallback in _handle_camera_summon
        laser = [[1.8, 0.0], [2.5, -0.2]]
        target = self.svc.find_nearest_person_from_laser(
            laser,
            self.pose,
            bearing_deg=0.0,
            expected_distance_m=8.0,
        )
        self.assertIsNone(target)

    def test_invert_bearing_flips_sign_for_mirrored_front_camera(self) -> None:
        def _run(invert: bool) -> float:
            tracker = PoseGestureTracker(invert_bearing=invert)
            decision = None
            for i in range(6):
                t = i * 0.1
                cx = 960.0  # right side of 1280px image
                h = 180.0
                top_y = 180.0
                sw = h * 0.22
                sy = top_y + h * 0.18
                hs = sw * 0.5
                kp = [(cx, sy, 0.9) for _ in range(17)]
                kp[0] = (cx, top_y + h * 0.08, 0.9)
                kp[5] = (cx - hs, sy, 0.9)
                kp[6] = (cx + hs, sy, 0.9)
                kp[8] = (cx + hs, sy - 15.0, 0.9)
                kp[10] = (cx + hs, sy - 38.0, 0.9)
                p = TrackedPersonPose(1, (cx - hs, top_y, cx + hs, top_y + h), kp, t)
                decision = tracker.update([p], frame_width=1280, timestamp_s=t)
                if decision is not None:
                    break
            assert decision is not None
            return decision.bearing_deg

        normal_deg = _run(invert=False)
        inverted_deg = _run(invert=True)
        self.assertLess(normal_deg, 0.0)
        self.assertGreater(inverted_deg, 0.0)
        self.assertAlmostEqual(normal_deg, -inverted_deg, places=3)

    def test_wide_wall_or_table_cluster_is_rejected(self) -> None:
        # Flat 1.6m-wide table/wall segment at x=5.5 (inside 6.0m window)
        wall = [[5.5, y] for y in (-0.8, -0.5, -0.2, 0.1, 0.4, 0.7, 0.8)]
        target = self.svc.find_nearest_person_from_laser(
            wall,
            self.pose,
            bearing_deg=0.0,
            expected_distance_m=6.0,
        )
        self.assertIsNone(target)

    def test_narrow_person_cluster_is_accepted(self) -> None:
        # Wide table at x=5.5 (must be skipped) + narrow 0.35m person cluster at x=6.2
        wall = [[5.5, y] for y in (-0.8, -0.5, -0.2, 0.1, 0.4, 0.7, 0.8)]
        person = [[6.2, -0.15], [6.2, 0.0], [6.2, 0.15]]
        target = self.svc.find_nearest_person_from_laser(
            wall + person,
            self.pose,
            bearing_deg=0.0,
            expected_distance_m=6.0,
        )
        self.assertIsNotNone(target)
        assert target is not None
        self.assertAlmostEqual(target["x"], 6.2, places=2)


if __name__ == "__main__":
    unittest.main()
