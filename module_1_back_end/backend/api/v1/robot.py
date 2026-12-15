from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import ROBOT_DEFAULT_SPEED, ROBOT_IP, ROBOT_MODE, ROBOT_PORT, ROBOT_PROTOCOL, get_robot_base_url
from backend.services.robot_motion_service import robot_motion_service
from backend.services.robot_patrol_service import robot_patrol_service
from backend.services.vision_obstacle_service import vision_obstacle_service

router = APIRouter()


class WaypointInput(BaseModel):
    segment_distance_m: float = Field(..., ge=0.0)
    heading_deg: float = Field(default=0.0)


class RobotPlanRequest(BaseModel):
    start_id: Optional[str] = Field(default=None, description="Start location ID (e.g. MAIN_ENTRANCE)")
    destination_id: Optional[str] = Field(default=None, description="Target location ID (e.g. B_B_L2_AI_LAB_1)")
    waypoints: Optional[List[WaypointInput]] = Field(
        default=None,
        description="Optional explicit robot_waypoints from ftmk_map.html telemetry",
    )
    initial_heading_deg: Optional[float] = Field(default=None)
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)


class RobotDispatchRequest(RobotPlanRequest):
    dry_run: bool = Field(default=False, description="If true, plan only without calling BridgeServer")
    step_delay_s: float = Field(default=0.0, ge=0.0, le=2.0, description="Optional delay between commands")


@router.get("/status")
async def get_robot_status():
    """Return configured robot mode/URL and probe the active Reeman/DAMAN bridge."""
    base_url = get_robot_base_url()
    bridge_status: Dict[str, Any] = {"reachable": False}
    try:
        if ROBOT_PROTOCOL == "reeman":
            pose = robot_motion_service.get_reeman_pose(base_url=base_url)
            battery_check = robot_motion_service.check_and_handle_low_battery(base_url=base_url)
            if pose is not None or battery_check.get("checked"):
                bridge_status = {
                    "reachable": True,
                    "protocol": "reeman",
                    "pose": pose,
                    "battery_status": battery_check,
                }
        else:
            health_resp = requests.get(f"{base_url}/health", timeout=2)
            if health_resp.ok:
                bridge_status = {"reachable": True, "health": health_resp.json()}
                sim_resp = requests.get(f"{base_url}/sim/state", timeout=2)
                if sim_resp.ok:
                    bridge_status["sim_state"] = sim_resp.json()
    except Exception as exc:
        bridge_status["error"] = str(exc)

    return {
        "mode": ROBOT_MODE,
        "protocol": ROBOT_PROTOCOL,
        "robot_ip": ROBOT_IP,
        "robot_port": ROBOT_PORT,
        "base_url": base_url,
        "bridge": bridge_status,
    }


def _build_plan(req: RobotPlanRequest) -> Dict[str, Any]:
    if req.waypoints:
        return robot_motion_service.plan_from_waypoints(
            [wp.model_dump() for wp in req.waypoints],
            initial_heading_deg=req.initial_heading_deg,
            speed=req.speed,
        )
    if req.start_id and req.destination_id:
        plan = robot_motion_service.plan_from_route(
            req.start_id,
            req.destination_id,
            initial_heading_deg=req.initial_heading_deg,
            speed=req.speed,
        )
        if "error" in plan:
            raise HTTPException(status_code=400, detail=plan["error"])
        return plan
    raise HTTPException(
        status_code=400,
        detail="Provide either (start_id, destination_id) or non-empty waypoints.",
    )


@router.post("/plan")
async def plan_robot_motion(req: RobotPlanRequest):
    """Translate a route or waypoint list into safe, clamped DAMAN commands (dry run)."""
    return _build_plan(req)


@router.post("/dispatch")
async def dispatch_robot_motion(req: RobotDispatchRequest):
    """Translate a route/waypoints and dispatch commands to the configured BridgeServer."""
    plan = _build_plan(req)
    if req.dry_run:
        return {"plan": plan, "dispatch": {"status": "dry_run", "executed_count": 0}}

    dispatch_result = robot_motion_service.dispatch_commands(
        plan["commands"],
        step_delay_s=req.step_delay_s,
    )
    return {"plan": plan, "dispatch": dispatch_result}


