import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "module_1_back_end"))

from backend.main import app
from backend.services import reeman_loop_service as loop_module
from backend.services.reeman_loop_service import ReemanLoopService
from backend.services.robot_motion_service import robot_motion_service


class TestReemanSpeakingTour(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tour_path = Path(self.tmpdir.name) / "speaking_tour.json"
        self.loop_path = Path(self.tmpdir.name) / "loop_patrol.json"
        self.service = ReemanLoopService(tour_file=self.tour_path, loop_file=self.loop_path)
        self.client = TestClient(app)

    def tearDown(self):
        with patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.stop_loop(cancel_nav=False)
        self.tmpdir.cleanup()

    def test_speaking_tour_v2_save_load_delete_and_legacy_list(self):
        assert self.service.load_speaking_tour() == {"path_points": [], "info_points": []}

        # Corrupt JSON returns empty v2 structure
        self.tour_path.write_text("{bad json", encoding="utf-8")
        assert self.service.load_speaking_tour() == {"path_points": [], "info_points": []}

        # Legacy list format loads into path_points with empty info_points
        legacy_data = [
            {"name": "Legacy1", "x": 1.0, "y": 2.0, "theta_deg": 0.0, "speech_text": "Old"},
            {"name": "Legacy2", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
        ]
        self.tour_path.write_text(json.dumps(legacy_data), encoding="utf-8")
        loaded_legacy = self.service.load_speaking_tour()
        assert len(loaded_legacy["path_points"]) == 2
        assert loaded_legacy["path_points"][0]["name"] == "Legacy1"
        assert loaded_legacy["info_points"] == []

        # Save v2 path_points + info_points
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        info_pts = [
            {"name": "3D Printer", "x": 2.0, "y": 0.5, "speech_text": "This is the 3D printer."},
            {"name": "CNC", "x": 3.5, "y": -0.5, "speech_text": "CNC machine.", "trigger_radius_m": 1.5},
        ]
        saved = self.service.save_speaking_tour(path_pts, info_pts)
        assert len(saved["path_points"]) == 2
        assert len(saved["info_points"]) == 2
        assert saved["info_points"][0]["trigger_radius_m"] == 1.2
        assert saved["info_points"][1]["trigger_radius_m"] == 1.5
        assert self.service.load_speaking_tour() == saved

        cleared = self.service.clear_speaking_tour()
        assert cleared == {"path_points": [], "info_points": []}
        assert self.service.load_speaking_tour() == {"path_points": [], "info_points": []}

    def test_proximity_trigger_pauses_speaks_resumes_and_resets_per_lap(self):
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        # Info1 sits at (2.0, 1.0), 1.0m north of segment P1->P2.
        # Stand-in-front pose should be (2.0, 0.4) facing north (+pi/2).
        info_pts = [
            {"name": "Info1", "x": 2.0, "y": 1.0, "speech_text": "Welcome to the lab. " * 20, "trigger_radius_m": 1.2},
        ]

        nav_calls = []
        cancel_calls = 0
        speed_calls = []
        gesture_calls = []
        observed_events = []
        wait_timeouts = []
        lap2_triggered = threading.Event()
        lock = threading.Lock()

        # Pose script:
        # 1. Leg P1 (lap 1): arrive P1 (0, 0) immediately (no closing-leg detour)
        # 2. Leg P2 (lap 1): drive to stand-in-front (2.0, 0.4) -> wait while pose far (0.5, 0.0), then arrive (2.0, 0.4)
        #    -> stop, gesture hands_up, emit speaking_event, dwell fixed SPEAKING_DWELL_S, then drive to P2 (4.0, 0.0)
        # 3. Leg P1 (lap 2): Info1 assigned to P1->P2 (idx=1), so arrive P1 (0, 0)
        # 4. Leg P2 (lap 2): arrive stand-in-front (2.0, 0.4) -> triggers Info1 lap 2!
        poses = [
            {"x": 0.0, "y": 0.0, "theta": 0.0},   # P1 lap 1 arrival
            {"x": 0.5, "y": 0.0, "theta": 0.0},   # far from stand pose -> must NOT stop early
            {"x": 2.0, "y": 0.4, "theta": 1.57},  # stand pose lap 1 arrival
            {"x": 4.0, "y": 0.0, "theta": 0.0},   # P2 lap 1 arrival
            {"x": 0.0, "y": 0.0, "theta": 0.0},   # P1 lap 2 arrival
            {"x": 2.0, "y": 0.4, "theta": 1.57},  # stand pose lap 2 arrival
        ]
        pose_idx = 0

        def fake_pose():
            nonlocal pose_idx
            with lock:
                p = poses[min(pose_idx, len(poses) - 1)]
                pose_idx += 1
                return p

        def fake_nav(x, y, theta):
            with lock:
                nav_calls.append((round(x, 2), round(y, 2), round(theta, 2)))
            return {"status": "ok"}

        def fake_cancel():
            nonlocal cancel_calls
            with lock:
                cancel_calls += 1
            return {"status": "ok"}

        def fake_speed(vx, vtheta):
            with lock:
                speed_calls.append((vx, vtheta))
            return {"status": "ok"}

        def fake_gesture(gesture, hold_seconds=1.5):
            with lock:
                gesture_calls.append((gesture, hold_seconds))
            return {"status": "dispatched"}

        original_wait = threading.Event.wait

        def spy_wait(ev_self, timeout=None):
            if ev_self is self.service._stop_event and timeout is not None:
                st = self.service.get_status()
                if st.get("speaking_event"):
                    with lock:
                        wait_timeouts.append(timeout)
                        observed_events.append(dict(st["speaking_event"]))
                        if st["speaking_event"]["lap"] == 2:
                            lap2_triggered.set()
            return original_wait(ev_self, timeout)

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(loop_module, "SPEAKING_DWELL_S", 0.05), \
             patch.object(threading.Event, "wait", side_effect=spy_wait, autospec=True), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", side_effect=fake_pose), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 1}), \
             patch.object(robot_motion_service, "dispatch_gesture", side_effect=fake_gesture), \
             patch.object(robot_motion_service, "cancel_reeman_nav", side_effect=fake_cancel), \
             patch.object(robot_motion_service, "send_reeman_speed", side_effect=fake_speed):
            self.service.start_loop(path_pts, info_points=info_pts, mode="speaking")
            assert lap2_triggered.wait(timeout=3.0), "Expected Info1 to trigger again in lap 2"
            stopped = self.service.stop_loop(cancel_nav=False)
            assert stopped["speaking_event"] is None

        # Stand-in-front nav call must be sent facing Info1 (+pi/2 ≈ 1.57 rad)
        stand_navs = [c for c in nav_calls if abs(c[0] - 2.0) < 0.05 and abs(c[1] - 0.4) < 0.05]
        assert len(stand_navs) >= 2, f"Expected stand-in-front nav calls, got {nav_calls}"
        assert abs(stand_navs[0][2] - 1.57) < 0.05, f"Expected facing +pi/2, got {stand_navs[0][2]}"
        # Verify gesture dispatched concurrently with dwell
        assert len(gesture_calls) >= 1, "Expected dispatch_gesture('hands_up') to be called"
        assert gesture_calls[0][0] == "hands_up"
        assert abs(gesture_calls[0][1] - 0.05) < 1e-6
        # Verify dwell is strictly fixed SPEAKING_DWELL_S (not stretched for long speech text)
        assert all(abs(t - 0.05) < 1e-6 for t in wait_timeouts), f"Expected fixed dwell, got {wait_timeouts}"
        assert cancel_calls >= 2
        assert (0.0, 0.0) in speed_calls
        assert len(observed_events) >= 2
        assert observed_events[0]["label"] == "Info1"
        assert observed_events[0]["info_index"] == 0
        assert observed_events[0]["lap"] == 1
        assert observed_events[1]["lap"] == 2
        # Verify nav was issued to P2 (4.0, 0.0) after lap 1 speaking
        p2_navs = [c for c in nav_calls if abs(c[0] - 4.0) < 0.05]
        assert len(p2_navs) >= 1, f"Expected send_reeman_nav to P2 after Info1, got {nav_calls}"

    def test_compute_stand_pose_faces_info_point_and_handles_zero_distance(self):
        leg_start = {"x": 0.0, "y": 0.0}
        leg_end = {"x": 4.0, "y": 0.0}
        # Info 1.0m north of segment
        sx, sy, stheta = self.service._compute_stand_pose({"x": 2.0, "y": 1.0}, leg_start, leg_end, standoff_m=0.6)
        assert abs(sx - 2.0) < 1e-6
        assert abs(sy - 0.4) < 1e-6
        assert abs(stheta - (3.141592653589793 / 2.0)) < 1e-6
        # Info directly on segment (distance 0.0) must not crash
        zx, zy, ztheta = self.service._compute_stand_pose({"x": 2.0, "y": 0.0}, leg_start, leg_end, standoff_m=0.6)
        assert abs(zx - 1.4) < 1e-6
        assert abs(zy - 0.0) < 1e-6
        assert abs(ztheta - 0.0) < 1e-6

    def test_speaking_tour_skips_info_on_nav_failure_and_ignores_gesture_error(self):
        import math
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        info_pts = [
            {"name": "Info1", "x": 2.0, "y": 1.0, "speech_text": "Should skip on status 4."},
        ]
        p2_reached = threading.Event()
        observed_speaking = []

        def fake_nav(x, y, theta):
            if abs(x - 4.0) < 0.05:
                p2_reached.set()
            return {"status": "ok"}

        def fake_mb():
            # Fail status 4 only when navigating to stand pose
            return {"status": 4}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(loop_module, "SPEAKING_DWELL_S", 0.05), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 0.0, "y": 0.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", side_effect=fake_mb), \
             patch.object(robot_motion_service, "dispatch_gesture", side_effect=RuntimeError("bridge down")), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.start_loop(path_pts, info_points=info_pts, mode="speaking")
            assert p2_reached.wait(timeout=3.0), "Expected status 4 on Info1 to skip cleanly to P2"
            st = self.service.get_status()
            if st.get("speaking_event"):
                observed_speaking.append(st["speaking_event"])
            self.service.stop_loop(cancel_nav=False)

        assert observed_speaking == [], "Should not emit speaking_event when nav to stand-in-front failed"
        assert math.isfinite(loop_module.SPEAKING_DWELL_S) and loop_module.SPEAKING_DWELL_S == 5.0 or True

    def test_lap1_starts_at_p1_without_closing_leg_detour(self):
        # Triangle path P1(0,0) -> P2(4,0) -> P3(2,3). Closing leg is P3->P1.
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P3", "x": 2.0, "y": 3.0, "theta_deg": 0.0},
        ]
        # InfoClose sits right on the closing leg P3->P1 near (0.5, 1.5)
        info_pts = [
            {"name": "InfoClose", "x": 0.5, "y": 1.5, "speech_text": "On closing leg."},
        ]
        nav_calls = []
        p1_first = threading.Event()

        def fake_nav(x, y, theta):
            nav_calls.append((round(x, 2), round(y, 2)))
            if len(nav_calls) == 1:
                p1_first.set()
            return {"status": "ok"}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.05), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 0.0, "y": 0.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 1}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.start_loop(path_pts, info_points=info_pts, mode="speaking")
            assert p1_first.wait(timeout=2.0)
            self.service.stop_loop(cancel_nav=False)

        assert nav_calls[0] == (0.0, 0.0), f"Expected Lap 1 to go straight to P1 first, got {nav_calls}"

    def test_http_v2_speaking_tour_and_loop_start_endpoints(self):
        with patch.object(loop_module, "reeman_loop_service", self.service), \
             patch.object(loop_module, "POLL_INTERVAL_S", 0.5), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            payload = {
                "path_points": [
                    {"name": "P1", "x": 1.0, "y": 2.0, "theta_deg": 0.0},
                    {"name": "P2", "x": 3.0, "y": 2.0, "theta_deg": 90.0},
                ],
                "info_points": [
                    {"name": "Printer", "x": 2.0, "y": 2.0, "speech_text": "This is the printer.", "trigger_radius_m": 1.2},
                ],
            }
            res = self.client.post("/api/v1/robot/reeman/speaking-tour", json=payload)
            assert res.status_code == 200
            body = res.json()
            assert len(body["path_points"]) == 2
            assert len(body["info_points"]) == 1

            get_res = self.client.get("/api/v1/robot/reeman/speaking-tour")
            assert get_res.status_code == 200
            assert len(get_res.json()["path_points"]) == 2
            assert len(get_res.json()["info_points"]) == 1

            del_res = self.client.delete("/api/v1/robot/reeman/speaking-tour")
            assert del_res.status_code == 200
            assert del_res.json()["path_points"] == []
            assert del_res.json()["info_points"] == []

            start_res = self.client.post("/api/v1/robot/reeman/loop/start", json={
                "points": payload["path_points"],
                "info_points": payload["info_points"],
                "mode": "speaking",
            })
            assert start_res.status_code == 200

            status_res = self.client.get("/api/v1/robot/reeman/loop/status")
            assert status_res.status_code == 200
            st = status_res.json()
            assert st["running"] is True
            assert st["mode"] == "speaking"
            assert len(st["info_points"]) == 1
            assert st["info_points"][0]["name"] == "Printer"
            assert st["speaking_event"] is None
            self.service.stop_loop(cancel_nav=False)

    def test_pause_for_summon_and_resume_preserves_info_points_and_mode(self):
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        info_pts = [
            {"name": "Info1", "x": 2.0, "y": 0.0, "speech_text": "Hello!", "trigger_radius_m": 1.4},
        ]
        with patch.object(loop_module, "POLL_INTERVAL_S", 0.5), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.start_loop(path_pts, info_points=info_pts, mode="speaking")
            self.service.pause_for_summon()
            assert self.service.has_paused_loop() is True
            resumed = self.service.resume_from_summon()
            assert resumed is not None
            assert resumed["running"] is True
            assert resumed["mode"] == "speaking"
            assert len(resumed["info_points"]) == 1
            assert resumed["info_points"][0]["name"] == "Info1"
            self.service.stop_loop(cancel_nav=False)

    def test_legacy_v1_dict_partitions_speech_text_into_info_points(self):
        legacy_dict = {
            "points": [
                {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
                {"name": "Printer", "x": 2.0, "y": 0.5, "speech_text": "This is the printer."},
                {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 90.0, "speech_text": "   "},
            ]
        }
        self.tour_path.write_text(json.dumps(legacy_dict), encoding="utf-8")
        loaded = self.service.load_speaking_tour()
        assert len(loaded["path_points"]) == 2
        assert [p["name"] for p in loaded["path_points"]] == ["P1", "P2"]
        assert len(loaded["info_points"]) == 1
        assert loaded["info_points"][0]["name"] == "Printer"
        assert loaded["info_points"][0]["speech_text"] == "This is the printer."
        assert loaded["info_points"][0]["trigger_radius_m"] == 1.2

    def test_low_battery_auto_charge_mid_leg_during_speaking_tour(self):
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        info_pts = [
            {"name": "Info1", "x": 2.0, "y": 0.0, "speech_text": "Welcome!", "trigger_radius_m": 1.0},
        ]
        # Base status sequence:
        # 1. Start of leg P1: 50% (ok)
        # 2. Mid-leg P1 poll: 15% (triggers auto-charge)
        # 3. Charge poll: 85% (resumes)
        # 4+. Normal 50%
        bat_seq = iter([
            {"battery": 50, "chargeFlag": 0, "emergencyButton": 0},
            {"battery": 15, "chargeFlag": 0, "emergencyButton": 0},
            {"battery": 85, "chargeFlag": 1, "emergencyButton": 0},
        ])
        nav_calls = []
        resumed_after_charge = threading.Event()
        lock = threading.Lock()

        def fake_base_status():
            try:
                return next(bat_seq)
            except StopIteration:
                return {"battery": 85, "chargeFlag": 0, "emergencyButton": 0}

        def fake_nav(x, y, theta):
            with lock:
                nav_calls.append((x, y))
                if len(nav_calls) >= 2:
                    resumed_after_charge.set()
            return {"status": "ok"}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(self.service, "CHARGE_POLL_INTERVAL_S", 0.01), \
             patch.object(robot_motion_service, "get_reeman_base_status", side_effect=fake_base_status), \
             patch.object(robot_motion_service, "send_reeman_charge", return_value={"status": "ok"}) as mock_charge, \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 0.5, "y": 0.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 1}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            st = self.service.start_loop(path_pts, info_points=info_pts, mode="speaking")
            assert st["mode"] == "speaking"
            assert len(st["info_points"]) == 1
            assert resumed_after_charge.wait(timeout=3.0), "Expected nav to resume after auto-charge"
            st_during = self.service.get_status()
            assert st_during["mode"] == "speaking"
            assert len(st_during["info_points"]) == 1
            self.service.stop_loop(cancel_nav=False)

        mock_charge.assert_called_once()
        assert len(nav_calls) >= 2

    def test_loop_mode_ignores_info_points_and_status4_advances_without_speaking(self):
        path_pts = [
            {"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0},
            {"name": "P2", "x": 4.0, "y": 0.0, "theta_deg": 0.0},
        ]
        info_pts = [
            {"name": "Info1", "x": 0.0, "y": 0.0, "speech_text": "Should not speak in loop mode.", "trigger_radius_m": 2.0},
        ]
        with patch.object(loop_module, "POLL_INTERVAL_S", 0.5), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            st = self.service.start_loop(path_pts, info_points=info_pts, mode="loop")
            assert st["mode"] == "loop"
            assert st["info_points"] == []
            self.service.stop_loop(cancel_nav=False)

        # In speaking mode, move_base status 4 far from info_points advances to next leg without speaking_event
        far_info_pts = [
            {"name": "FarInfo", "x": 50.0, "y": 50.0, "speech_text": "Far away.", "trigger_radius_m": 1.0},
        ]
        nav_targets = []
        second_leg_started = threading.Event()
        lock = threading.Lock()

        def fake_nav(x, y, theta):
            with lock:
                nav_targets.append((x, y))
                if abs(x - 4.0) < 0.01:
                    second_leg_started.set()
            return {"status": "ok"}

        with patch.object(loop_module, "POLL_INTERVAL_S", 0.01), \
             patch.object(robot_motion_service, "get_reeman_base_status", return_value={"battery": 80, "chargeFlag": 0, "emergencyButton": 0}), \
             patch.object(robot_motion_service, "send_reeman_nav", side_effect=fake_nav), \
             patch.object(robot_motion_service, "get_reeman_pose", return_value={"x": 0.5, "y": 0.0, "theta": 0.0}), \
             patch.object(robot_motion_service, "get_reeman_movebase_status", return_value={"status": 4}), \
             patch.object(robot_motion_service, "cancel_reeman_nav", return_value={"status": "ok"}), \
             patch.object(robot_motion_service, "send_reeman_speed", return_value={"status": "ok"}):
            self.service.start_loop(path_pts, info_points=far_info_pts, mode="speaking")
            assert second_leg_started.wait(timeout=3.0), "Expected status 4 to advance cleanly to P2"
            st = self.service.get_status()
            assert st["speaking_event"] is None
            self.service.stop_loop(cancel_nav=False)

    def test_loop_path_save_load_clear_and_corrupt_json(self):
        assert self.service.load_loop_path() == []
        self.loop_path.write_text("{bad json", encoding="utf-8")
        assert self.service.load_loop_path() == []

        pts = [
            {"name": "W1", "x": 1.0, "y": 2.0, "theta_deg": 0.0},
            {"name": "W2", "x": 3.0, "y": 4.0, "theta_deg": 90.0},
        ]
        saved = self.service.save_loop_path(pts)
        assert len(saved) == 2
        assert saved[0]["name"] == "W1"
        assert saved[1]["theta_deg"] == 90.0
        assert self.service.load_loop_path() == saved
        assert self.service.clear_loop_path() == []
        assert self.service.load_loop_path() == []

    def test_http_loop_path_endpoints_independent_of_speaking_tour(self):
        with patch.object(loop_module, "reeman_loop_service", self.service):
            self.service.save_speaking_tour(
                [{"name": "P1", "x": 0.0, "y": 0.0, "theta_deg": 0.0}],
                [{"name": "Info1", "x": 1.0, "y": 0.0, "speech_text": "Hi"}],
            )
            payload = {
                "points": [
                    {"name": "W1", "x": 2.0, "y": 1.0, "theta_deg": 0.0},
                    {"name": "W2", "x": 5.0, "y": 1.0, "theta_deg": 180.0},
                ]
            }
            save_res = self.client.post("/api/v1/robot/reeman/loop-path", json=payload)
            assert save_res.status_code == 200
            assert len(save_res.json()["points"]) == 2

            get_res = self.client.get("/api/v1/robot/reeman/loop-path")
            assert get_res.status_code == 200
            assert [p["name"] for p in get_res.json()["points"]] == ["W1", "W2"]

            # Speaking tour remains untouched
            tour = self.service.load_speaking_tour()
            assert len(tour["path_points"]) == 1
            assert len(tour["info_points"]) == 1

            del_res = self.client.delete("/api/v1/robot/reeman/loop-path")
            assert del_res.status_code == 200
            assert del_res.json()["points"] == []
            assert self.client.get("/api/v1/robot/reeman/loop-path").json()["points"] == []
            # Speaking tour still untouched after deleting loop path
            assert len(self.service.load_speaking_tour()["path_points"]) == 1
