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

from backend.core.config import (
    LOW_BATTERY_THRESHOLD_PCT,
    ROBOT_DEFAULT_SPEED,
    ROBOT_GESTURE_PATH,
    ROBOT_MODE,
    ROBOT_PROTOCOL,
    get_robot_base_url,
)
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
    """Translates indoor routes and waypoint telemetry into DAMAN or Reeman base commands."""

    def __init__(self, routing_service: Optional[RoutingService] = None):
        self.routing_service = routing_service or RoutingService()
        self._last_auto_charge_at: float = 0.0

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

    def _send_single_command(
        self,
        endpoint: str,
        post_fn: Callable[..., Any],
        payload: Dict[str, Any],
    ) -> Tuple[bool, Dict[str, Any], Optional[int], Optional[str]]:
        try:
            resp = post_fn(endpoint, json=payload, timeout=5)
        except Exception as exc:
            return False, {}, None, str(exc)

        status_code = getattr(resp, "status_code", 200)
        body = resp.json() if hasattr(resp, "json") else {}
        if status_code >= 400:
            detail = body.get("detail", f"HTTP {status_code}") if isinstance(body, dict) else f"HTTP {status_code}"
            return False, body if isinstance(body, dict) else {}, status_code, detail
        return True, body if isinstance(body, dict) else {}, status_code, None

    def dispatch_commands(
        self,
        commands: List[Dict[str, Any]],
        base_url: Optional[str] = None,
        step_delay_s: float = 0.0,
        http_post: Optional[Callable[..., Any]] = None,
        obstacle_checker: Optional[Callable[[], Dict[str, Any]]] = None,
        max_avoidance_attempts: int = 4,
    ) -> Dict[str, Any]:
        """Send planned DAMAN commands sequentially to `/manual/base` with optional obstacle avoidance."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/manual/base"
        post_fn = http_post or requests.post

        results: List[Dict[str, Any]] = []
        last_pose: Optional[Dict[str, Any]] = None
        avoidance_count = 0

        for idx, cmd in enumerate(commands):
            payload = {
                "command": str(cmd["command"]),
                "amount": int(cmd.get("amount", 0)),
                "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
            }

            if payload["command"] == "forward" and obstacle_checker is not None:
                obs = obstacle_checker() or {}
                attempts = 0
                while obs.get("blocked") and attempts < max_avoidance_attempts:
                    left_clear = bool(obs.get("left_clear", True))
                    right_clear = bool(obs.get("right_clear", True))
                    if not left_clear and not right_clear:
                        self._send_single_command(
                            endpoint, post_fn, {"command": "stop", "amount": 0, "speed": payload["speed"]}
                        )
                        return {
                            "status": "blocked",
                            "target_url": endpoint,
                            "executed_count": len(results),
                            "total_commands": len(commands),
                            "avoidance_count": avoidance_count,
                            "error": "Obstacle blocking front, left, and right.",
                            "results": results,
                            "last_pose": last_pose,
                        }

                    turn_out = "left" if left_clear else "right"
                    turn_back = "right" if turn_out == "left" else "left"
                    detour_cmds = [
                        {"command": turn_out, "amount": 45, "speed": payload["speed"]},
                        {"command": "forward", "amount": 45, "speed": payload["speed"]},
                        {"command": turn_back, "amount": 45, "speed": payload["speed"]},
                    ]
                    for d_cmd in detour_cmds:
                        ok, d_body, d_status, d_err = self._send_single_command(endpoint, post_fn, d_cmd)
                        if not ok:
                            return {
                                "status": "rejected" if d_status else "error",
                                "target_url": endpoint,
                                "http_status": d_status,
                                "executed_count": len(results),
                                "total_commands": len(commands),
                                "avoidance_count": avoidance_count,
                                "error": f"Avoidance failed: {d_err}",
                                "results": results,
                                "last_pose": last_pose,
                            }
                        results.append(d_body)
                        if "pose" in d_body:
                            last_pose = d_body["pose"]
                    avoidance_count += 1
                    attempts += 1
                    obs = obstacle_checker() or {}

                if obs.get("blocked"):
                    self._send_single_command(
                        endpoint, post_fn, {"command": "stop", "amount": 0, "speed": payload["speed"]}
                    )
                    return {
                        "status": "blocked",
                        "target_url": endpoint,
                        "executed_count": len(results),
                        "total_commands": len(commands),
                        "avoidance_count": avoidance_count,
                        "error": "Obstacle remained in path after max avoidance attempts.",
                        "results": results,
                        "last_pose": last_pose,
                    }

            ok, body, status_code, err = self._send_single_command(endpoint, post_fn, payload)
            if not ok:
                return {
                    "status": "rejected" if status_code else "error",
                    "target_url": endpoint,
                    "http_status": status_code,
                    "executed_count": len(results),
                    "total_commands": len(commands),
                    "avoidance_count": avoidance_count,
                    "error": f"Failed at command #{idx + 1} ({payload['command']}): {err}" if not status_code else err,
                    "results": results,
                    "last_pose": last_pose,
                }

            results.append(body)
            if "pose" in body:
                last_pose = body["pose"]

            if step_delay_s > 0 and idx < len(commands) - 1:
                time.sleep(step_delay_s)

        return {
            "status": "dispatched",
            "mode": ROBOT_MODE,
            "target_url": endpoint,
            "executed_count": len(results),
            "total_commands": len(commands),
            "avoidance_count": avoidance_count,
            "last_pose": last_pose,
            "results": results,
        }

    def plan_user_approach(
        self,
        bearing_deg: float,
        estimated_distance_cm: float,
        stop_distance_cm: float = 15.0,
        speed: int = ROBOT_DEFAULT_SPEED,
    ) -> Dict[str, Any]:
        """Plan clamped turn + forward steps to stop within `stop_distance_cm` of a summoning user."""
        safe_speed = clamp_speed(speed)
        safe_stop_cm = max(5.0, float(stop_distance_cm))
        est_cm = max(0.0, float(estimated_distance_cm))
        commands: List[Dict[str, Any]] = []

        if abs(bearing_deg) >= 2.0:
            commands.extend(chunk_turn_commands(bearing_deg, speed=safe_speed))

        travel_cm = max(0.0, est_cm - safe_stop_cm)
        if travel_cm >= LINEAR_MIN_CM:
            commands.extend(chunk_forward_commands(travel_cm / 100.0, speed=safe_speed))

        commands.append({"command": "stop", "amount": 0, "speed": safe_speed})
        planned_forward_cm = sum(
            c["amount"] for c in commands if c["command"] == "forward"
        )
        within_stop_zone = est_cm <= safe_stop_cm or planned_forward_cm == 0

        return {
            "status": "planned",
            "mode": ROBOT_MODE,
            "bearing_deg": round(float(bearing_deg), 2),
            "estimated_distance_cm": round(est_cm, 1),
            "stop_distance_cm": round(safe_stop_cm, 1),
            "planned_forward_cm": planned_forward_cm,
            "within_stop_zone": within_stop_zone,
            "commands": commands,
            "command_count": len(commands),
        }

    def plan_return_to_pose(
        self,
        current_pose: Dict[str, Any],
        anchor_pose: Dict[str, Any],
        speed: int = ROBOT_DEFAULT_SPEED,
    ) -> Dict[str, Any]:
        """Plan clamped DAMAN commands to return from `current_pose` to `anchor_pose`."""
        safe_speed = clamp_speed(speed)
        cur_x = float(current_pose.get("x_m", 0.0) or 0.0)
        cur_y = float(current_pose.get("y_m", 0.0) or 0.0)
        cur_heading = float(current_pose.get("heading_deg", 0.0) or 0.0)

        anc_x = float(anchor_pose.get("x_m", 0.0) or 0.0)
        anc_y = float(anchor_pose.get("y_m", 0.0) or 0.0)
        anc_heading = float(anchor_pose.get("heading_deg", 0.0) or 0.0)

        dx = anc_x - cur_x
        dy = anc_y - cur_y
        dist_m = math.hypot(dx, dy)
        commands: List[Dict[str, Any]] = []

        if dist_m >= (LINEAR_MIN_CM / 100.0):
            target_heading = math.degrees(math.atan2(dy, dx))
            commands.extend(chunk_turn_commands(target_heading - cur_heading, speed=safe_speed))
            cur_heading = target_heading
            commands.extend(chunk_forward_commands(dist_m, speed=safe_speed))

        commands.extend(chunk_turn_commands(anc_heading - cur_heading, speed=safe_speed))
        commands.append({"command": "stop", "amount": 0, "speed": safe_speed})

        return {
            "status": "planned",
            "mode": ROBOT_MODE,
            "distance_m": round(dist_m, 3),
            "anchor_pose": {"x_m": anc_x, "y_m": anc_y, "heading_deg": anc_heading},
            "commands": commands,
            "command_count": len(commands),
        }

    def dispatch_gesture(
        self,
        gesture: str,
        hold_seconds: float = 1.5,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Send an upper-body gesture command (e.g. `hands_up`) to the configured BridgeServer."""
        clean_gesture = gesture.strip().lower()
        if not clean_gesture:
            raise ValueError("Gesture name must not be empty.")
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        path = ROBOT_GESTURE_PATH if ROBOT_GESTURE_PATH.startswith("/") else f"/{ROBOT_GESTURE_PATH}"
        endpoint = f"{target_base}{path}"
        post_fn = http_post or requests.post
        payload = {"gesture": clean_gesture, "hold_seconds": float(hold_seconds)}

        try:
            resp = post_fn(endpoint, json=payload, timeout=5)
        except Exception as exc:
            return {
                "status": "error",
                "target_url": endpoint,
                "gesture": clean_gesture,
                "error": str(exc),
            }

        status_code = getattr(resp, "status_code", 200)
        body = resp.json() if hasattr(resp, "json") else {}
        if status_code in (404, 405, 501):
            return {
                "status": "unsupported_by_bridge",
                "http_status": status_code,
                "target_url": endpoint,
                "gesture": clean_gesture,
                "detail": "BridgeServer does not expose a gesture endpoint; base motion still succeeded.",
            }
        if status_code >= 400:
            return {
                "status": "rejected",
                "http_status": status_code,
                "target_url": endpoint,
                "gesture": clean_gesture,
                "error": body.get("detail", f"HTTP {status_code}"),
            }
        return {
            "status": "dispatched",
            "mode": ROBOT_MODE,
            "target_url": endpoint,
            "gesture": clean_gesture,
            "response": body,
        }

    # --- Reeman Bigman SLAM HTTP API helpers ---

    def send_reeman_speed(
        self,
        vx: float,
        vth: float,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Send manual linear/angular velocity (`POST /cmd/speed`) to Reeman base."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/speed"
        post_fn = http_post or requests.post
        payload = {"vx": float(vx), "vth": float(vth)}
        try:
            resp = post_fn(endpoint, json=payload, timeout=3)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
                "payload": payload,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def send_reeman_nav(
        self,
        x: float,
        y: float,
        theta: float = 0.0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Navigate Reeman base to map coordinates (`POST /cmd/nav`)."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/nav"
        post_fn = http_post or requests.post
        payload = {"x": float(x), "y": float(y), "theta": float(theta)}
        try:
            resp = post_fn(endpoint, json=payload, timeout=5)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
                "payload": payload,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def cancel_reeman_nav(
        self,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Cancel active Reeman navigation goal (`POST /cmd/cancel_goal`)."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/cancel_goal"
        post_fn = http_post or requests.post
        try:
            resp = post_fn(endpoint, json={}, timeout=3)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def resume_reeman_nav(
        self,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Resume paused Reeman navigation goal (`POST /cmd/resume_nav`)."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/resume_nav"
        post_fn = http_post or requests.post
        try:
            resp = post_fn(endpoint, json={}, timeout=3)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def relocate_reeman_pose(
        self,
        x: float,
        y: float,
        theta: float = 0.0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Set / relocalize Reeman robot pose on the active map (`POST /cmd/reloc_pose`)."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/reloc_pose"
        post_fn = http_post or requests.post
        payload = {"x": float(x), "y": float(y), "theta": float(theta)}
        try:
            resp = post_fn(endpoint, json=payload, timeout=5)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
                "payload": payload,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def _reeman_get_json(
        self,
        path: str,
        timeout: float = 3.0,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Issue a GET request against the Reeman SLAM HTTP API and return parsed JSON on success."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        get_fn = http_get or requests.get
        try:
            resp = get_fn(f"{target_base}{path}", timeout=timeout)
            if getattr(resp, "ok", False):
                data = resp.json()
                return data if isinstance(data, dict) else None
        except Exception:
            pass
        return None

    def _reeman_post_json(
        self,
        path: str,
        payload: Dict[str, Any],
        timeout: float = 5.0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Issue a POST request against the Reeman SLAM HTTP API and return a normalized status dict."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}{path}"
        post_fn = http_post or requests.post
        try:
            resp = post_fn(endpoint, json=payload, timeout=timeout)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
                "payload": payload,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def get_reeman_positions(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch saved map positions & `charging_pile` from `GET /reeman/android_target`."""
        return self._reeman_get_json("/reeman/android_target", timeout=3.0, base_url=base_url, http_get=http_get)

    def get_reeman_map(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch active SLAM map from `GET /reeman/map`, falling back to `GET /reeman/history_map`."""
        data = self._reeman_get_json("/reeman/map", timeout=5.0, base_url=base_url, http_get=http_get)
        if data:
            if isinstance(data.get("map"), dict) and "width" not in data:
                return data["map"]
            return data

        hist = self._reeman_get_json("/reeman/history_map", timeout=5.0, base_url=base_url, http_get=http_get)
        maps = hist.get("maps") if isinstance(hist, dict) else None
        if isinstance(maps, list) and maps:
            first = maps[0]
            if isinstance(first, dict) and isinstance(first.get("map"), dict):
                return first["map"]
            if isinstance(first, dict) and first:
                return first
        return None

    def get_reeman_laser(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch live 2D LiDAR scan coordinates from `GET /reeman/laser`."""
        return self._reeman_get_json("/reeman/laser", timeout=2.0, base_url=base_url, http_get=http_get)

    def find_nearest_person_from_laser(
        self,
        laser_coords: List[Any],
        pose: Dict[str, Any],
        bearing_deg: float = 0.0,
        half_fov_deg: float = 25.0,
        min_dist_m: float = 0.6,
        max_dist_m: float = 8.0,
    ) -> Optional[Dict[str, float]]:
        """Return the closest LiDAR scan point within the forward bearing FOV and distance bounds."""
        if not laser_coords or not isinstance(pose, dict) or "x" not in pose or "y" not in pose:
            return None

        px = float(pose["x"])
        py = float(pose["y"])
        ptheta = float(pose.get("theta", 0.0))
        target_heading = ptheta + math.radians(bearing_deg)

        best: Optional[Dict[str, float]] = None
        for pt in laser_coords:
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                continue
            try:
                wx = float(pt[0])
                wy = float(pt[1])
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(wx) and math.isfinite(wy)):
                continue

            dx = wx - px
            dy = wy - py
            dist = math.hypot(dx, dy)
            if dist < min_dist_m or dist > max_dist_m:
                continue

            world_angle = math.atan2(dy, dx)
            angle_diff = world_angle - target_heading
            rel_angle_deg = math.degrees(math.atan2(math.sin(angle_diff), math.cos(angle_diff)))
            if abs(rel_angle_deg) > half_fov_deg:
                continue

            if best is None or dist < best["distance_m"]:
                best = {
                    "x": wx,
                    "y": wy,
                    "distance_m": dist,
                    "world_angle_rad": world_angle,
                }

        return best

    def get_reeman_walls(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch virtual wall coordinates from `GET /reeman/restrict_layer`."""
        return self._reeman_get_json("/reeman/restrict_layer", timeout=3.0, base_url=base_url, http_get=http_get)

    def get_reeman_mode(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch current Reeman SLAM mode (`GET /reeman/get_mode`)."""
        return self._reeman_get_json("/reeman/get_mode", timeout=3.0, base_url=base_url, http_get=http_get)

    def get_reeman_movebase_status(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch ROS `move_base` status (`GET /reeman/movebase_status`)."""
        return self._reeman_get_json("/reeman/movebase_status", timeout=3.0, base_url=base_url, http_get=http_get)

    def set_reeman_mode(
        self,
        mode: int,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Switch Reeman SLAM mode (`POST /cmd/set_mode`): `1` = Build mode, `2` = Navi mode."""
        if isinstance(mode, bool) or mode not in (1, 2):
            raise ValueError("mode must be 1 (Build mode) or 2 (Navi mode)")
        return self._reeman_post_json(
            "/cmd/set_mode",
            {"mode": int(mode)},
            timeout=5.0,
            base_url=base_url,
            http_post=http_post,
        )

    def save_reeman_map(
        self,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Save current SLAM map on Reeman base (`POST /cmd/save_map`)."""
        return self._reeman_post_json(
            "/cmd/save_map",
            {},
            timeout=25.0,
            base_url=base_url,
            http_post=http_post,
        )

    def save_reeman_position(
        self,
        name: str,
        x: float,
        y: float,
        theta_deg: float = 0.0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Merge and save a named Reeman map position (`POST /cmd/android_target` full dictionary)."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Position name must not be empty")
        existing = self.get_reeman_positions(base_url=base_url, http_get=http_get)
        merged: Dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
        merged[clean_name] = [f"{float(x):.2f}", f"{float(y):.2f}", f"{float(theta_deg):.2f}"]
        return self._reeman_post_json(
            "/cmd/android_target",
            merged,
            timeout=5.0,
            base_url=base_url,
            http_post=http_post,
        )

    def send_reeman_charge(
        self,
        point: str = "charging_pile",
        dock_type: int = 0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Command Reeman base to return to charging port (`POST /cmd/charge`)."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        endpoint = f"{target_base}/cmd/charge"
        post_fn = http_post or requests.post
        payload = {"type": int(dock_type), "point": point}
        try:
            resp = post_fn(endpoint, json=payload, timeout=5)
            return {
                "status": "ok" if getattr(resp, "ok", True) else "error",
                "http_status": getattr(resp, "status_code", 200),
                "target_url": endpoint,
                "payload": payload,
            }
        except Exception as exc:
            return {"status": "error", "target_url": endpoint, "error": str(exc)}

    def get_reeman_pose(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch live `(x, y, theta)` pose from `GET /reeman/pose`."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        get_fn = http_get or requests.get
        try:
            resp = get_fn(f"{target_base}/reeman/pose", timeout=2)
            if getattr(resp, "ok", False):
                return resp.json()
        except Exception:
            pass
        return None

    def get_reeman_base_status(
        self,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch `{battery, chargeFlag, emergencyButton}` from `GET /reeman/base_encode`."""
        target_base = (base_url or get_robot_base_url()).rstrip("/")
        get_fn = http_get or requests.get
        try:
            resp = get_fn(f"{target_base}/reeman/base_encode", timeout=2)
            if getattr(resp, "ok", False):
                return resp.json()
        except Exception:
            pass
        return None

    def check_and_handle_low_battery(
        self,
        threshold_pct: int = LOW_BATTERY_THRESHOLD_PCT,
        cooldown_s: float = 45.0,
        base_url: Optional[str] = None,
        http_get: Optional[Callable[..., Any]] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """If battery < threshold_pct and not charging/estopped, trigger return-to-charge."""
        status = self.get_reeman_base_status(base_url=base_url, http_get=http_get)
        if not status:
            return {"checked": False, "auto_charge_triggered": False}

        battery = int(status.get("battery", 100))
        charge_flag = int(status.get("chargeFlag", 0))
        estop = int(status.get("emergencyButton", 0))
        now = time.time()

        triggered = False
        charge_result: Optional[Dict[str, Any]] = None
        if battery < threshold_pct and charge_flag == 0 and estop == 0:
            if now - self._last_auto_charge_at >= cooldown_s:
                self._last_auto_charge_at = now
                charge_result = self.send_reeman_charge(base_url=base_url, http_post=http_post)
                triggered = True

        return {
            "checked": True,
            "battery": battery,
            "chargeFlag": charge_flag,
            "emergencyButton": estop,
            "threshold_pct": threshold_pct,
            "auto_charge_triggered": triggered,
            "charge_result": charge_result,
        }


robot_motion_service = RobotMotionService()