class ReemanChargeRequest(BaseModel):
    point: str = Field(default="charging_pile", description="Saved charging position name")
    type: int = Field(default=0, ge=0, le=2, description="0=navigate & dock, 1=direct dock")


class ReemanNavRequest(BaseModel):
    x: float
    y: float
    theta: float = 0.0


@router.post("/charge")
async def return_robot_to_charge(req: ReemanChargeRequest = ReemanChargeRequest()):
    """Halt any active patrol and send the Reeman robot back to its charging port."""
    patrol_status = robot_patrol_service.stop_patrol()
    charge_result = robot_motion_service.send_reeman_charge(point=req.point, dock_type=req.type)
    return {"patrol": patrol_status, "charge": charge_result}


@router.post("/nav")
async def navigate_reeman_goal(req: ReemanNavRequest):
    """Send a Reeman map navigation goal `(x, y, theta)`."""
    nav_result = robot_motion_service.send_reeman_nav(req.x, req.y, req.theta)
    return {"nav": nav_result}


@router.post("/stop")
async def stop_robot():
    """Send an immediate stop command (and halt any active patrol loop)."""
    patrol_status = robot_patrol_service.stop_patrol()
    if ROBOT_PROTOCOL == "reeman":
        speed_stop = robot_motion_service.send_reeman_speed(0.0, 0.0)
        nav_cancel = robot_motion_service.cancel_reeman_nav()
        return {"patrol": patrol_status, "dispatch": speed_stop, "nav_cancel": nav_cancel}
    stop_dispatch = robot_motion_service.dispatch_commands(
        [{"command": "stop", "amount": 0, "speed": ROBOT_DEFAULT_SPEED}]
    )
    return {"patrol": patrol_status, "dispatch": stop_dispatch}


class TeleopCommandRequest(BaseModel):
    command: str = Field(..., description="forward, backward, left, right, stop")
    amount: int = Field(default=0, ge=0)
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)


class PatrolRecordStartRequest(BaseModel):
    name: str = Field(..., min_length=1, description="Name for the recorded patrol path")


class PatrolRecordStopRequest(BaseModel):
    auto_close_loop: bool = Field(
        default=True,
        description="Automatically compute return segment back to point A and realign heading",
    )
    dwell_seconds: float = Field(default=0.5, ge=0.0, le=30.0)
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)


class PatrolPointInput(BaseModel):
    label: Optional[str] = None
    x_m: Optional[float] = None
    y_m: Optional[float] = None
    x_pct: Optional[float] = None
    y_pct: Optional[float] = None
    floor: Optional[int] = None
    location_id: Optional[str] = None


class PatrolSaveRequest(BaseModel):
    name: str = Field(..., min_length=1)
    points: Optional[List[PatrolPointInput]] = None
    location_ids: Optional[List[str]] = None
    initial_heading_deg: float = Field(default=0.0)
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)
    dwell_seconds: float = Field(default=0.5, ge=0.0, le=30.0)


class PatrolStartRequest(BaseModel):
    name: str = Field(..., min_length=1)
    step_delay_s: float = Field(default=0.08, ge=0.0, le=2.0)
    dwell_seconds: Optional[float] = Field(default=None, ge=0.0, le=30.0)
    max_laps: Optional[int] = Field(default=None, ge=1, description="Leave null to loop non-stop")


class RobotGestureRequest(BaseModel):
    gesture: str = Field(..., min_length=1, description="Upper-body gesture name (e.g. hands_up, wave)")
    hold_seconds: float = Field(default=1.5, ge=0.0, le=10.0)


