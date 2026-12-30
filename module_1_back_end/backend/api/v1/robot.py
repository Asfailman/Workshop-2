import math
import threading
import time
from typing import Any, Dict, List, Literal, Optional

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.core.config import ROBOT_DEFAULT_SPEED, ROBOT_IP, ROBOT_MODE, ROBOT_PORT, ROBOT_PROTOCOL, get_robot_base_url
from backend.services.robot_motion_service import (
    DEFAULT_MANUAL_SPEED_MPS,
    DEFAULT_PATH_SPEED_MPS,
    clamp_speed_mps,
    compute_reeman_teleop_velocity,
    robot_motion_service,
)
from backend.services.robot_patrol_service import robot_patrol_service
from backend.services import reeman_loop_service as loop_module
from backend.services.vision_obstacle_service import vision_obstacle_service
from backend.services.camera_gesture_service import camera_gesture_service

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
    type: int = Field(default=1, ge=0, le=2, description="1=navigate & dock, 0=direct dock")


class ReemanNavRequest(BaseModel):
    x: float
    y: float
    theta: float = 0.0


_charge_state_lock = threading.Lock()
_returning_to_charge: bool = False
_charge_started_at: float = 0.0
_charge_saw_unplugged: bool = False
_CHARGE_MIN_DISPLAY_S: float = 4.0


def set_returning_to_charge(active: bool) -> None:
    global _returning_to_charge, _charge_started_at, _charge_saw_unplugged
    with _charge_state_lock:
        _returning_to_charge = bool(active)
        if active:
            _charge_started_at = time.monotonic()
            _charge_saw_unplugged = False
        else:
            _charge_started_at = 0.0
            _charge_saw_unplugged = False


def get_charge_screen_status() -> Dict[str, Any]:
    """Return `{returning_to_charge, charge_flag}` for the chest tablet screen.

    Keeps `returning_to_charge = True` while the robot is driving back to dock,
    even if Reeman temporarily reports a non-zero `chargeFlag` (e.g. docking or
    already on dock). Clears automatically when:
      - We observed `chargeFlag == 0` (unplugged) and now see `chargeFlag == 1`
        with `move_base` no longer active, OR
      - At least `_CHARGE_MIN_DISPLAY_S` seconds have passed since `/charge`,
        `chargeFlag == 1`, and `move_base` is no longer active.
    If base status is unavailable (`None`), keeps the current flag.
    """
    global _returning_to_charge, _charge_started_at, _charge_saw_unplugged
    charge_flag = 0
    base_status = robot_motion_service.get_reeman_base_status()
    mb_status = None
    with _charge_state_lock:
        active = _returning_to_charge
    if active:
        mb = robot_motion_service.get_reeman_movebase_status()
        mb_status = mb.get("status") if isinstance(mb, dict) else None
    is_nav_active = mb_status in (0, 1)

    if isinstance(base_status, dict):
        try:
            charge_flag = int(base_status.get("chargeFlag", 0))
        except (TypeError, ValueError):
            charge_flag = 0
        with _charge_state_lock:
            if _returning_to_charge:
                if charge_flag == 0:
                    _charge_saw_unplugged = True
                elif charge_flag == 1 and not is_nav_active:
                    elapsed = time.monotonic() - _charge_started_at
                    if _charge_saw_unplugged or elapsed >= _CHARGE_MIN_DISPLAY_S:
                        _returning_to_charge = False
                        _charge_started_at = 0.0
                        _charge_saw_unplugged = False

    with _charge_state_lock:
        return {
            "returning_to_charge": _returning_to_charge,
            "charge_flag": charge_flag,
        }


@router.post("/charge")
async def return_robot_to_charge(req: ReemanChargeRequest = ReemanChargeRequest()):
    """Pause any active patrol/loop (so /return can resume) and send Reeman to its charging port."""
    loop_module.reeman_loop_service.pause_for_summon()
    patrol_status = robot_patrol_service.stop_patrol()
    set_returning_to_charge(True)
    charge_result = robot_motion_service.send_reeman_charge(point=req.point, dock_type=req.type)
    return {"patrol": patrol_status, "charge": charge_result}


