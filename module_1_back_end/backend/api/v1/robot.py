from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import ROBOT_DEFAULT_SPEED, ROBOT_IP, ROBOT_MODE, ROBOT_PORT, get_robot_base_url
from backend.services.robot_motion_service import robot_motion_service
from backend.services.robot_patrol_service import robot_patrol_service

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
    """Return configured DAMAN mode/URL and probe the active BridgeServer or simulator."""
    base_url = get_robot_base_url()
    bridge_status: Dict[str, Any] = {"reachable": False}
    try:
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


@router.post("/stop")
async def stop_robot():
    """Send an immediate stop command (and halt any active patrol loop)."""
    patrol_status = robot_patrol_service.stop_patrol()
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
