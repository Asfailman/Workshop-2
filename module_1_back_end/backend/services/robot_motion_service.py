"""
Route-to-DAMAN Motion Translation & Dispatch Service
----------------------------------------------------
Converts campus routes (from RoutingService) or 3D-map robot_waypoints into
safe, clamped DAMAN BridgeServer commands (`forward`, `left`, `right`, `stop`)
and dispatches them to either the local simulation bridge or real hardware.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from backend.core.config import ROBOT_DEFAULT_SPEED, ROBOT_MODE, get_robot_base_url
from backend.services.routing_service import RoutingService

LINEAR_MIN_CM = 2
LINEAR_MAX_CM = 50
TURN_MIN_DEG = 1
TURN_MAX_DEG = 90
SPEED_MIN = 1
SPEED_MAX = 600


def clamp_speed(speed: int) -> int:
    return max(SPEED_MIN, min(int(speed), SPEED_MAX))


def normalize_angle_deg(angle_deg: float) -> float:
    """Normalize an angle difference into (-180, 180]."""
    wrapped = (angle_deg + 180.0) % 360.0 - 180.0
    return 180.0 if wrapped == -180.0 else wrapped


def chunk_turn_commands(delta_deg: float, speed: int = ROBOT_DEFAULT_SPEED) -> List[Dict[str, Any]]:
    """Split a turn angle into DAMAN-safe left/right commands (1..90 deg)."""
    safe_speed = clamp_speed(speed)
    rounded = int(round(normalize_angle_deg(delta_deg)))
    if rounded == 0:
        return []

    cmd_name = "right" if rounded > 0 else "left"
    remaining = abs(rounded)
    commands: List[Dict[str, Any]] = []
    while remaining > 0:
        step = min(TURN_MAX_DEG, remaining)
        if step >= TURN_MIN_DEG:
            commands.append({"command": cmd_name, "amount": step, "speed": safe_speed})
        remaining -= step
    return commands


def chunk_forward_commands(distance_m: float, speed: int = ROBOT_DEFAULT_SPEED) -> List[Dict[str, Any]]:
    """Split a meter distance into DAMAN-safe forward commands (2..50 cm)."""
    safe_speed = clamp_speed(speed)
    total_cm = int(round(max(0.0, distance_m) * 100.0))
    if total_cm < LINEAR_MIN_CM:
        return []

    commands: List[Dict[str, Any]] = []
    remaining = total_cm
    while remaining >= LINEAR_MIN_CM:
        if remaining > LINEAR_MAX_CM and (remaining - LINEAR_MAX_CM) < LINEAR_MIN_CM:
            # Avoid leaving a 1 cm tail below DAMAN's 2 cm minimum
            step = LINEAR_MAX_CM - (LINEAR_MIN_CM - (remaining - LINEAR_MAX_CM))
        else:
            step = min(LINEAR_MAX_CM, remaining)
        commands.append({"command": "forward", "amount": step, "speed": safe_speed})
        remaining -= step
    return commands


class RobotMotionService:
    """Translates indoor routes and waypoint telemetry into DAMAN base commands."""

    def __init__(self, routing_service: Optional[RoutingService] = None):
        self.routing_service = routing_service or RoutingService()

    def plan_from_waypoints(
        self,
        waypoints: List[Dict[str, Any]],
        initial_heading_deg: Optional[float] = None,
        speed: int = ROBOT_DEFAULT_SPEED,
    ) -> Dict[str, Any]:
        """Convert `robot_waypoints` (segment_distance_m, heading_deg) to DAMAN commands."""
        safe_speed = clamp_speed(speed)
        commands: List[Dict[str, Any]] = []
        current_heading = initial_heading_deg
        total_planned_m = 0.0

        for wp in waypoints:
            dist_m = float(wp.get("segment_distance_m", 0.0) or 0.0)
            target_heading = float(wp.get("heading_deg", 0.0) or 0.0)
            if dist_m <= 0.0:
                continue

            if current_heading is None:
                current_heading = target_heading
            else:
                delta = normalize_angle_deg(target_heading - current_heading)
                commands.extend(chunk_turn_commands(delta, speed=safe_speed))
                current_heading = target_heading

            fwd_cmds = chunk_forward_commands(dist_m, speed=safe_speed)
            commands.extend(fwd_cmds)
            total_planned_m += sum(c["amount"] for c in fwd_cmds) / 100.0

        commands.append({"command": "stop", "amount": 0, "speed": safe_speed})

        return {
            "status": "planned",
            "mode": ROBOT_MODE,
            "commands": commands,
            "command_count": len(commands),
            "total_planned_distance_m": round(total_planned_m, 2),
            "paused_at_stairs": False,
            "stair_checkpoint": None,
        }

    def _extract_pre_stair_points(
        self, start_id: str, destination_id: str, route: Dict[str, Any]
    ) -> Tuple[List[Tuple[float, float]], Optional[Dict[str, Any]]]:
        """Extract 2D map coordinates up to the first STAIRS checkpoint (if any)."""
        steps = route.get("steps", [])
        stair_checkpoint = next((s for s in steps if s.get("type") == "STAIRS"), None)

        geo_locs = self.routing_service.geo_locations
        corridor_nodes = self.routing_service.corridor_nodes
        if start_id not in geo_locs or destination_id not in geo_locs or not corridor_nodes:
            return [], stair_checkpoint

        orig = geo_locs[start_id]
        dest = geo_locs[destination_id]
        start_wp = orig.get("start_wp", orig["wp"])
        start_x = float(orig.get("start_x", orig["x"]))
        start_y = float(orig.get("start_y", orig["y"]))
        start_direct = bool(orig.get("start_direct", False))

        if stair_checkpoint:
            via_node = stair_checkpoint["node_id"]
            node_seq = self.routing_service._shortest_corridor_path(start_wp, via_node)
            pts = [(corridor_nodes[n]["x"], corridor_nodes[n]["y"]) for n in node_seq]
            if not start_direct:
                pts = [(start_x, start_y)] + pts
            return pts, stair_checkpoint

        node_seq = self.routing_service._shortest_corridor_path(start_wp, dest["wp"])
        pts = [(corridor_nodes[n]["x"], corridor_nodes[n]["y"]) for n in node_seq]
        if not start_direct:
            pts = [(start_x, start_y)] + pts
        pts.append((float(dest["x"]), float(dest["y"])))
        return pts, None

    def plan_from_route(
        self,
        start_id: str,
        destination_id: str,
        initial_heading_deg: Optional[float] = None,
        speed: int = ROBOT_DEFAULT_SPEED,
    ) -> Dict[str, Any]:
        """Compute route via RoutingService and build a safe DAMAN command queue."""
        route = self.routing_service.get_shortest_route(start_id, destination_id)
        if "error" in route:
            return {"error": route["error"]}

        pts, stair_checkpoint = self._extract_pre_stair_points(start_id, destination_id, route)
        waypoints: List[Dict[str, Any]] = []

        if len(pts) >= 2:
            pct_to_m = self.routing_service.pct_to_meters
            for i in range(1, len(pts)):
                dx = pts[i][0] - pts[i - 1][0]
                dy = pts[i][1] - pts[i - 1][1]
                seg_m = math.hypot(dx, dy) * pct_to_m
                heading = math.degrees(math.atan2(dy, dx))
                waypoints.append({
                    "segment_distance_m": round(seg_m, 2),
                    "heading_deg": round(heading, 1),
                })
        else:
            # Fallback for legacy campus_map.json routes lacking 2D coordinates
            for step in route.get("steps", []):
                if step.get("type") == "STAIRS":
                    stair_checkpoint = stair_checkpoint or step
                    break
                dist_m = float(step.get("distance_meters", 0) or 0)
                if dist_m > 0:
                    waypoints.append({"segment_distance_m": dist_m, "heading_deg": 0.0})

        plan = self.plan_from_waypoints(
            waypoints,
            initial_heading_deg=initial_heading_deg,
            speed=speed,
        )
        plan.update({
            "start": route.get("start"),
            "destination": route.get("destination"),
            "route_total_distance_m": route.get("total_distance"),
            "paused_at_stairs": stair_checkpoint is not None,
            "stair_checkpoint": stair_checkpoint,
            "route": route,
        })
        return plan

    def dispatch_commands(
        self,
        commands: List[Dict[str, Any]],
        base_url: Optional[str] = None,
        step_delay_s: float = 0.0,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Send planned DAMAN commands sequentially to `/manual/base`."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/manual/base"
        post_fn = http_post or requests.post

        results: List[Dict[str, Any]] = []
        last_pose: Optional[Dict[str, Any]] = None

        for idx, cmd in enumerate(commands):
            payload = {
                "command": str(cmd["command"]),
                "amount": int(cmd.get("amount", 0)),
                "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
            }
            try:
                resp = post_fn(endpoint, json=payload, timeout=5)
            except Exception as exc:
                return {
                    "status": "error",
                    "target_url": endpoint,
                    "executed_count": len(results),
                    "total_commands": len(commands),
                    "error": f"Failed at command #{idx + 1} ({payload['command']}): {exc}",
                    "results": results,
                    "last_pose": last_pose,
                }

            status_code = getattr(resp, "status_code", 200)
            body = resp.json() if hasattr(resp, "json") else {}
            if status_code >= 400:
                return {
                    "status": "rejected",
                    "target_url": endpoint,
                    "http_status": status_code,
                    "executed_count": len(results),
                    "total_commands": len(commands),
                    "error": body.get("detail", f"HTTP {status_code}"),
                    "results": results,
                    "last_pose": last_pose,
                }

            results.append(body)
            if isinstance(body, dict) and "pose" in body:
                last_pose = body["pose"]

            if step_delay_s > 0 and idx < len(commands) - 1:
                time.sleep(step_delay_s)

        return {
            "status": "dispatched",
            "mode": ROBOT_MODE,
            "target_url": endpoint,
            "executed_count": len(results),
            "total_commands": len(commands),
            "last_pose": last_pose,
            "results": results,
        }


robot_motion_service = RobotMotionService()