class RobotSummonRequest(BaseModel):
    bearing_deg: float = Field(default=0.0, ge=-180.0, le=180.0, description="User horizontal offset in degrees")
    estimated_distance_cm: float = Field(..., ge=0.0, le=1000.0, description="Estimated user distance in cm")
    stop_distance_cm: float = Field(default=15.0, ge=5.0, le=100.0, description="Target stop distance in cm")
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)
    gesture: str = Field(default="hands_up", description="Greeting gesture after stopping in front of user")
    dry_run: bool = Field(default=False)
    step_delay_s: float = Field(default=0.05, ge=0.0, le=2.0)


class RobotReturnRequest(BaseModel):
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)
    resume_patrol: bool = Field(default=True, description="Resume the last active patrol after returning to anchor")
    dry_run: bool = Field(default=False)
    step_delay_s: float = Field(default=0.05, ge=0.0, le=2.0)


@router.post("/teleop")
async def send_teleop_command(req: TeleopCommandRequest):
    """Send a manual DAMAN drive command and record it if teleop recording is active."""
    dispatch = robot_motion_service.dispatch_commands(
        [{"command": req.command, "amount": req.amount, "speed": req.speed}]
    )
    recording_status = robot_patrol_service.get_recording_status()
    if recording_status["recording"] and dispatch.get("status") == "dispatched":
        recording_status = robot_patrol_service.record_command(
            req.command, req.amount, req.speed
        )
    return {"dispatch": dispatch, "recording": recording_status}


@router.get("/patrol/list")
async def list_patrol_paths():
    """List all saved closed-loop patrol routes."""
    return {"patrols": robot_patrol_service.list_patrols()}


@router.get("/patrol/status")
async def get_patrol_status():
    """Return live status of the non-stop patrol runner and active teleop recording."""
    return robot_patrol_service.get_patrol_status()


@router.post("/patrol/record/start")
async def start_patrol_recording(req: PatrolRecordStartRequest):
    """Start capturing live teleop drive commands as a new patrol path."""
    try:
        return robot_patrol_service.start_recording(req.name)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/patrol/record/stop")