@router.post("/nav")
async def navigate_reeman_goal(req: ReemanNavRequest):
    """Send a Reeman map navigation goal `(x, y, theta)`."""
    set_returning_to_charge(False)
    nav_result = robot_motion_service.send_reeman_nav(req.x, req.y, req.theta)
    return {"nav": nav_result}


@router.post("/nav/cancel")
async def cancel_reeman_navigation():
    """Cancel the active Reeman navigation goal."""
    set_returning_to_charge(False)
    return {"nav_cancel": robot_motion_service.cancel_reeman_nav()}


@router.post("/nav/resume")
async def resume_reeman_navigation():
    """Resume a paused Reeman navigation goal."""
    return {"nav_resume": robot_motion_service.resume_reeman_nav()}


@router.post("/reloc")
async def relocate_reeman_robot(req: ReemanNavRequest):
    """Set / relocalize the Reeman robot's current map pose `(x, y, theta)`."""
    reloc_result = robot_motion_service.relocate_reeman_pose(req.x, req.y, req.theta)
    return {"reloc": reloc_result}


@router.get("/positions")
async def get_reeman_saved_positions():
    """Return saved Reeman map positions & `charging_pile` from `/reeman/android_target`."""
    positions = robot_motion_service.get_reeman_positions()
    if positions is None:
        raise HTTPException(status_code=502, detail="Unable to fetch saved positions from robot.")
    return {"positions": positions}


