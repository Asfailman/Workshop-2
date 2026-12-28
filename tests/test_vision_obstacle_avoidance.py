import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "module_1_back_end"))

from backend.main import app  # noqa: E402
from backend.services.robot_patrol_service import RobotPatrolService  # noqa: E402
from backend.services.vision_obstacle_service import VisionObstacleService  # noqa: E402


def test_vision_obstacle_15cm_threshold_and_sector_recommendation():
    vision = VisionObstacleService(stop_threshold_cm=15.0)

    # Person at 30 cm (> 15 cm) -> clear
    clear = vision.inject_obstacles([{"label": "person", "sector": "center", "distance_cm": 30.0}])
    assert clear["center_blocked"] is False
    assert clear["recommended_turn"] is None

    # Person at 12 cm in center + chair on right -> must stop and recommend left
    blocked = vision.inject_obstacles([
        {"label": "person", "sector": "center", "distance_cm": 12.0},
        {"label": "chair", "sector": "right", "distance_cm": 18.0},
    ])
    assert blocked["center_blocked"] is True
    assert blocked["nearest_label"] == "person"
    assert blocked["nearest_distance_cm"] == 12.0
    assert blocked["left_clear"] is True
    assert blocked["right_clear"] is False
    assert blocked["recommended_turn"] == "left"


def test_guidance_stops_at_15cm_detours_and_resumes(tmp_path):
    vision = VisionObstacleService(stop_threshold_cm=15.0)
    svc = RobotPatrolService(
        store_path=tmp_path / "detour_routes.json",
        obstacle_service=vision,
    )

    svc.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        start_name="AI Lab 1",
        end_id="ai_lab_4",
        end_name="AI Lab 4",
    )
    svc.record_command("forward", 30, 200)
    svc.record_command("forward", 20, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=False)

    # Place a person 10 cm ahead in center (right side blocked -> should detour left)
    # After the first detour check clears, clear simulated obstacle so detour forwards proceed
    calls = {"n": 0}
    orig_assess = vision.assess_clearance

    from backend.services.vision_obstacle_service import DetectedObstacle

    def dynamic_assess(stop_threshold_cm=None):
        calls["n"] += 1
        if calls["n"] <= 2:
            vision._simulated_obstacles = [
                DetectedObstacle(label="person", sector="center", distance_cm=10.0),
                DetectedObstacle(label="chair", sector="right", distance_cm=15.0),
            ]
        else:
            vision._simulated_obstacles = []
        return orig_assess(stop_threshold_cm=stop_threshold_cm)

    vision.assess_clearance = dynamic_assess

    dispatched = []

    class DummyResp:
        status_code = 200

        def json(self):
            return {"status": "ok"}

    def fake_post(url, json=None, timeout=5):
        dispatched.append(json)
        return DummyResp()

    svc.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        step_delay_s=0.0,
        auto_return=False,
        http_post=fake_post,
    )
    if svc._runner_thread is not None:
        svc._runner_thread.join(timeout=3.0)

    status = svc.get_guidance_status()
    assert status["state"] == "COMPLETED"
    assert status["detour_count"] == 1

    cmds = [c["command"] for c in dispatched]
    # Initial safety stop -> obstacle stop -> left detour (left, fwd, right, fwd, right, fwd, left) -> original 2 forwards -> final stop
    assert cmds[:4] == ["stop", "stop", "left", "forward"]
    assert cmds[-3:] == ["forward", "forward", "stop"]


def test_vision_api_endpoints():
    client = TestClient(app)

    r_sim = client.post(
        "/api/v1/robot/vision/simulate",
        json={"obstacles": [{"label": "person", "sector": "center", "distance_cm": 11.5}]},
    )
    assert r_sim.status_code == 200
    assert r_sim.json()["center_blocked"] is True
    assert r_sim.json()["nearest_label"] == "person"

    r_status = client.get("/api/v1/robot/vision/status")
    assert r_status.status_code == 200
    assert r_status.json()["last_assessment"]["center_blocked"] is True

    # Clear simulation
    r_clear = client.post("/api/v1/robot/vision/simulate", json={"obstacles": None})
    assert r_clear.status_code == 200
    assert r_clear.json()["center_blocked"] is False


def test_camera_watchdog_stops_robot_if_live_stream_fails(tmp_path):
    # Live camera URL configured, but stream cannot be read -> camera_healthy=False -> safe stop
    vision = VisionObstacleService(camera_url="http://127.0.0.1:59999/unavailable", stop_threshold_cm=15.0)
    svc = RobotPatrolService(
        store_path=tmp_path / "watchdog_routes.json",
        obstacle_service=vision,
    )
    svc.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        end_id="ai_lab_4",
    )
    svc.record_command("forward", 30, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=False)

    dispatched = []

    class DummyResp:
        status_code = 200

        def json(self):
            return {"status": "ok"}

    def fake_post(url, json=None, timeout=5):
        dispatched.append(json)
        return DummyResp()

    svc.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        step_delay_s=0.0,
        auto_return=False,
        http_post=fake_post,
    )
    if svc._runner_thread is not None:
        svc._runner_thread.join(timeout=3.0)

    status = svc.get_guidance_status()
    assert status["state"] == "ERROR"
    assert "Camera stream lost" in (status["last_error"] or "")
    # Robot must only receive stop commands, never forward
    assert all(c["command"] == "stop" for c in dispatched)


def test_all_sides_blocked_stops_safely_without_collision(tmp_path):
    vision = VisionObstacleService(stop_threshold_cm=15.0)
    vision.inject_obstacles([
        {"label": "person", "sector": "center", "distance_cm": 10.0},
        {"label": "chair", "sector": "left", "distance_cm": 15.0},
        {"label": "chair", "sector": "right", "distance_cm": 15.0},
    ])
    svc = RobotPatrolService(
        store_path=tmp_path / "blocked_routes.json",
        obstacle_service=vision,
    )
    svc.start_recording(
        name="AI Lab 1 to AI Lab 4",
        route_type="point_to_point",
        start_id="ai_lab_1",
        end_id="ai_lab_4",
    )
    svc.record_command("forward", 30, 200)
    svc.stop_recording(auto_close_loop=False, generate_reverse=False)

    dispatched = []

    class DummyResp:
        status_code = 200

        def json(self):
            return {"status": "ok"}

    def fake_post(url, json=None, timeout=5):
        dispatched.append(json)
        return DummyResp()

    svc.start_guidance(
        start_id="ai_lab_1",
        destination_id="ai_lab_4",
        step_delay_s=0.0,
        auto_return=False,
        http_post=fake_post,
    )
    if svc._runner_thread is not None:
        svc._runner_thread.join(timeout=3.0)

    status = svc.get_guidance_status()
    assert "Blocked on all sides" in (status["obstacle_alert"] or "")
    assert all(c["command"] == "stop" for c in dispatched)