async def stop_patrol_recording(req: PatrolRecordStopRequest):
    """Finish teleop recording, optionally auto-close back to A, and save the patrol."""
    try:
        return robot_patrol_service.stop_recording(
            auto_close_loop=req.auto_close_loop,
            dwell_seconds=req.dwell_seconds,
            speed=req.speed,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/patrol/save")
async def save_patrol_loop(req: PatrolSaveRequest):
    """Compile [A, B, C, D] map points or campus location IDs into a closed loop back to A."""
    try:
        if req.points:
            return robot_patrol_service.compile_closed_loop_from_points(
                name=req.name,
                points=[pt.model_dump() for pt in req.points],
                initial_heading_deg=req.initial_heading_deg,
                speed=req.speed,
                dwell_seconds=req.dwell_seconds,
            )
        if req.location_ids:
            return robot_patrol_service.compile_closed_loop_from_locations(
                name=req.name,
                location_ids=req.location_ids,
                initial_heading_deg=req.initial_heading_deg,
                speed=req.speed,
                dwell_seconds=req.dwell_seconds,
            )
        raise ValueError("Provide either 'points' or 'location_ids'.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/patrol/start")
async def start_patrol_loop(req: PatrolStartRequest):
    """Start repeating the saved patrol path non-stop (or up to max_laps)."""
    try:
        return robot_patrol_service.start_patrol(
            name=req.name,
            step_delay_s=req.step_delay_s,
            dwell_seconds=req.dwell_seconds,
            max_laps=req.max_laps,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/patrol/stop")
async def stop_patrol_loop():
    """Immediately stop the repeating patrol loop and send a STOP command."""
    return robot_patrol_service.stop_patrol()


@router.delete("/patrol/{name}")
async def delete_patrol_path(name: str):
    """Delete a saved patrol path by name."""
    if not robot_patrol_service.delete_patrol(name):
        raise HTTPException(status_code=404, detail=f"Patrol '{name}' not found.")
    return {"status": "deleted", "name": name}


class RouteRecordStartRequest(BaseModel):
    start_id: str = Field(..., min_length=1, description="Starting location ID (e.g. ai_lab_1)")
    end_id: str = Field(..., min_length=1, description="Destination location ID (e.g. ai_lab_4)")
    start_name: Optional[str] = Field(default=None, description="Human-readable start name (e.g. AI Lab 1)")
    end_name: Optional[str] = Field(default=None, description="Human-readable destination name (e.g. AI Lab 4)")
    name: Optional[str] = Field(default=None, description="Optional route name; defaults to '<start> to <end>'")


class RouteRecordStopRequest(BaseModel):
    generate_reverse: bool = Field(
        default=True,
        description="Also generate and save the reverse route (end -> start)",
    )
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)


@router.get("/routes")
async def list_recorded_routes(
    start_id: Optional[str] = None,
    end_id: Optional[str] = None,
):
    """List saved Admin-recorded point-to-point guidance routes."""
    return {"routes": robot_patrol_service.list_routes(start_id=start_id, end_id=end_id)}


@router.post("/routes/record/start")
async def start_route_recording(req: RouteRecordStartRequest):
    """Start recording a point-to-point guidance route (e.g. AI Lab 1 -> AI Lab 4)."""
    route_name = (req.name or "").strip() or (
        f"{(req.start_name or req.start_id).strip()} to {(req.end_name or req.end_id).strip()}"
    )
    try:
        return robot_patrol_service.start_recording(
            name=route_name,
            route_type="point_to_point",
            start_id=req.start_id,
            start_name=req.start_name,
            end_id=req.end_id,
            end_name=req.end_name,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/routes/record/command")
async def record_route_command(req: TeleopCommandRequest):
    """Append a drive command executed directly via BridgeServer to the active recording."""
    try:
        return robot_patrol_service.record_command(req.command, req.amount, req.speed)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/routes/record/stop")
async def stop_route_recording(req: RouteRecordStopRequest):
    """Finish point-to-point route recording and save (without closing into a loop)."""
    try:
        return robot_patrol_service.stop_recording(
            auto_close_loop=False,
            speed=req.speed,
            generate_reverse=req.generate_reverse,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/routes/record/cancel")
async def cancel_route_recording():
    """Discard the active route recording session without saving."""
    return robot_patrol_service.cancel_recording()


@router.delete("/routes/{name}")
async def delete_recorded_route(name: str):
    """Delete a saved point-to-point route by name."""
    if not robot_patrol_service.delete_patrol(name):
        raise HTTPException(status_code=404, detail=f"Route '{name}' not found.")
    return {"status": "deleted", "name": name}


class GuidanceStartRequest(BaseModel):
    start_id: str = Field(..., min_length=1, description="Starting location ID (e.g. ai_lab_1)")
    destination_id: str = Field(..., min_length=1, description="Destination location ID (e.g. ai_lab_4)")
    start_name: Optional[str] = Field(default=None)
    destination_name: Optional[str] = Field(default=None)
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)
    step_delay_s: float = Field(default=0.08, ge=0.0, le=2.0)
    auto_return: bool = Field(default=True, description="Autonomously return to start_id after reaching destination")
    return_dwell_s: float = Field(default=2.5, ge=0.0, le=30.0)
    dry_run: bool = Field(default=False)


@router.post("/guidance/start")
async def start_user_guidance(req: GuidanceStartRequest):
    """Start robot guidance from start_id to destination_id (prefers Admin-recorded routes)."""
    try:
        return robot_patrol_service.start_guidance(
            start_id=req.start_id,
            destination_id=req.destination_id,
            start_name=req.start_name,
            destination_name=req.destination_name,
            speed=req.speed,
            step_delay_s=req.step_delay_s,
            auto_return=req.auto_return,
            return_dwell_s=req.return_dwell_s,
            dry_run=req.dry_run,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/guidance/status")
async def get_user_guidance_status():
    """Return live progress of the active point-to-point guidance escort."""
    return robot_patrol_service.get_guidance_status()


@router.post("/guidance/stop")
async def stop_user_guidance():
    """Immediately stop active guidance and send STOP to the robot."""
    robot_patrol_service.stop_patrol()
    return robot_patrol_service.get_guidance_status()


class VisionCameraRequest(BaseModel):
    camera_url: str = Field(default="", description="Robot camera stream URL (RTSP/MJPEG/HTTP) or device index")


class SimulatedObstacleInput(BaseModel):
    label: str = Field(default="person")
    sector: str = Field(default="center", description="left, center, or right")
    distance_cm: float = Field(default=12.0, ge=0.0, le=500.0)
    confidence: float = Field(default=0.95, ge=0.0, le=1.0)


class VisionSimulateRequest(BaseModel):
    obstacles: Optional[List[SimulatedObstacleInput]] = Field(
        default=None,
        description="Simulated camera detections, or null to clear simulation",
    )


@router.get("/vision/status")
async def get_vision_obstacle_status():
    """Return camera obstacle-detection configuration and latest clearance assessment."""
    return vision_obstacle_service.get_last_status()


@router.post("/vision/camera")
async def set_vision_camera_url(req: VisionCameraRequest):
    """Set or update the robot camera stream URL used for obstacle detection."""
    vision_obstacle_service.set_camera_url(req.camera_url)
    return vision_obstacle_service.get_last_status()


@router.post("/vision/simulate")
async def simulate_vision_obstacles(req: VisionSimulateRequest):
    """Inject or clear simulated camera obstacle detections for testing."""
    payload = [o.model_dump() for o in req.obstacles] if req.obstacles is not None else None
    return vision_obstacle_service.inject_obstacles(payload)


@router.post("/gesture")
async def trigger_robot_gesture(req: RobotGestureRequest):
    """Trigger an upper-body robot gesture (e.g. hands_up, wave) on the BridgeServer."""
    try:
        return robot_motion_service.dispatch_gesture(
            gesture=req.gesture,
            hold_seconds=req.hold_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/summon")
async def summon_robot_to_user(req: RobotSummonRequest):
    """Stop any active patrol, save anchor pose, approach user to within `stop_distance_cm`, and gesture."""
    live_sim_pose = None
    if ROBOT_MODE == "simulation":
        try:
            sim_state_resp = requests.get(f"{get_robot_base_url().rstrip('/')}/sim/state", timeout=2)
            if getattr(sim_state_resp, "status_code", 500) < 400:
                sim_data = sim_state_resp.json()
                if isinstance(sim_data, dict) and sim_data.get("pose"):
                    live_sim_pose = sim_data["pose"]
                    robot_patrol_service._last_pose = live_sim_pose
        except Exception:
            pass

    anchor_info = robot_patrol_service.save_summon_anchor(anchor_pose=live_sim_pose)
    patrol_status = robot_patrol_service.stop_patrol()
    if req.dry_run:
        plan = robot_motion_service.plan_user_approach(
            bearing_deg=req.bearing_deg,
            estimated_distance_cm=req.estimated_distance_cm,
            stop_distance_cm=req.stop_distance_cm,
            speed=req.speed,
        )
        return {
            "anchor": anchor_info,
            "patrol": patrol_status,
            "plan": plan,
            "dispatch": {"status": "dry_run", "executed_count": 0},
            "gesture": {"status": "dry_run", "gesture": req.gesture},
        }

    plan = robot_motion_service.plan_user_approach(
        bearing_deg=req.bearing_deg,
        estimated_distance_cm=req.estimated_distance_cm,
        stop_distance_cm=req.stop_distance_cm,
        speed=req.speed,
    )

    if ROBOT_MODE == "simulation":
        try:
            sim_resp = requests.post(
                f"{get_robot_base_url().rstrip('/')}/sim/summon",
                json={
                    "bearing_deg": req.bearing_deg,
                    "estimated_distance_cm": req.estimated_distance_cm,
                    "stop_distance_cm": req.stop_distance_cm,
                    "speed": req.speed,
                    "gesture": req.gesture,
                },
                timeout=20,
            )
            if getattr(sim_resp, "status_code", 500) < 400:
                sim_state = sim_resp.json()
                if isinstance(sim_state, dict) and sim_state.get("pose"):
                    robot_patrol_service._last_pose = sim_state["pose"]
                return {
                    "anchor": anchor_info,
                    "patrol": patrol_status,
                    "plan": plan,
                    "dispatch": {"status": "dispatched", "mode": "SIMULATION", "sim_state": sim_state},
                    "gesture": {"status": "dispatched", "gesture": req.gesture},
                }
        except Exception:
            pass

    dispatch_result = robot_motion_service.dispatch_commands(
        plan["commands"],
        step_delay_s=req.step_delay_s,
    )
    if isinstance(dispatch_result, dict) and dispatch_result.get("last_pose"):
        robot_patrol_service._last_pose = dispatch_result["last_pose"]
    gesture_result = robot_motion_service.dispatch_gesture(gesture=req.gesture)
    return {
        "anchor": anchor_info,
        "patrol": patrol_status,
        "plan": plan,
        "dispatch": dispatch_result,
        "gesture": gesture_result,
    }


@router.post("/return")
async def return_robot_to_patrol(req: RobotReturnRequest):
    """Return robot to the saved summon anchor pose and resume the recorded patrol."""
    status = robot_patrol_service.get_patrol_status()
    anchor_pose = status.get("summon_anchor_pose") or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}
    current_pose = status.get("last_pose") or anchor_pose
    plan = robot_motion_service.plan_return_to_pose(
        current_pose=current_pose,
        anchor_pose=anchor_pose,
        speed=req.speed,
    )
    if req.dry_run:
        return {
            "plan": plan,
            "dispatch": {"status": "dry_run", "executed_count": 0},
            "resumed_patrol": None,
        }

    if ROBOT_MODE == "simulation":
        try:
            resume_name, resume_step_idx = robot_patrol_service.consume_summon_resume()
            sim_should_resume = bool(req.resume_patrol and not resume_name)
            sim_resp = requests.post(
                f"{get_robot_base_url().rstrip('/')}/sim/return",
                json={"speed": req.speed, "resume_patrol": sim_should_resume},
                timeout=20,
            )
            if getattr(sim_resp, "status_code", 500) < 400:
                sim_state = sim_resp.json()
                if isinstance(sim_state, dict) and sim_state.get("pose"):
                    robot_patrol_service._last_pose = sim_state["pose"]
                resumed_patrol = None
                if req.resume_patrol and resume_name:
                    resumed_patrol = robot_patrol_service.start_patrol(
                        name=resume_name,
                        start_step_index=resume_step_idx,
                    )
                return {
                    "plan": plan,
                    "dispatch": {"status": "dispatched", "mode": "SIMULATION", "sim_state": sim_state},
                    "resumed_patrol": resumed_patrol,
                }
        except Exception:
            pass

    dispatch_result = robot_motion_service.dispatch_commands(
        plan["commands"],
        step_delay_s=req.step_delay_s,
    )
    resume_name, resume_step_idx = robot_patrol_service.consume_summon_resume()
    resumed_patrol = None
    if req.resume_patrol and resume_name:
        resumed_patrol = robot_patrol_service.start_patrol(
            name=resume_name,
            start_step_index=resume_step_idx,
        )
    return {
        "plan": plan,
        "dispatch": dispatch_result,
        "resumed_patrol": resumed_patrol,
    }


class ObstacleReportRequest(BaseModel):
    blocked: bool = Field(..., description="True when an obstacle is detected in front of the robot")
    source: str = Field(default="tablet_camera", description="Sensor source (tablet_camera, lidar, ultrasonic)")
    distance_cm: Optional[float] = Field(default=None, ge=0.0)
    left_clear: bool = Field(default=True)
    right_clear: bool = Field(default=True)


@router.post("/obstacle")
async def report_robot_obstacle(req: ObstacleReportRequest):
    """Report a front obstacle from the chest tablet camera or external sensor."""
    status = robot_patrol_service.report_obstacle(
        blocked=req.blocked,
        source=req.source,
        distance_cm=req.distance_cm,
        left_clear=req.left_clear,
        right_clear=req.right_clear,
    )
    return {"status": "recorded", "patrol": status}