class ReemanModeRequest(BaseModel):
    mode: Literal[1, 2] = Field(..., description="1=Build mode (mapping), 2=Navi mode")

    @field_validator("mode", mode="before")
    @classmethod
    def _reject_bool_mode(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("mode must be integer 1 or 2, not boolean")
        return value


class ReemanPositionRequest(BaseModel):
    name: str = Field(..., min_length=1, description="Saved position name (e.g. Point_A, charging_pile)")
    x: float
    y: float
    theta_deg: float = 0.0


@router.get("/pose")
async def get_reeman_live_pose():
    """Return live Reeman `(x, y, theta)` pose and battery/charging status."""
    pose = robot_motion_service.get_reeman_pose()
    base_status = robot_motion_service.get_reeman_base_status()
    return {"pose": pose, "base_status": base_status}


@router.get("/map")
async def get_reeman_slam_map():
    """Return active Reeman SLAM map metadata and base64 occupancy-grid PNG."""
    slam_map = robot_motion_service.get_reeman_map()
    if slam_map is None:
        raise HTTPException(status_code=502, detail="Unable to fetch SLAM map from robot.")
    return {"map": slam_map}


@router.get("/laser")
async def get_reeman_laser_scan():
    """Return live 2D LiDAR scan coordinates from `/reeman/laser`."""
    laser = robot_motion_service.get_reeman_laser()
    coords = (laser or {}).get("coordinates")
    return {"coordinates": coords if isinstance(coords, list) else []}


@router.get("/walls")
async def get_reeman_virtual_walls():
    """Return virtual wall coordinates from `/reeman/restrict_layer`."""
    walls = robot_motion_service.get_reeman_walls()
    coords = (walls or {}).get("coordinates")
    return {"coordinates": coords if isinstance(coords, list) else []}


@router.get("/mode")
async def get_reeman_slam_mode():
    """Return active Reeman SLAM mode (`1` = Build mode, `2` = Navi mode)."""
    mode_data = robot_motion_service.get_reeman_mode()
    if mode_data is None:
        raise HTTPException(status_code=502, detail="Unable to fetch SLAM mode from robot.")
    return mode_data


@router.get("/movebase_status")
async def get_reeman_movebase_status():
    """Return active Reeman ROS `move_base` status (`0/1`=active, `4`=failed, `3`=succeeded)."""
    status_data = robot_motion_service.get_reeman_movebase_status()
    if status_data is None:
        raise HTTPException(status_code=502, detail="Unable to fetch movebase status from robot.")
    return status_data


@router.post("/mode")
async def set_reeman_slam_mode(req: ReemanModeRequest):
    """Switch Reeman SLAM mode (`1`=Build, `2`=Navi) via `POST /cmd/set_mode`."""
    try:
        result = robot_motion_service.set_reeman_mode(req.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"mode": result}


class ReemanNamedMapRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class ReemanMapIdRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class ReemanRenameMapRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    alias: str = Field(..., min_length=1, max_length=120)


@router.get("/maps")
async def list_reeman_saved_maps():
    """Return saved SLAM maps from Reeman base merged with local PC backups."""
    return robot_motion_service.list_reeman_maps()


@router.post("/maps/save")
async def save_named_reeman_slam_map(req: ReemanNamedMapRequest):
    """Save current SLAM map on robot with a friendly name and mirror a PC backup."""
    try:
        result = robot_motion_service.save_named_reeman_map(req.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result.get("status") == "error":
        raise HTTPException(status_code=502, detail=result.get("error", "Failed to save SLAM map."))
    return result


@router.post("/maps/apply")
async def apply_reeman_saved_map(req: ReemanMapIdRequest):
    """Load/apply a saved SLAM map on the Reeman base."""
    try:
        result = robot_motion_service.apply_reeman_map(req.name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"apply_map": result}


@router.post("/maps/rename")
async def rename_reeman_saved_map(req: ReemanRenameMapRequest):
    """Rename a saved SLAM map on the Reeman base and update its PC backup metadata."""
    try:
        return robot_motion_service.rename_reeman_map(req.name, req.alias)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/maps/{map_id}")
async def delete_reeman_saved_map(map_id: str, delete_backup: bool = False):
    """Delete a saved SLAM map from the Reeman base (and optionally its PC backup)."""
    try:
        return robot_motion_service.delete_reeman_map(map_id, delete_backup=delete_backup)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/map/save")
async def save_reeman_slam_map():
    """Persist the current SLAM map on the Reeman base (`POST /cmd/save_map`)."""
    return {"save_map": robot_motion_service.save_reeman_map()}


@router.post("/positions")
async def save_reeman_saved_position(req: ReemanPositionRequest):
    """Save or update a named Reeman map position (`POST /cmd/android_target`)."""
    try:
        result = robot_motion_service.save_reeman_position(req.name, req.x, req.y, req.theta_deg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"positions": result}


class ReemanLoopPoint(BaseModel):
    name: str = Field(default="Waypoint")
    x: float
    y: float
    theta_deg: float = Field(default=0.0)
    speech_text: Optional[str] = Field(default=None)


class ReemanSpeakingInfoPoint(BaseModel):
    name: str = Field(default="Info Point")
    x: float
    y: float
    speech_text: str
    trigger_radius_m: float = Field(default=1.2, gt=0.0)


class ReemanLoopStartRequest(BaseModel):
    points: List[ReemanLoopPoint] = Field(..., min_length=2)
    info_points: Optional[List[ReemanSpeakingInfoPoint]] = Field(default=None)
    mode: str = Field(default="loop")
    low_battery_pct: int = Field(default=20, ge=5, le=50)
    resume_battery_pct: int = Field(default=80, ge=50, le=100)


class ReemanSpeakingTourPayload(BaseModel):
    path_points: List[ReemanLoopPoint] = Field(default_factory=list)
    info_points: List[ReemanSpeakingInfoPoint] = Field(default_factory=list)


@router.get("/reeman/speaking-tour")
async def get_reeman_speaking_tour():
    """Return persisted speaking tour path points and info points."""
    return loop_module.reeman_loop_service.load_speaking_tour()


@router.post("/reeman/speaking-tour")
async def save_reeman_speaking_tour(req: ReemanSpeakingTourPayload):
    """Persist speaking tour path points and info points to disk."""
    try:
        saved = loop_module.reeman_loop_service.save_speaking_tour(
            [pt.model_dump() for pt in req.path_points],
            [ip.model_dump() for ip in req.info_points],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "status": "saved",
        "path_count": len(saved["path_points"]),
        "info_count": len(saved["info_points"]),
        "path_points": saved["path_points"],
        "info_points": saved["info_points"],
    }


class ReemanLoopPathPayload(BaseModel):
    points: List[ReemanLoopPoint] = Field(default_factory=list)


@router.get("/reeman/loop-path")
async def get_reeman_loop_path():
    """Return persisted normal loop patrol waypoints."""
    points = loop_module.reeman_loop_service.load_loop_path()
    return {"points": points, "count": len(points)}


@router.post("/reeman/loop-path")
async def save_reeman_loop_path(req: ReemanLoopPathPayload):
    """Persist normal loop patrol waypoints to disk."""
    try:
        saved = loop_module.reeman_loop_service.save_loop_path(
            [pt.model_dump() for pt in req.points]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "saved", "count": len(saved), "points": saved}


@router.delete("/reeman/loop-path")
async def delete_reeman_loop_path():
    """Clear persisted normal loop patrol waypoints."""
    loop_module.reeman_loop_service.clear_loop_path()
    return {"status": "cleared", "count": 0, "points": []}


@router.delete("/reeman/speaking-tour")
async def delete_reeman_speaking_tour():
    """Clear persisted speaking tour path points and info points."""
    loop_module.reeman_loop_service.clear_speaking_tour()
    return {
        "status": "cleared",
        "path_count": 0,
        "info_count": 0,
        "path_points": [],
        "info_points": [],
    }


class ReemanLoopSaveCreatePayload(BaseModel):
    name: str = Field(..., min_length=1)
    points: List[ReemanLoopPoint] = Field(default_factory=list)
    save_id: Optional[str] = Field(default=None)


class ReemanLoopSaveUpdatePayload(BaseModel):
    name: Optional[str] = Field(default=None)
    points: Optional[List[ReemanLoopPoint]] = Field(default=None)


class ReemanSpeakingSaveCreatePayload(BaseModel):
    name: str = Field(..., min_length=1)
    path_points: List[ReemanLoopPoint] = Field(default_factory=list)
    info_points: List[ReemanSpeakingInfoPoint] = Field(default_factory=list)
    save_id: Optional[str] = Field(default=None)


class ReemanSpeakingSaveUpdatePayload(BaseModel):
    name: Optional[str] = Field(default=None)
    path_points: Optional[List[ReemanLoopPoint]] = Field(default=None)
    info_points: Optional[List[ReemanSpeakingInfoPoint]] = Field(default=None)


@router.get("/reeman/loop-path/saves")
async def list_reeman_loop_saves():
    """List all named loop patrol save points."""
    return {"saves": loop_module.reeman_loop_service.list_loop_saves()}


@router.post("/reeman/loop-path/saves")
async def save_reeman_loop_save(req: ReemanLoopSaveCreatePayload):
    """Create or update a named loop patrol save point."""
    try:
        record = loop_module.reeman_loop_service.save_loop_save(
            name=req.name,
            points=[pt.model_dump() for pt in req.points],
            save_id=req.save_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"save": record}


@router.patch("/reeman/loop-path/saves/{save_id}")
async def update_reeman_loop_save(save_id: str, req: ReemanLoopSaveUpdatePayload):
    """Rename or update a named loop patrol save point."""
    try:
        record = loop_module.reeman_loop_service.update_loop_save(
            save_id=save_id,
            name=req.name,
            points=[pt.model_dump() for pt in req.points] if req.points is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Save point not found.") from exc
    return {"save": record}


@router.delete("/reeman/loop-path/saves/{save_id}")
async def delete_reeman_loop_save(save_id: str):
    """Delete a single named loop patrol save point."""
    deleted = loop_module.reeman_loop_service.delete_loop_save(save_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Save point not found.")
    return {"deleted": True, "id": save_id}


@router.get("/reeman/speaking-tour/saves")
async def list_reeman_speaking_saves():
    """List all named speaking tour save points."""
    return {"saves": loop_module.reeman_loop_service.list_speaking_saves()}


@router.post("/reeman/speaking-tour/saves")
async def save_reeman_speaking_save(req: ReemanSpeakingSaveCreatePayload):
    """Create or update a named speaking tour save point."""
    try:
        record = loop_module.reeman_loop_service.save_speaking_save(
            name=req.name,
            path_points=[pt.model_dump() for pt in req.path_points],
            info_points=[ip.model_dump() for ip in req.info_points],
            save_id=req.save_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"save": record}


@router.patch("/reeman/speaking-tour/saves/{save_id}")
async def update_reeman_speaking_save(save_id: str, req: ReemanSpeakingSaveUpdatePayload):
    """Rename or update a named speaking tour save point."""
    try:
        record = loop_module.reeman_loop_service.update_speaking_save(
            save_id=save_id,
            name=req.name,
            path_points=[pt.model_dump() for pt in req.path_points] if req.path_points is not None else None,
            info_points=[ip.model_dump() for ip in req.info_points] if req.info_points is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Save point not found.") from exc
    return {"save": record}


@router.delete("/reeman/speaking-tour/saves/{save_id}")
async def delete_reeman_speaking_save(save_id: str):
    """Delete a single named speaking tour save point."""
    deleted = loop_module.reeman_loop_service.delete_speaking_save(save_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Save point not found.")
    return {"deleted": True, "id": save_id}


@router.post("/reeman/loop/start")
async def start_reeman_waypoint_loop(req: ReemanLoopStartRequest):
    """Start a persistent repeating multi-point Reeman navigation loop in the backend."""
    set_returning_to_charge(False)
    kwargs: Dict[str, Any] = {
        "low_battery_pct": req.low_battery_pct,
        "resume_battery_pct": req.resume_battery_pct,
    }
    if req.info_points is not None:
        kwargs["info_points"] = [ip.model_dump() for ip in req.info_points]
    if req.mode != "loop":
        kwargs["mode"] = req.mode
    try:
        return loop_module.reeman_loop_service.start_loop(
            [pt.model_dump(exclude_none=True) for pt in req.points],
            **kwargs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reeman/loop/stop")
async def stop_reeman_waypoint_loop():
    """Stop the repeating Reeman navigation loop and cancel any active goal."""
    return loop_module.reeman_loop_service.stop_loop(cancel_nav=True)


@router.get("/reeman/loop/status")
async def get_reeman_waypoint_loop_status():
    """Return current state, lap, active waypoint index, and charging-screen state."""
    status = dict(loop_module.reeman_loop_service.get_status())
    status.update(get_charge_screen_status())
    return status


@router.post("/stop")
async def stop_robot():
    """Send an immediate stop command (and halt any active patrol or Reeman loop)."""
    set_returning_to_charge(False)
    loop_module.reeman_loop_service.stop_loop(cancel_nav=False)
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
    linear_speed_mps: Optional[float] = Field(default=None, ge=0.1, le=0.8)


class RobotSpeedRequest(BaseModel):
    manual_speed_mps: Optional[float] = Field(default=None, ge=0.1, le=0.8)
    path_speed_mps: Optional[float] = Field(default=None, ge=0.1, le=0.8)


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
    use_lidar: bool = Field(default=True, description="Use Reeman 2D LiDAR to refine user distance")
    dry_run: bool = Field(default=False)
    step_delay_s: float = Field(default=0.05, ge=0.0, le=2.0)


class RobotReturnRequest(BaseModel):
    speed: int = Field(default=ROBOT_DEFAULT_SPEED, ge=1, le=600)
    resume_patrol: bool = Field(default=True, description="Resume the last active patrol after returning to anchor")
    dry_run: bool = Field(default=False)
    step_delay_s: float = Field(default=0.05, ge=0.0, le=2.0)


@router.get("/speed")
async def get_robot_speed():
    """Return configured manual and path-following speeds (m/s)."""
    robot_nav_max_vel = (
        robot_motion_service.get_reeman_nav_max_vel()
        if ROBOT_PROTOCOL == "reeman"
        else None
    )
    return {
        "manual_speed_mps": robot_motion_service.manual_speed_mps,
        "path_speed_mps": robot_motion_service.path_speed_mps,
        "robot_speed": {"max_vel_x": robot_nav_max_vel} if robot_nav_max_vel is not None else None,
    }


@router.post("/speed")
async def set_robot_speed(req: RobotSpeedRequest):
    """Update manual and/or path-following speeds (m/s) and apply path speed on Reeman."""
    if req.manual_speed_mps is not None:
        robot_motion_service.manual_speed_mps = clamp_speed_mps(
            req.manual_speed_mps, default=DEFAULT_MANUAL_SPEED_MPS
        )
    robot_apply: Optional[Dict[str, Any]] = None
    if req.path_speed_mps is not None:
        safe_path = clamp_speed_mps(req.path_speed_mps, default=DEFAULT_PATH_SPEED_MPS)
        robot_motion_service.path_speed_mps = safe_path
        if ROBOT_PROTOCOL == "reeman":
            robot_apply = robot_motion_service.set_reeman_path_speed(safe_path)
    return {
        "manual_speed_mps": robot_motion_service.manual_speed_mps,
        "path_speed_mps": robot_motion_service.path_speed_mps,
        "robot_apply": robot_apply,
    }


@router.post("/teleop")
async def send_teleop_command(req: TeleopCommandRequest):
    """Send a manual DAMAN or Reeman drive command and record it if teleop recording is active."""
    if ROBOT_PROTOCOL == "reeman":
        effective_linear = (
            req.linear_speed_mps
            if req.linear_speed_mps is not None
            else robot_motion_service.manual_speed_mps
        )
        vx, vth = compute_reeman_teleop_velocity(req.command, effective_linear)
        reeman_res = robot_motion_service.send_reeman_speed(vx, vth)
        ok = reeman_res.get("status") == "ok"
        dispatch = {
            **reeman_res,
            "status": "dispatched" if ok else "error",
            "protocol": "reeman",
            "executed_count": 1 if ok else 0,
            "total_commands": 1,
        }
    else:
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
    loop_module.reeman_loop_service.pause_for_summon()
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

    if ROBOT_PROTOCOL == "reeman":
        pose = robot_motion_service.get_reeman_pose()
        if isinstance(pose, dict) and "x" in pose and "y" in pose:
            px = float(pose["x"])
            py = float(pose["y"])
            ptheta = float(pose.get("theta", 0.0))
            robot_patrol_service.save_summon_anchor(
                anchor_pose={"x_m": px, "y_m": py, "heading_deg": math.degrees(ptheta)}
            )
            target = None
            if req.use_lidar:
                laser = robot_motion_service.get_reeman_laser()
                coords = laser.get("coordinates") if isinstance(laser, dict) else None
                if isinstance(coords, list):
                    target = robot_motion_service.find_nearest_person_from_laser(
                        coords, pose, bearing_deg=req.bearing_deg
                    )
            if target is not None:
                travel_m = max(0.0, target["distance_m"] - max(0.65, req.stop_distance_cm / 100.0))
                target_theta = target["world_angle_rad"]
            else:
                travel_m = max(0.0, (req.estimated_distance_cm - req.stop_distance_cm) / 100.0)
                target_theta = ptheta + math.radians(req.bearing_deg)
            target_x = px + travel_m * math.cos(target_theta)
            target_y = py + travel_m * math.sin(target_theta)
            target_pose = {"x": target_x, "y": target_y, "theta": target_theta}
            nav_res = robot_motion_service.send_reeman_nav(target_x, target_y, target_theta)
            ok = nav_res.get("status") == "ok"
            if ok:
                camera_gesture_service.set_summon_state("approaching", target_pose=target_pose)
                threading.Thread(
                    target=_monitor_camera_summon_arrival,
                    args=(target_x, target_y),
                    daemon=True,
                ).start()
            return {
                "anchor": anchor_info,
                "patrol": patrol_status,
                "plan": plan,
                "dispatch": {
                    **nav_res,
                    "status": "dispatched" if ok else "error",
                    "protocol": "reeman",
                    "target_pose": target_pose,
                },
                "gesture": {"status": "skipped", "protocol": "reeman"},
            }
        return {
            "anchor": anchor_info,
            "patrol": patrol_status,
            "plan": plan,
            "dispatch": {"status": "error", "protocol": "reeman", "error": "Unable to read Reeman pose"},
            "gesture": {"status": "skipped", "protocol": "reeman"},
        }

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
    set_returning_to_charge(False)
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

    if ROBOT_PROTOCOL == "reeman":
        resumed_loop = None
        ax = float(anchor_pose.get("x_m", 0.0))
        ay = float(anchor_pose.get("y_m", 0.0))
        atheta = math.radians(float(anchor_pose.get("heading_deg", 0.0)))
        camera_gesture_service.acknowledge_summon()
        if req.resume_patrol and loop_module.reeman_loop_service.has_paused_loop():
            resumed_loop = loop_module.reeman_loop_service.resume_from_summon()
            return {
                "plan": plan,
                "dispatch": {"status": "dispatched", "protocol": "reeman", "resumed_loop": True},
                "resumed_patrol": resumed_loop,
            }
        nav_res = robot_motion_service.send_reeman_nav(ax, ay, atheta)
        ok = nav_res.get("status") == "ok"
        return {
            "plan": plan,
            "dispatch": {
                **nav_res,
                "status": "dispatched" if ok else "error",
                "protocol": "reeman",
                "anchor_pose": {"x": ax, "y": ay, "theta": atheta},
            },
            "resumed_patrol": None,
        }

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


SUMMON_STOP_DISTANCE_M = 1.35
SUMMON_NEAR_NO_MOVE_M = 1.50
SUMMON_ARRIVAL_RADIUS_M = 0.45
SUMMON_ARRIVAL_TIMEOUT_S = 25.0
SUMMON_ARRIVAL_POLL_S = 0.5


def _monitor_camera_summon_arrival(
    target_x: float,
    target_y: float,
    timeout_s: float = SUMMON_ARRIVAL_TIMEOUT_S,
    poll_s: float = SUMMON_ARRIVAL_POLL_S,
    arrival_radius_m: float = SUMMON_ARRIVAL_RADIUS_M,
) -> None:
    """Wait until Reeman reaches target pose AND stops moving before reporting arrived."""
    deadline = time.monotonic() + timeout_s
    last_pose_xy = None
    stationary_polls = 0
    saw_active = False
    while time.monotonic() < deadline:
        if camera_gesture_service.get_status().get("summon_state") != "approaching":
            return
        pose = robot_motion_service.get_reeman_pose()
        mb = robot_motion_service.get_reeman_movebase_status()
        mb_status = mb.get("status") if isinstance(mb, dict) else None
        is_nav_active = mb_status in (0, 1)
        if is_nav_active:
            saw_active = True

        if isinstance(pose, dict) and "x" in pose and "y" in pose:
            px = float(pose["x"])
            py = float(pose["y"])
            dist = math.hypot(px - target_x, py - target_y)
            if last_pose_xy is not None:
                delta = math.hypot(px - last_pose_xy[0], py - last_pose_xy[1])
                stationary_polls = stationary_polls + 1 if delta < 0.03 else 0
            last_pose_xy = (px, py)

            # Only transition to "arrived" once inside goal radius AND actually stopped:
            # either move_base transitioned out of active (0/1) after starting,
            # or move_base is unavailable and pose stayed stationary for 2 consecutive polls.
            is_stopped = (saw_active and mb_status is not None and not is_nav_active) or (
                mb_status is None and stationary_polls >= 2
            )
            if dist <= arrival_radius_m and is_stopped:
                camera_gesture_service.set_summon_state("arrived")
                return
        time.sleep(poll_s)
    if camera_gesture_service.get_status().get("summon_state") == "approaching":
        camera_gesture_service.set_summon_state("arrived")


def _handle_camera_summon(bearing_deg: float, distance_m: Optional[float] = None) -> None:
    """Pause any active Reeman loop and drive to 0.65m in front of the detected person.

    Uses LiDAR clustering along `bearing_deg` first, falling back to YOLO11-Pose
    `distance_m` when LiDAR misses (common at 5m-10m range).
    """
    current_state = camera_gesture_service.get_status().get("summon_state")
    if current_state in ("approaching", "arrived"):
        return

    anchor_for_loop: Optional[Dict[str, float]] = None
    pose = robot_motion_service.get_reeman_pose() if ROBOT_PROTOCOL == "reeman" else None
    if isinstance(pose, dict) and "x" in pose and "y" in pose:
        anchor_for_loop = {
            "x": float(pose["x"]),
            "y": float(pose["y"]),
            "theta": float(pose.get("theta", 0.0)),
        }
    loop_module.reeman_loop_service.pause_for_summon()
    if ROBOT_PROTOCOL != "reeman":
        camera_gesture_service.set_summon_state("arrived")
        return
    if anchor_for_loop is None:
        camera_gesture_service.set_summon_state("arrived")
        return
    px = anchor_for_loop["x"]
    py = anchor_for_loop["y"]
    ptheta = anchor_for_loop["theta"]
    robot_patrol_service.save_summon_anchor(
        anchor_pose={"x_m": px, "y_m": py, "heading_deg": math.degrees(ptheta)}
    )

    target = None
    laser = robot_motion_service.get_reeman_laser()
    coords = laser.get("coordinates") if isinstance(laser, dict) else None
    if isinstance(coords, list):
        target = robot_motion_service.find_nearest_person_from_laser(
            coords,
            pose,
            bearing_deg=bearing_deg,
            expected_distance_m=distance_m,
        )

    if target is not None:
        person_x = float(target["x"])
        person_y = float(target["y"])
        effective_dist_m = float(target["distance_m"])
    elif distance_m is not None:
        effective_dist_m = max(0.0, min(10.0, float(distance_m)))
        target_theta = ptheta + math.radians(bearing_deg)
        person_x = px + effective_dist_m * math.cos(target_theta)
        person_y = py + effective_dist_m * math.sin(target_theta)
    else:
        camera_gesture_service.set_summon_state("arrived")
        return

    # Near-user shortcut: stop & greet in place without driving when user is already <= 1.5m away.
    if effective_dist_m <= SUMMON_NEAR_NO_MOVE_M:
        print(
            f"[SUMMON] NEAR STOP bearing={bearing_deg:.1f}deg dist={effective_dist_m:.2f}m "
            f"lidar_used={target is not None} (no nav)",
            flush=True,
        )
        robot_motion_service.cancel_reeman_nav()
        robot_motion_service.send_reeman_speed(0.0, 0.0)
        camera_gesture_service.set_summon_state(
            "arrived",
            target_pose={"x": px, "y": py, "theta": ptheta},
        )
        return

    clear_pose = robot_motion_service.find_clear_approach_pose(
        pose,
        person_x=person_x,
        person_y=person_y,
        laser_coords=coords if isinstance(coords, list) else None,
    )
    target_x = float(clear_pose["x"])
    target_y = float(clear_pose["y"])
    target_theta = float(clear_pose["theta"])
    travel_m = float(clear_pose["travel_m"])
    target_pose = {"x": target_x, "y": target_y, "theta": target_theta}
    print(
        f"[SUMMON] bearing={bearing_deg:.1f}deg yolo_dist={distance_m}m "
        f"raw_dist={effective_dist_m:.2f}m lidar_used={target is not None} "
        f"person=({person_x:.2f},{person_y:.2f}) goal=({target_x:.2f},{target_y:.2f})",
        flush=True,
    )
    camera_gesture_service.set_summon_state("approaching", target_pose=target_pose)
    robot_motion_service.send_reeman_nav(target_x, target_y, target_theta)

    if travel_m <= SUMMON_ARRIVAL_RADIUS_M:
        camera_gesture_service.set_summon_state("arrived", target_pose=target_pose)
        return

    threading.Thread(
        target=_monitor_camera_summon_arrival,
        args=(target_x, target_y),
        daemon=True,
    ).start()


camera_gesture_service.set_on_summon(_handle_camera_summon)


class CameraRegisterRequest(BaseModel):
    stream_url: str = Field(..., min_length=1, description="Tablet MJPEG camera stream URL")
    auto_start: bool = Field(default=True, description="Immediately start watching stream for gestures")


@router.post("/camera/register")
async def register_tablet_camera_stream(req: CameraRegisterRequest):
    """Register the chest tablet MJPEG stream URL and optionally start gesture watching."""
    try:
        return camera_gesture_service.register_stream(req.stream_url, auto_start=req.auto_start)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/camera/status")
async def get_tablet_camera_status():
    """Return tablet camera registration, watcher state, and latest summon detection."""
    return camera_gesture_service.get_status()


@router.post("/camera/watch/start")
async def start_tablet_camera_watcher():
    """Start the background PC vision gesture watcher on the registered tablet stream."""
    try:
        return camera_gesture_service.start_watching()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/camera/watch/stop")
async def stop_tablet_camera_watcher():
    """Stop the background PC vision gesture watcher."""
    return camera_gesture_service.stop_watching()


@router.post("/camera/ack")
async def acknowledge_tablet_camera_summon():
    """Clear the active camera summon flag after handling/greeting."""
    return camera_gesture_service.acknowledge_summon()
