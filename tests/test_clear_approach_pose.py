import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = ROOT / "module_1_back_end"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from backend.services.robot_motion_service import RobotMotionService  # noqa: E402


class TestClearApproachPose(unittest.TestCase):
    def test_open_position_uses_1_35m_standoff(self) -> None:
        pose = RobotMotionService.find_clear_approach_pose(
            robot_pose={"x": 0.0, "y": 0.0, "theta": 0.0},
            person_x=6.0,
            person_y=0.0,
            laser_coords=[],
        )
        self.assertAlmostEqual(pose["x"], 4.65, places=2)
        self.assertAlmostEqual(pose["y"], 0.0, places=2)
        self.assertAlmostEqual(pose["theta"], 0.0, places=2)

    def test_table_blocking_1_35m_pulls_back_to_clear_standoff(self) -> None:
        # Table right in front of user blocks 1.35m (x=4.65) and lateral shifts
        laser = [
            [4.65, 0.0],
            [4.65, 0.30],
            [4.65, -0.30],
            [6.0, 0.0],  # user
        ]
        pose = RobotMotionService.find_clear_approach_pose(
            robot_pose={"x": 0.0, "y": 0.0, "theta": 0.0},
            person_x=6.0,
            person_y=0.0,
            laser_coords=laser,
        )
        # Must pull back further than 1.35m standoff (so x < 4.65) and stay >= 0.75m clear
        self.assertLess(pose["x"], 4.65)
        for ox, oy in laser:
            self.assertGreaterEqual(math.hypot(ox - pose["x"], oy - pose["y"]), 0.75 - 1e-6)
        self.assertAlmostEqual(pose["theta"], 0.0, delta=0.1)

    def test_side_wall_shifts_laterally_into_clear_space(self) -> None:
        # Obstacle off to the right at (4.65, -0.60) blocks center and -0.30, leaves +0.30 clear (0.90m >= 0.75m)
        laser = [[4.65, -0.60]]
        pose = RobotMotionService.find_clear_approach_pose(
            robot_pose={"x": 0.0, "y": 0.0, "theta": 0.0},
            person_x=6.0,
            person_y=0.0,
            laser_coords=laser,
        )
        self.assertAlmostEqual(pose["x"], 4.65, places=2)
        self.assertAlmostEqual(pose["y"], 0.30, places=2)
        # Should still angle slightly toward the user at (6.0, 0.0)
        self.assertLess(pose["theta"], 0.0)


if __name__ == "__main__":
    unittest.main()
