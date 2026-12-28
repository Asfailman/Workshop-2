"""
End-to-end tests for the local DAMAN robot simulator (`scripts/mock_daman_bridge.py`),
Route-to-DAMAN motion planner (`RobotMotionService`), and `/api/v1/robot/*` endpoints.
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

from fastapi import HTTPException

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "module_1_back_end"
for p in (str(ROOT_DIR), str(BACKEND_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from scripts.mock_daman_bridge import (
    EStopRequest,
    ManualBaseRequest,
    ManualGestureRequest,
    MockDamanState,
    SimPatrolRequest,
    SimPingActivityRequest,
    SimReturnRequest,
    SimSummonRequest,
    create_mock_bridge_app,
)
from backend.api.v1.robot import (
    RobotDispatchRequest,
    RobotGestureRequest,
    RobotPlanRequest,
    RobotReturnRequest,
    RobotSummonRequest,
    dispatch_robot_motion,
    get_robot_status,
    plan_robot_motion,
    return_robot_to_patrol,
    router as robot_router,
    summon_robot_to_user,
    trigger_robot_gesture,
)
from backend.services.robot_motion_service import (
    RobotMotionService,
    chunk_forward_commands,
    chunk_turn_commands,
)
from backend.services.robot_patrol_service import RobotPatrolService


def _run_sync(coro):
    """Drive an async FastAPI endpoint coroutine synchronously without requiring sockets."""
    try:
        while True:
            coro.send(None)
    except StopIteration as done:
        return done.value


class _EndpointResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class TestMockDamanBridge(unittest.TestCase):
    def setUp(self):
        self.state = MockDamanState()
        self.app = create_mock_bridge_app(self.state)
        self.routes = {r.path: r.endpoint for r in self.app.routes if hasattr(r, "endpoint")}

    def _post_manual(self, **kwargs):
        return _run_sync(self.routes["/manual/base"](ManualBaseRequest(**kwargs)))

    def test_manual_base_kinematics_and_reset(self):
        r1 = self._post_manual(command="forward", amount=50, speed=200)
        self.assertEqual(r1["status"], "ok")
        self.assertAlmostEqual(r1["pose"]["x_m"], 0.5, places=3)
        self.assertAlmostEqual(r1["pose"]["y_m"], 0.0, places=3)

        r2 = self._post_manual(command="right", amount=90, speed=200)
        self.assertAlmostEqual(r2["pose"]["heading_deg"], 90.0, places=2)

        r3 = self._post_manual(command="forward", amount=50, speed=200)
        self.assertAlmostEqual(r3["pose"]["x_m"], 0.5, places=3)
        self.assertAlmostEqual(r3["pose"]["y_m"], 0.5, places=3)

        reset = _run_sync(self.routes["/sim/reset"]())
        self.assertEqual(reset["pose"], {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0})
        self.assertEqual(reset["command_count"], 0)

    def test_clamping_and_validation(self):
        clamped = self._post_manual(command="forward", amount=250, speed=999)
        self.assertTrue(clamped["clamped"])
        self.assertEqual(clamped["executed_amount"], 50)
        self.assertEqual(clamped["executed_speed"], 600)

        with self.assertRaises(HTTPException) as ctx:
            self._post_manual(command="jump", amount=10, speed=200)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_estop_blocks_motion_until_cleared(self):
        _run_sync(self.routes["/sim/estop"](EStopRequest(active=True)))
        with self.assertRaises(HTTPException) as ctx:
            self._post_manual(command="forward", amount=20, speed=200)
        self.assertEqual(ctx.exception.status_code, 409)

        stop_ok = self._post_manual(command="stop", amount=0, speed=200)
        self.assertEqual(stop_ok["command"], "stop")

        _run_sync(self.routes["/sim/estop"](EStopRequest(active=False)))
        resumed = self._post_manual(command="forward", amount=20, speed=200)
        self.assertEqual(resumed["status"], "ok")


class TestRobotMotionPlannerAndEndToEnd(unittest.TestCase):
    def setUp(self):
        self.motion_service = RobotMotionService()
        self.sim_state = MockDamanState()
        self.sim_app = create_mock_bridge_app(self.sim_state)
        self.sim_routes = {r.path: r.endpoint for r in self.sim_app.routes if hasattr(r, "endpoint")}

    def test_chunking_respects_daman_limits(self):
        # 1.01m = 101cm must not emit a 1cm tail below 2cm
        fwd = chunk_forward_commands(1.01, speed=200)
        self.assertEqual(sum(c["amount"] for c in fwd), 101)
        for c in fwd:
            self.assertGreaterEqual(c["amount"], 2)
            self.assertLessEqual(c["amount"], 50)

        turns = chunk_turn_commands(-135.0, speed=200)
        self.assertEqual([c["command"] for c in turns], ["left", "left"])
        self.assertEqual(sum(c["amount"] for c in turns), 135)
        for c in turns:
            self.assertGreaterEqual(c["amount"], 1)
            self.assertLessEqual(c["amount"], 90)

    def test_same_floor_route_plan_and_dispatch_to_mock_bridge(self):
        plan = self.motion_service.plan_from_route("MAIN_ENTRANCE", "B_A_L1_C_ACT")
        self.assertNotIn("error", plan)
        self.assertFalse(plan["paused_at_stairs"])
        self.assertGreater(plan["command_count"], 1)
        self.assertEqual(plan["commands"][-1]["command"], "stop")

        def _post_adapter(url, json=None, timeout=5):
            try:
                res = _run_sync(self.sim_routes["/manual/base"](ManualBaseRequest(**json)))
                return _EndpointResponse(200, res)
            except HTTPException as exc:
                return _EndpointResponse(exc.status_code, {"detail": exc.detail})

        dispatch = self.motion_service.dispatch_commands(
            plan["commands"],
            base_url="http://mock-bridge:8088",
            http_post=_post_adapter,
        )
        self.assertEqual(dispatch["status"], "dispatched")
        self.assertEqual(dispatch["executed_count"], plan["command_count"])

        sim_snapshot = _run_sync(self.sim_routes["/sim/state"]())
        self.assertEqual(sim_snapshot["last_command"], "stop")
        self.assertAlmostEqual(
            sim_snapshot["total_distance_m"],
            plan["total_planned_distance_m"],
            places=2,
        )

    def test_multifloor_route_pauses_at_stairs(self):
        plan = self.motion_service.plan_from_route("MAIN_ENTRANCE", "B_B_L2_AI_LAB_1")
        self.assertNotIn("error", plan)
        self.assertTrue(plan["paused_at_stairs"])
        self.assertIsNotNone(plan["stair_checkpoint"])
        self.assertEqual(plan["stair_checkpoint"]["type"], "STAIRS")
        self.assertEqual(plan["commands"][-1]["command"], "stop")

    def test_backend_robot_api_endpoints(self):
        route_paths = {r.path for r in robot_router.routes}
        self.assertTrue({"/status", "/plan", "/dispatch", "/stop"}.issubset(route_paths))

        status_resp = _run_sync(get_robot_status())
        self.assertIn("mode", status_resp)
        self.assertIn("base_url", status_resp)

        plan_resp = _run_sync(
            plan_robot_motion(
                RobotPlanRequest(start_id="MAIN_ENTRANCE", destination_id="B_B_L2_AI_LAB_1")
            )
        )
        self.assertTrue(plan_resp["paused_at_stairs"])

        dry_resp = _run_sync(
            dispatch_robot_motion(
                RobotDispatchRequest(
                    start_id="MAIN_ENTRANCE",
                    destination_id="B_A_L1_C_ACT",
                    dry_run=True,
                )
            )
        )
        self.assertEqual(dry_resp["dispatch"]["status"], "dry_run")


class TestRobotPatrolService(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store_path = Path(self.tmp_dir.name) / "patrol_paths.json"
        self.patrol_service = RobotPatrolService(store_path=self.store_path)
        self.sim_state = MockDamanState()
        self.sim_app = create_mock_bridge_app(self.sim_state)
        self.sim_routes = {r.path: r.endpoint for r in self.sim_app.routes if hasattr(r, "endpoint")}

    def tearDown(self):
        self.patrol_service.stop_patrol(http_post=self._sim_post_adapter)
        self.tmp_dir.cleanup()

    def _sim_post_adapter(self, url, json=None, timeout=5):
        try:
            res = _run_sync(self.sim_routes["/manual/base"](ManualBaseRequest(**json)))
            return _EndpointResponse(200, res)
        except HTTPException as exc:
            return _EndpointResponse(exc.status_code, {"detail": exc.detail})

    def test_points_closed_loop_repeats_three_laps_without_drift(self):
        # A(0,0) -> B(1,0) -> C(1,1) -> D(0,1) -> auto return to A(0,0)
        patrol = self.patrol_service.compile_closed_loop_from_points(
            name="square_patrol",
            points=[
                {"label": "A", "x_m": 0.0, "y_m": 0.0, "floor": 1},
                {"label": "B", "x_m": 1.0, "y_m": 0.0, "floor": 1},
                {"label": "C", "x_m": 1.0, "y_m": 1.0, "floor": 1},
                {"label": "D", "x_m": 0.0, "y_m": 1.0, "floor": 1},
            ],
            dwell_seconds=0.0,
        )
        self.assertEqual(patrol["loop_sequence"], ["A", "B", "C", "D", "A"])
        self.assertAlmostEqual(patrol["total_distance_m"], 4.0, places=2)

        self.patrol_service.start_patrol(
            "square_patrol",
            step_delay_s=0.0,
            dwell_seconds=0.0,
            max_laps=3,
            http_post=self._sim_post_adapter,
        )
        deadline = time.time() + 5.0
        while time.time() < deadline:
            st = self.patrol_service.get_patrol_status()
            if st["state"] != "RUNNING":
                break
            time.sleep(0.02)

        st = self.patrol_service.get_patrol_status()
        self.assertEqual(st["state"], "COMPLETED")
        self.assertEqual(st["laps_completed"], 3)

        snap = _run_sync(self.sim_routes["/sim/state"]())
        self.assertAlmostEqual(snap["pose"]["x_m"], 0.0, places=2)
        self.assertAlmostEqual(snap["pose"]["y_m"], 0.0, places=2)
        self.assertAlmostEqual(snap["pose"]["heading_deg"] % 360.0, 0.0, places=1)
        self.assertAlmostEqual(snap["total_distance_m"], 12.0, places=1)

    def test_teleop_recording_auto_closes_back_to_start(self):
        self.patrol_service.start_recording("teleop_loop")
        self.patrol_service.record_command("forward", 50, 200)
        self.patrol_service.record_command("right", 90, 200)
        self.patrol_service.record_command("forward", 50, 200)
        patrol = self.patrol_service.stop_recording(auto_close_loop=True, dwell_seconds=0.0)

        self.assertTrue(patrol["auto_closed_to_start"])
        self.assertEqual(patrol["source_type"], "teleop")

        self.patrol_service.start_patrol(
            "teleop_loop",
            step_delay_s=0.0,
            dwell_seconds=0.0,
            max_laps=1,
            http_post=self._sim_post_adapter,
        )
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if self.patrol_service.get_patrol_status()["state"] != "RUNNING":
                break
            time.sleep(0.02)

        snap = _run_sync(self.sim_routes["/sim/state"]())
        self.assertAlmostEqual(snap["pose"]["x_m"], 0.0, places=1)
        self.assertAlmostEqual(snap["pose"]["y_m"], 0.0, places=1)
        self.assertAlmostEqual(snap["pose"]["heading_deg"] % 360.0, 0.0, places=1)

    def test_non_stop_patrol_stops_cleanly_on_request_and_estop(self):
        self.patrol_service.compile_closed_loop_from_points(
            name="infinite_loop",
            points=[
                {"label": "A", "x_m": 0.0, "y_m": 0.0, "floor": 1},
                {"label": "B", "x_m": 0.5, "y_m": 0.0, "floor": 1},
            ],
            dwell_seconds=0.01,
        )
        self.patrol_service.start_patrol(
            "infinite_loop",
            step_delay_s=0.005,
            dwell_seconds=0.01,
            max_laps=None,
            http_post=self._sim_post_adapter,
        )
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if self.patrol_service.get_patrol_status()["laps_completed"] >= 2:
                break
            time.sleep(0.01)

        self.assertGreaterEqual(self.patrol_service.get_patrol_status()["laps_completed"], 2)
        stopped = self.patrol_service.stop_patrol(http_post=self._sim_post_adapter)
        self.assertEqual(stopped["state"], "IDLE")
        self.assertEqual(_run_sync(self.sim_routes["/sim/state"]())["last_command"], "stop")

        # E-stop aborts an active patrol immediately
        self.patrol_service.start_patrol(
            "infinite_loop",
            step_delay_s=0.01,
            dwell_seconds=0.01,
            max_laps=None,
            http_post=self._sim_post_adapter,
        )
        _run_sync(self.sim_routes["/sim/estop"](EStopRequest(active=True)))
        deadline = time.time() + 3.0
        while time.time() < deadline:
            if self.patrol_service.get_patrol_status()["state"] != "RUNNING":
                break
            time.sleep(0.01)
        self.assertEqual(self.patrol_service.get_patrol_status()["state"], "ERROR")

    def test_multifloor_and_same_floor_location_loops(self):
        with self.assertRaises(ValueError):
            self.patrol_service.compile_closed_loop_from_points(
                name="bad_stairs",
                points=[
                    {"label": "A", "x_m": 0.0, "y_m": 0.0, "floor": 1},
                    {"label": "B", "x_m": 1.0, "y_m": 0.0, "floor": 2},
                ],
            )

        with self.assertRaises(ValueError):
            self.patrol_service.compile_closed_loop_from_locations(
                name="bad_loc_stairs",
                location_ids=["MAIN_ENTRANCE", "B_B_L2_AI_LAB_1"],
            )

        loc_patrol = self.patrol_service.compile_closed_loop_from_locations(
            name="ftmk_ground_loop",
            location_ids=["MAIN_ENTRANCE", "B_A_L1_C_ACT", "B_B_L1_PROGRAMMING_LAB_1"],
        )
        self.assertEqual(
            loc_patrol["loop_sequence"],
            ["MAIN_ENTRANCE", "B_A_L1_C_ACT", "B_B_L1_PROGRAMMING_LAB_1", "MAIN_ENTRANCE"],
        )
        self.assertGreater(loc_patrol["command_count"], 5)

    def test_gesture_and_user_approach_summon(self):
        # 1. Mock bridge accepts upper-body gestures and blocks them on E-stop
        res = _run_sync(self.sim_routes["/manual/gesture"](ManualGestureRequest(gesture="hands_up", hold_seconds=1.5)))
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["gesture"], "hands_up")
        self.assertEqual(_run_sync(self.sim_routes["/sim/state"]())["last_gesture"], "hands_up")

        _run_sync(self.sim_routes["/sim/estop"](EStopRequest(active=True)))
        with self.assertRaises(HTTPException) as ctx:
            _run_sync(self.sim_routes["/manual/gesture"](ManualGestureRequest(gesture="wave")))
        self.assertEqual(ctx.exception.status_code, 409)
        _run_sync(self.sim_routes["/sim/estop"](EStopRequest(active=False)))

        # 2. Approach planner stops 15 cm short of user and clamps steps
        motion = RobotMotionService()
        plan = motion.plan_user_approach(bearing_deg=25.0, estimated_distance_cm=115.0, stop_distance_cm=15.0)
        self.assertFalse(plan["within_stop_zone"])
        self.assertEqual(plan["planned_forward_cm"], 100)
        self.assertEqual(plan["commands"][0]["command"], "right")
        self.assertEqual(plan["commands"][-1]["command"], "stop")

        close_plan = motion.plan_user_approach(bearing_deg=0.0, estimated_distance_cm=12.0, stop_distance_cm=15.0)
        self.assertTrue(close_plan["within_stop_zone"])
        self.assertEqual(close_plan["planned_forward_cm"], 0)

        # 3. /api/v1/robot/summon dry_run stops patrol and plans approach + hands_up gesture
        summon_res = _run_sync(
            summon_robot_to_user(
                RobotSummonRequest(
                    bearing_deg=-15.0,
                    estimated_distance_cm=85.0,
                    stop_distance_cm=15.0,
                    gesture="hands_up",
                    dry_run=True,
                )
            )
        )
        self.assertEqual(summon_res["plan"]["planned_forward_cm"], 70)
        self.assertEqual(summon_res["gesture"]["gesture"], "hands_up")

        # 4. Simulator standalone /sim/patrol and /sim/summon (stops 15 cm short of user)
        patrol_on = _run_sync(self.sim_routes["/sim/patrol"](SimPatrolRequest(active=True, step_delay_s=0.05)))
        self.assertTrue(patrol_on["patrol_active"])
        time.sleep(0.08)

        sim_summon = _run_sync(
            self.sim_routes["/sim/summon"](
                SimSummonRequest(bearing_deg=0.0, estimated_distance_cm=115.0, stop_distance_cm=15.0)
            )
        )
        self.assertFalse(sim_summon["patrol_active"])
        self.assertEqual(sim_summon["active_gesture"], "hands_up")
        self.assertEqual(sim_summon["last_speech"], "How can I help you?")
        self.assertIsNotNone(sim_summon["target_user"])
        dx = sim_summon["target_user"]["x_m"] - sim_summon["pose"]["x_m"]
        dy = sim_summon["target_user"]["y_m"] - sim_summon["pose"]["y_m"]
        self.assertAlmostEqual((dx * dx + dy * dy) ** 0.5, 0.15, places=2)
        self.assertTrue(sim_summon["conversation_active"])
        self.assertIsNotNone(sim_summon["anchor_pose"])

        # 5. Return to anchor pose & resume patrol
        returned = _run_sync(self.sim_routes["/sim/return"](SimReturnRequest(resume_patrol=True)))
        self.assertFalse(returned["conversation_active"])
        self.assertTrue(returned["patrol_active"])
        self.assertIsNone(returned["target_user"])
        _run_sync(self.sim_routes["/sim/patrol"](SimPatrolRequest(active=False)))

        # 6. /sim/state stays in conversation until /sim/return is triggered by the app
        _run_sync(self.sim_routes["/sim/reset"]())
        _run_sync(self.sim_routes["/sim/patrol"](SimPatrolRequest(active=True, step_delay_s=0.05)))
        _run_sync(
            self.sim_routes["/sim/summon"](
                SimSummonRequest(bearing_deg=0.0, estimated_distance_cm=65.0, stop_distance_cm=15.0)
            )
        )
        still_conversing = _run_sync(self.sim_routes["/sim/state"]())
        self.assertTrue(still_conversing["conversation_active"])
        _run_sync(self.sim_routes["/sim/return"](SimReturnRequest(resume_patrol=True)))
        after_return = _run_sync(self.sim_routes["/sim/state"]())
        self.assertFalse(after_return["conversation_active"])
        self.assertTrue(after_return["patrol_active"])
        _run_sync(self.sim_routes["/sim/patrol"](SimPatrolRequest(active=False)))

        # 7. Backend plan_return_to_pose & /api/v1/robot/return dry_run
        ret_plan = motion.plan_return_to_pose(
            current_pose={"x_m": 1.0, "y_m": 0.0, "heading_deg": 0.0},
            anchor_pose={"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0},
        )
        self.assertAlmostEqual(ret_plan["distance_m"], 1.0, places=2)
        self.assertEqual(ret_plan["commands"][-1]["command"], "stop")
        ret_api = _run_sync(return_robot_to_patrol(RobotReturnRequest(dry_run=True)))
        self.assertEqual(ret_api["dispatch"]["status"], "dry_run")

    def test_backend_summon_and_return_sync_with_mock_bridge(self):
        from fastapi.testclient import TestClient
        import backend.api.v1.robot as robot_api
        from backend.services.robot_motion_service import robot_motion_service

        sim_client = TestClient(self.sim_app)

        def _sim_post(url, json=None, timeout=5):
            path = "/" + url.split(":8088/", 1)[1]
            return sim_client.post(path, json=json)

        orig_dispatch = robot_motion_service.dispatch_commands
        orig_gesture = robot_motion_service.dispatch_gesture
        orig_post = robot_api.requests.post
        try:
            robot_motion_service.dispatch_commands = lambda cmds, **kw: orig_dispatch(cmds, http_post=_sim_post, **kw)
            robot_motion_service.dispatch_gesture = lambda gesture, **kw: orig_gesture(gesture, http_post=_sim_post, **kw)
            robot_api.requests.post = _sim_post

            # Start demo patrol on simulator, then summon via backend /api/v1/robot/summon
            sim_client.post("/sim/patrol", json={"active": True, "step_delay_s": 0.05})
            time.sleep(0.08)

            summon_res = _run_sync(
                summon_robot_to_user(
                    RobotSummonRequest(
                        bearing_deg=10.0,
                        estimated_distance_cm=95.0,
                        stop_distance_cm=15.0,
                        gesture="hands_up",
                        dry_run=False,
                        step_delay_s=0.0,
                    )
                )
            )
            self.assertEqual(summon_res["dispatch"]["status"], "dispatched")
            snap = sim_client.get("/sim/state").json()
            self.assertFalse(snap["patrol_active"])
            self.assertTrue(snap["conversation_active"])
            self.assertIsNotNone(snap["target_user"])
            self.assertEqual(snap["last_speech"], "How can I help you?")

            # Now return via backend /api/v1/robot/return and verify simulator returns & resumes patrol
            ret_res = _run_sync(return_robot_to_patrol(RobotReturnRequest(resume_patrol=True, dry_run=False, step_delay_s=0.0)))
            self.assertEqual(ret_res["dispatch"]["status"], "dispatched")
            snap_after = sim_client.get("/sim/state").json()
            self.assertFalse(snap_after["conversation_active"])
            self.assertTrue(snap_after["patrol_active"])
            self.assertIsNone(snap_after["target_user"])
        finally:
            robot_motion_service.dispatch_commands = orig_dispatch
            robot_motion_service.dispatch_gesture = orig_gesture
            robot_api.requests.post = orig_post
            sim_client.post("/sim/patrol", json={"active": False})


if __name__ == "__main__":
    unittest.main()
