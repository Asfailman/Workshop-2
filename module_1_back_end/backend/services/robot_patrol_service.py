"""
DAMAN Closed-Loop Patrol Recorder, Compiler, and Non-Stop Runner
----------------------------------------------------------------
Supports:
  1. Live teleop recording (`start_recording` -> `record_command` -> `stop_recording`)
     with optional auto-closure back to point A and heading realignment.
  2. Map-point / location loop compilation (`A -> B -> C -> D -> A`) with
     same-floor safety validation and end-of-lap heading alignment.
  3. Non-stop background loop execution (`start_patrol` / `stop_patrol`)
     using a thread-safe interruptible worker targeting `/manual/base`.
"""

from __future__ import annotations

import json
import math
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from backend.core.config import ROBOT_DEFAULT_SPEED, ROBOT_MODE, get_robot_base_url
from backend.services.robot_motion_service import (
    LINEAR_MAX_CM,
    LINEAR_MIN_CM,
    TURN_MAX_DEG,
    TURN_MIN_DEG,
    RobotMotionService,
    chunk_forward_commands,
    chunk_turn_commands,
    clamp_speed,
    normalize_angle_deg,
)
from backend.services.vision_obstacle_service import (
    VisionObstacleService,
    vision_obstacle_service,
)

DEFAULT_PATROL_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "patrol_paths.json"
)


def _clamp_manual_command(command: str, amount: int, speed: int) -> Dict[str, Any]:
    cmd = str(command).strip().lower()
    if cmd not in ("forward", "backward", "left", "right", "stop"):
        raise ValueError(f"Unsupported command '{command}'.")
    safe_speed = clamp_speed(int(speed))
    amt = int(amount)
    if cmd in ("forward", "backward"):
        safe_amount = max(LINEAR_MIN_CM, min(amt, LINEAR_MAX_CM))
    elif cmd in ("left", "right"):
        safe_amount = max(TURN_MIN_DEG, min(amt, TURN_MAX_DEG))
    else:
        safe_amount = 0
    return {"command": cmd, "amount": safe_amount, "speed": safe_speed}


class RobotPatrolService:
    """Manages recorded patrol paths, closed-loop compilation, and continuous execution."""

    def __init__(
        self,
        motion_service: Optional[RobotMotionService] = None,
        store_path: Optional[Path] = None,
        obstacle_service: Optional[VisionObstacleService] = None,
    ):
        self.motion_service = motion_service or RobotMotionService()
        self.store_path = Path(store_path) if store_path else DEFAULT_PATROL_FILE
        self.obstacle_service = obstacle_service or vision_obstacle_service
        self._lock = threading.RLock()

        # Live teleop recording state
        self._recording_active: bool = False
        self._recording_name: Optional[str] = None
        self._recording_route_type: str = "patrol"
        self._recording_start_id: Optional[str] = None
        self._recording_start_name: Optional[str] = None
        self._recording_end_id: Optional[str] = None
        self._recording_end_name: Optional[str] = None
        self._recording_commands: List[Dict[str, Any]] = []
        self._rec_x_m: float = 0.0
        self._rec_y_m: float = 0.0
        self._rec_heading_deg: float = 0.0
        self._rec_distance_m: float = 0.0

        # Non-stop patrol runner state
        self._runner_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._patrol_state: str = "IDLE"  # IDLE | RUNNING | STOPPING | COMPLETED | ERROR
        self._active_patrol_name: Optional[str] = None
        self._laps_completed: int = 0
        self._current_step_index: int = 0
        self._total_steps: int = 0
        self._last_pose: Optional[Dict[str, Any]] = None
        self._last_error: Optional[str] = None
        self._summon_anchor_pose: Optional[Dict[str, Any]] = None
        self._resume_patrol_name: Optional[str] = None
        self._resume_step_index: int = 0
        self._active_patrol_start_pose: Optional[Dict[str, Any]] = None
        self._active_patrol_path_points: List[Dict[str, float]] = []
        self._guidance_meta: Optional[Dict[str, Any]] = None
        self._obstacle_alert: Optional[str] = None
        self._detour_count: int = 0
        self._guidance_phase: str = "IDLE"  # IDLE | GUIDING | RETURNING | COMPLETED

    # ------------------------------------------------------------------
    # JSON Persistence
    # ------------------------------------------------------------------

    def _load_all_patrols(self) -> Dict[str, Dict[str, Any]]:
        if not self.store_path.exists():
            return {}
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_all_patrols(self, patrols: Dict[str, Dict[str, Any]]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.store_path, "w", encoding="utf-8") as f:
            json.dump(patrols, f, indent=2)

    def list_patrols(self) -> List[Dict[str, Any]]:
        with self._lock:
            patrols = self._load_all_patrols()
            return [
                {
                    "name": p["name"],
                    "route_type": p.get("route_type", "patrol"),
                    "source_type": p.get("source_type", "unknown"),
                    "start_id": p.get("start_id"),
                    "start_name": p.get("start_name"),
                    "end_id": p.get("end_id"),
                    "end_name": p.get("end_name"),
                    "points_count": len(p.get("points", [])),
                    "command_count": len(p.get("commands", [])),
                    "total_distance_m": p.get("total_distance_m", 0.0),
                    "dwell_seconds": p.get("dwell_seconds", 0.5),
                    "created_at": p.get("created_at"),
                }
                for p in patrols.values()
            ]

    def list_routes(
        self,
        start_id: Optional[str] = None,
        end_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List saved point-to-point guidance routes, optionally filtered by start_id/end_id."""
        with self._lock:
            patrols = self._load_all_patrols()
            results: List[Dict[str, Any]] = []
            for p in patrols.values():
                if p.get("route_type") != "point_to_point":
                    continue
                if start_id and (p.get("start_id") or "").lower() != start_id.strip().lower():
                    continue
                if end_id and (p.get("end_id") or "").lower() != end_id.strip().lower():
                    continue
                results.append(
                    {
                        "name": p["name"],
                        "route_type": "point_to_point",
                        "start_id": p.get("start_id"),
                        "start_name": p.get("start_name"),
                        "end_id": p.get("end_id"),
                        "end_name": p.get("end_name"),
                        "command_count": len(p.get("commands", [])),
                        "total_distance_m": p.get("total_distance_m", 0.0),
                        "created_at": p.get("created_at"),
                    }
                )
            return results

    def find_route(self, start_id: str, end_id: str) -> Optional[Dict[str, Any]]:
        """Find a saved point-to-point route matching (start_id, end_id)."""
        s_clean = start_id.strip().lower()
        e_clean = end_id.strip().lower()
        with self._lock:
            for p in self._load_all_patrols().values():
                if p.get("route_type") != "point_to_point":
                    continue
                if (
                    (p.get("start_id") or "").lower() == s_clean
                    and (p.get("end_id") or "").lower() == e_clean
                ):
                    return p
            return None

    def get_patrol(self, name: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._load_all_patrols().get(name.strip())

    def delete_patrol(self, name: str) -> bool:
        with self._lock:
            patrols = self._load_all_patrols()
            key = name.strip()
            if key not in patrols:
                return False
            del patrols[key]
            self._save_all_patrols(patrols)
            return True

    def _guidance_with_return_worker(
        self,
        forward_commands: List[Dict[str, Any]],
        return_commands: List[Dict[str, Any]],
        step_delay_s: float,
        return_dwell_s: float,
        endpoint: str,
        post_fn: Callable[..., Any],
    ) -> None:
        """Guide user to destination, pause briefly, then autonomously return to start."""
        try:
            # Phase 1: Guide user to destination
            with self._lock:
                self._guidance_phase = "GUIDING"
                self._patrol_state = "RUNNING"
                self._total_steps = len(forward_commands)
                self._current_step_index = 0

            if not self._execute_command_sequence(forward_commands, step_delay_s, endpoint, post_fn):
                return

            self._send_stop_best_effort(endpoint, post_fn)

            # Dwell at destination before returning
            with self._lock:
                self._guidance_phase = "RETURNING"
                self._patrol_state = "RETURNING"
                self._total_steps = len(return_commands)
                self._current_step_index = 0

            if return_dwell_s > 0 and self._stop_event.wait(return_dwell_s):
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return

            # Phase 2: Autonomous return to start
            if not self._execute_command_sequence(return_commands, step_delay_s, endpoint, post_fn):
                return

            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "COMPLETED"
                self._guidance_phase = "COMPLETED"
        except Exception as exc:
            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "ERROR"
                self._last_error = str(exc)

    def _execute_command_sequence(
        self,
        commands: List[Dict[str, Any]],
        step_delay_s: float,
        endpoint: str,
        post_fn: Callable[..., Any],
    ) -> bool:
        for idx, cmd in enumerate(commands):
            if self._stop_event.is_set():
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return False

            with self._lock:
                self._current_step_index = idx + 1

            if str(cmd.get("command", "")).lower() == "forward":
                if not self._handle_obstacle_before_forward(
                    endpoint=endpoint,
                    post_fn=post_fn,
                    speed=clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
                    wait_clear_s=1.0 if step_delay_s > 0 else 0.0,
                ):
                    return False

            payload = {
                "command": str(cmd["command"]),
                "amount": int(cmd.get("amount", 0)),
                "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
            }
            resp = post_fn(endpoint, json=payload, timeout=5)
            status_code = getattr(resp, "status_code", 200)
            body = resp.json() if hasattr(resp, "json") else {}

            if status_code >= 400:
                detail = body.get("detail", f"HTTP {status_code}") if isinstance(body, dict) else f"HTTP {status_code}"
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "ERROR"
                    self._last_error = f"Bridge rejected command #{idx + 1}: {detail}"
                return False

            if isinstance(body, dict) and "pose" in body:
                with self._lock:
                    self._last_pose = body["pose"]

            if step_delay_s > 0 and self._stop_event.wait(step_delay_s):
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return False
        return True

    def save_patrol(self, patrol: Dict[str, Any]) -> Dict[str, Any]:
        key = str(patrol.get("name", "")).strip()
        if not key:
            raise ValueError("Patrol name must not be empty.")
        with self._lock:
            patrols = self._load_all_patrols()
            if patrol.get("route_type") == "point_to_point":
                s_id = (patrol.get("start_id") or "").strip().lower()
                e_id = (patrol.get("end_id") or "").strip().lower()
                if s_id and e_id:
                    dup_keys = [
                        existing_key
                        for existing_key, existing in patrols.items()
                        if existing.get("route_type") == "point_to_point"
                        and (existing.get("start_id") or "").strip().lower() == s_id
                        and (existing.get("end_id") or "").strip().lower() == e_id
                    ]
                    for dup_key in dup_keys:
                        del patrols[dup_key]

            patrol["name"] = key
            patrol.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            patrols[key] = patrol
            self._save_all_patrols(patrols)
            return patrol

    # ------------------------------------------------------------------
    # Live Teleop Recording (A -> B -> C -> D -> A)
    # ------------------------------------------------------------------

    def start_recording(
        self,
        name: str,
        route_type: str = "patrol",
        start_id: Optional[str] = None,
        start_name: Optional[str] = None,
        end_id: Optional[str] = None,
        end_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Recording name must not be empty.")
        clean_type = route_type.strip().lower()
        if clean_type not in ("patrol", "point_to_point"):
            raise ValueError("route_type must be 'patrol' or 'point_to_point'.")
        with self._lock:
            if self._patrol_state == "RUNNING":
                raise RuntimeError("Stop the active patrol before starting a new recording.")
            self._recording_active = True
            self._recording_name = clean_name
            self._recording_route_type = clean_type
            self._recording_start_id = start_id.strip() if start_id else None
            self._recording_start_name = start_name.strip() if start_name else None
            self._recording_end_id = end_id.strip() if end_id else None
            self._recording_end_name = end_name.strip() if end_name else None
            self._recording_commands = []
            self._rec_x_m = 0.0
            self._rec_y_m = 0.0
            self._rec_heading_deg = 0.0
            self._rec_distance_m = 0.0
            return self.get_recording_status()

    def cancel_recording(self) -> Dict[str, Any]:
        """Discard the active recording session without saving."""
        with self._lock:
            self._recording_active = False
            self._recording_name = None
            self._recording_route_type = "patrol"
            self._recording_start_id = None
            self._recording_start_name = None
            self._recording_end_id = None
            self._recording_end_name = None
            self._recording_commands = []
            return self.get_recording_status()

    def record_command(self, command: str, amount: int = 0, speed: int = ROBOT_DEFAULT_SPEED) -> Dict[str, Any]:
        with self._lock:
            if not self._recording_active:
                raise RuntimeError("No active recording session. Call start_recording first.")
            normalized = _clamp_manual_command(command, amount, speed)
            cmd = normalized["command"]
            amt = normalized["amount"]

            if cmd == "forward":
                dist_m = amt / 100.0
                rad = math.radians(self._rec_heading_deg)
                self._rec_x_m += dist_m * math.cos(rad)
                self._rec_y_m += dist_m * math.sin(rad)
                self._rec_distance_m += dist_m
            elif cmd == "backward":
                dist_m = amt / 100.0
                rad = math.radians(self._rec_heading_deg)
                self._rec_x_m -= dist_m * math.cos(rad)
                self._rec_y_m -= dist_m * math.sin(rad)
                self._rec_distance_m += dist_m
            elif cmd == "right":
                self._rec_heading_deg = (self._rec_heading_deg + amt) % 360.0
            elif cmd == "left":
                self._rec_heading_deg = (self._rec_heading_deg - amt) % 360.0

            if cmd != "stop":
                self._recording_commands.append(normalized)

            return self.get_recording_status()

    @staticmethod
    def _build_reverse_commands(
        commands: List[Dict[str, Any]],
        speed: int,
    ) -> List[Dict[str, Any]]:
        """Turn 180 deg and retrace recorded commands in reverse with left/right swapped."""
        reversed_cmds: List[Dict[str, Any]] = list(chunk_turn_commands(180.0, speed=speed))
        for cmd_obj in reversed(commands):
            c = cmd_obj["command"]
            amt = cmd_obj["amount"]
            spd = cmd_obj["speed"]
            if c == "left":
                reversed_cmds.append({"command": "right", "amount": amt, "speed": spd})
            elif c == "right":
                reversed_cmds.append({"command": "left", "amount": amt, "speed": spd})
            else:
                reversed_cmds.append({"command": c, "amount": amt, "speed": spd})
        return reversed_cmds

    def stop_recording(
        self,
        auto_close_loop: bool = True,
        dwell_seconds: float = 0.5,
        speed: int = ROBOT_DEFAULT_SPEED,
        generate_reverse: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            if not self._recording_active or not self._recording_name:
                raise RuntimeError("No active recording session.")

            commands = list(self._recording_commands)
            if not commands:
                self._recording_active = False
                raise ValueError("No movement commands were recorded.")

            safe_speed = clamp_speed(speed)
            heading = self._rec_heading_deg
            total_dist_m = self._rec_distance_m
            auto_closed = False

            if auto_close_loop:
                return_dist = math.hypot(-self._rec_x_m, -self._rec_y_m)
                if return_dist >= (LINEAR_MIN_CM / 100.0):
                    return_heading = math.degrees(math.atan2(-self._rec_y_m, -self._rec_x_m))
                    commands.extend(
                        chunk_turn_commands(return_heading - heading, speed=safe_speed)
                    )
                    fwd_back = chunk_forward_commands(return_dist, speed=safe_speed)
                    commands.extend(fwd_back)
                    total_dist_m += sum(c["amount"] for c in fwd_back) / 100.0
                    heading = return_heading % 360.0
                    auto_closed = True

                # Realign heading back to 0 deg so the next lap starts at the exact same heading
                realign_deg = normalize_angle_deg(0.0 - heading)
                commands.extend(chunk_turn_commands(realign_deg, speed=safe_speed))

            start_label = self._recording_start_name or self._recording_start_id or "A (Start)"
            end_label = self._recording_end_name or self._recording_end_id or "Recorded End"
            patrol_payload: Dict[str, Any] = {
                "name": self._recording_name,
                "route_type": self._recording_route_type,
                "source_type": "teleop",
                "points": [
                    {
                        "label": start_label,
                        "x_m": 0.0,
                        "y_m": 0.0,
                        "location_id": self._recording_start_id,
                    },
                    {
                        "label": end_label,
                        "x_m": round(self._rec_x_m, 3),
                        "y_m": round(self._rec_y_m, 3),
                        "location_id": self._recording_end_id,
                    },
                ],
                "commands": commands,
                "command_count": len(commands),
                "total_distance_m": round(total_dist_m, 2),
                "dwell_seconds": max(0.0, float(dwell_seconds)),
                "auto_closed_to_start": auto_closed,
            }
            if self._recording_start_id:
                patrol_payload["start_id"] = self._recording_start_id
            if self._recording_start_name:
                patrol_payload["start_name"] = self._recording_start_name
            if self._recording_end_id:
                patrol_payload["end_id"] = self._recording_end_id
            if self._recording_end_name:
                patrol_payload["end_name"] = self._recording_end_name

            patrol = self.save_patrol(patrol_payload)

            if (
                generate_reverse
                and not auto_close_loop
                and self._recording_route_type == "point_to_point"
                and self._recording_start_id
                and self._recording_end_id
            ):
                rev_cmds = self._build_reverse_commands(commands, speed=safe_speed)
                rev_name = (
                    f"{self._recording_end_name or self._recording_end_id} to "
                    f"{self._recording_start_name or self._recording_start_id}"
                )
                self.save_patrol(
                    {
                        "name": rev_name,
                        "route_type": "point_to_point",
                        "source_type": "teleop_reverse",
                        "start_id": self._recording_end_id,
                        "start_name": self._recording_end_name,
                        "end_id": self._recording_start_id,
                        "end_name": self._recording_start_name,
                        "points": [
                            {
                                "label": end_label,
                                "x_m": round(self._rec_x_m, 3),
                                "y_m": round(self._rec_y_m, 3),
                                "location_id": self._recording_end_id,
                            },
                            {
                                "label": start_label,
                                "x_m": 0.0,
                                "y_m": 0.0,
                                "location_id": self._recording_start_id,
                            },
                        ],
                        "commands": rev_cmds,
                        "command_count": len(rev_cmds),
                        "total_distance_m": round(total_dist_m, 2),
                        "dwell_seconds": max(0.0, float(dwell_seconds)),
                        "auto_closed_to_start": False,
                    }
                )
                patrol["reverse_route_name"] = rev_name

            self._recording_active = False
            self._recording_name = None
            self._recording_route_type = "patrol"
            self._recording_start_id = None
            self._recording_start_name = None
            self._recording_end_id = None
            self._recording_end_name = None
            self._recording_commands = []
            return patrol

    def get_recording_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "recording": self._recording_active,
                "name": self._recording_name,
                "route_type": self._recording_route_type,
                "start_id": self._recording_start_id,
                "start_name": self._recording_start_name,
                "end_id": self._recording_end_id,
                "end_name": self._recording_end_name,
                "recorded_command_count": len(self._recording_commands),
                "relative_pose": {
                    "x_m": round(self._rec_x_m, 4),
                    "y_m": round(self._rec_y_m, 4),
                    "heading_deg": round(self._rec_heading_deg, 2),
                },
                "total_distance_m": round(self._rec_distance_m, 3),
            }

    # ------------------------------------------------------------------
    # Map Point / Location Closed-Loop Compiler (A -> B -> C -> D -> A)
    # ------------------------------------------------------------------

    def compile_closed_loop_from_points(
        self,
        name: str,
        points: List[Dict[str, Any]],
        initial_heading_deg: float = 0.0,
        speed: int = ROBOT_DEFAULT_SPEED,
        dwell_seconds: float = 0.5,
        save: bool = True,
    ) -> Dict[str, Any]:
        """Compile ordered points [A, B, C, D] into a closed-loop patrol back to A."""
        if len(points) < 2:
            raise ValueError("Provide at least 2 points (e.g. A, B, C, D) for a patrol loop.")

        floors = {p.get("floor") for p in points if p.get("floor") is not None}
        if len(floors) > 1:
            raise ValueError(
                f"Multi-floor patrol points ({sorted(floors)}) are not allowed for non-stop looping due to stairs."
            )

        pct_to_m = self.motion_service.routing_service.pct_to_meters
        metric_pts: List[Tuple[float, float]] = []
        normalized_points: List[Dict[str, Any]] = []

        for idx, pt in enumerate(points):
            if "x_m" in pt and "y_m" in pt and pt["x_m"] is not None and pt["y_m"] is not None:
                xm = float(pt["x_m"])
                ym = float(pt["y_m"])
            elif "x_pct" in pt and "y_pct" in pt and pt["x_pct"] is not None and pt["y_pct"] is not None:
                xm = float(pt["x_pct"]) * pct_to_m
                ym = float(pt["y_pct"]) * pct_to_m
            else:
                raise ValueError(f"Point #{idx + 1} must provide either (x_m, y_m) or (x_pct, y_pct).")

            metric_pts.append((xm, ym))
            normalized_points.append({
                "label": pt.get("label") or f"P{idx + 1}",
                "x_m": round(xm, 3),
                "y_m": round(ym, 3),
                "floor": pt.get("floor"),
                "location_id": pt.get("location_id"),
            })

        # Ensure loop returns to A (points[0])
        first_pt = metric_pts[0]
        last_pt = metric_pts[-1]
        if math.hypot(last_pt[0] - first_pt[0], last_pt[1] - first_pt[1]) > 0.05:
            metric_pts.append(first_pt)
            closed_labels = [p["label"] for p in normalized_points] + [normalized_points[0]["label"]]
        else:
            closed_labels = [p["label"] for p in normalized_points]

        commands, total_dist_m = self._compile_metric_polyline_loop(
            metric_pts,
            initial_heading_deg=initial_heading_deg,
            speed=speed,
        )

        patrol = {
            "name": name.strip(),
            "source_type": "waypoints",
            "points": normalized_points,
            "loop_sequence": closed_labels,
            "commands": commands,
            "command_count": len(commands),
            "total_distance_m": round(total_dist_m, 2),
            "dwell_seconds": max(0.0, float(dwell_seconds)),
            "initial_heading_deg": round(initial_heading_deg, 2),
        }
        if save:
            return self.save_patrol(patrol)
        return patrol

    def compile_closed_loop_from_locations(
        self,
        name: str,
        location_ids: List[str],
        initial_heading_deg: float = 0.0,
        speed: int = ROBOT_DEFAULT_SPEED,
        dwell_seconds: float = 0.5,
        save: bool = True,
    ) -> Dict[str, Any]:
        """Compile campus location IDs [A, B, C, D] along FTMK corridors back to A."""
        clean_ids = [loc.strip() for loc in location_ids if loc and loc.strip()]
        if len(clean_ids) < 2:
            raise ValueError("Provide at least 2 campus location IDs for a patrol loop.")

        closed_ids = clean_ids if clean_ids[0] == clean_ids[-1] else clean_ids + [clean_ids[0]]
        routing = self.motion_service.routing_service
        pct_to_m = routing.pct_to_meters

        full_metric_pts: List[Tuple[float, float]] = []
        point_summaries: List[Dict[str, Any]] = []

        for idx in range(len(closed_ids) - 1):
            src = closed_ids[idx]
            dst = closed_ids[idx + 1]
            route = routing.get_shortest_route(src, dst)
            if "error" in route:
                raise ValueError(f"Route leg {src} -> {dst} failed: {route['error']}")

            pts_pct, stair_cp = self.motion_service._extract_pre_stair_points(src, dst, route)
            if stair_cp is not None:
                raise ValueError(
                    f"Route leg {src} -> {dst} crosses stairs ({stair_cp.get('title')}). "
                    "Non-stop patrol loops must stay on the same floor."
                )
            if len(pts_pct) < 2:
                raise ValueError(f"Route leg {src} -> {dst} has no 2D corridor geometry.")

            leg_metric = [(x * pct_to_m, y * pct_to_m) for x, y in pts_pct]
            if not full_metric_pts:
                full_metric_pts.extend(leg_metric)
            else:
                # Avoid duplicate junction point
                if math.hypot(leg_metric[0][0] - full_metric_pts[-1][0], leg_metric[0][1] - full_metric_pts[-1][1]) < 0.05:
                    full_metric_pts.extend(leg_metric[1:])
                else:
                    full_metric_pts.extend(leg_metric)

            loc_meta = routing.geo_locations.get(src, {})
            point_summaries.append({
                "label": loc_meta.get("name", src),
                "location_id": src,
                "floor": loc_meta.get("floor"),
                "x_m": round(leg_metric[0][0], 3),
                "y_m": round(leg_metric[0][1], 3),
            })

        commands, total_dist_m = self._compile_metric_polyline_loop(
            full_metric_pts,
            initial_heading_deg=initial_heading_deg,
            speed=speed,
        )

        patrol = {
            "name": name.strip(),
            "source_type": "locations",
            "points": point_summaries,
            "loop_sequence": closed_ids,
            "commands": commands,
            "command_count": len(commands),
            "total_distance_m": round(total_dist_m, 2),
            "dwell_seconds": max(0.0, float(dwell_seconds)),
            "initial_heading_deg": round(initial_heading_deg, 2),
        }
        if save:
            return self.save_patrol(patrol)
        return patrol

    @staticmethod
    def _compile_metric_polyline_loop(
        metric_pts: List[Tuple[float, float]],
        initial_heading_deg: float,
        speed: int,
    ) -> Tuple[List[Dict[str, Any]], float]:
        """Turn a closed metric polyline into DAMAN commands returning to initial_heading_deg."""
        safe_speed = clamp_speed(speed)
        commands: List[Dict[str, Any]] = []
        current_heading = initial_heading_deg
        total_dist_m = 0.0

        for i in range(1, len(metric_pts)):
            dx = metric_pts[i][0] - metric_pts[i - 1][0]
            dy = metric_pts[i][1] - metric_pts[i - 1][1]
            seg_m = math.hypot(dx, dy)
            if seg_m < (LINEAR_MIN_CM / 100.0):
                continue

            target_heading = math.degrees(math.atan2(dy, dx))
            delta = normalize_angle_deg(target_heading - current_heading)
            commands.extend(chunk_turn_commands(delta, speed=safe_speed))
            current_heading = target_heading

            fwd_cmds = chunk_forward_commands(seg_m, speed=safe_speed)
            commands.extend(fwd_cmds)
            total_dist_m += sum(c["amount"] for c in fwd_cmds) / 100.0

        if not commands:
            raise ValueError("Patrol path is too short to generate any movement commands.")

        # Realign back to initial_heading_deg at point A so lap N+1 starts cleanly
        realign_delta = normalize_angle_deg(initial_heading_deg - current_heading)
        commands.extend(chunk_turn_commands(realign_delta, speed=safe_speed))
        return commands, total_dist_m

    # ------------------------------------------------------------------
    # Non-Stop Loop Runner
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_path_points(
        commands: List[Dict[str, Any]],
        start_pose: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, float]]:
        pose = dict(start_pose or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0})
        x = float(pose.get("x_m", 0.0))
        y = float(pose.get("y_m", 0.0))
        heading = float(pose.get("heading_deg", 0.0))
        pts: List[Dict[str, float]] = [{"x_m": round(x, 4), "y_m": round(y, 4)}]
        for cmd in commands:
            c = str(cmd.get("command", "")).lower()
            amt = float(cmd.get("amount", 0))
            if c == "forward":
                rad = math.radians(heading)
                x += (amt / 100.0) * math.cos(rad)
                y += (amt / 100.0) * math.sin(rad)
                pts.append({"x_m": round(x, 4), "y_m": round(y, 4)})
            elif c == "backward":
                rad = math.radians(heading)
                x -= (amt / 100.0) * math.cos(rad)
                y -= (amt / 100.0) * math.sin(rad)
                pts.append({"x_m": round(x, 4), "y_m": round(y, 4)})
            elif c == "right":
                heading = normalize_angle_deg(heading + amt)
            elif c == "left":
                heading = normalize_angle_deg(heading - amt)
        return pts

    def start_patrol(
        self,
        name: str,
        step_delay_s: float = 0.08,
        dwell_seconds: Optional[float] = None,
        max_laps: Optional[int] = None,
        start_step_index: int = 0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        patrol = self.get_patrol(name)
        if patrol is None:
            raise KeyError(f"Patrol '{name}' not found.")
        commands = patrol.get("commands", [])
        if not commands:
            raise ValueError(f"Patrol '{name}' has no commands.")

        with self._lock:
            if self._patrol_state == "RUNNING" and self._runner_thread and self._runner_thread.is_alive():
                raise RuntimeError(f"Patrol '{self._active_patrol_name}' is already running. Stop it first.")
            if self._recording_active:
                raise RuntimeError("Stop active recording before starting patrol.")

            safe_start_idx = max(0, int(start_step_index)) % len(commands)
            self._stop_event.clear()
            self._patrol_state = "RUNNING"
            self._active_patrol_name = patrol["name"]
            self._laps_completed = 0
            self._current_step_index = safe_start_idx
            self._total_steps = len(commands)
            self._last_error = None
            if safe_start_idx == 0 or self._active_patrol_start_pose is None:
                base_start = dict(
                    patrol.get("start_pose")
                    or self._last_pose
                    or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}
                )
                self._active_patrol_start_pose = base_start
                self._active_patrol_path_points = self._compute_path_points(commands, base_start)
            anchor_start_pose = dict(self._active_patrol_start_pose)

            lap_dwell = float(dwell_seconds) if dwell_seconds is not None else float(patrol.get("dwell_seconds", 0.5))
            target_base = (base_url or get_robot_base_url()).rstrip("/")
            endpoint = f"{target_base}/manual/base"
            post_fn = http_post or requests.post

            self._runner_thread = threading.Thread(
                target=self._patrol_loop_worker,
                args=(commands, float(step_delay_s), max(0.0, lap_dwell), max_laps, endpoint, post_fn, safe_start_idx, anchor_start_pose),
                daemon=True,
                name=f"DamanPatrol-{patrol['name']}",
            )
            self._runner_thread.start()

        return self.get_patrol_status()

    def _patrol_loop_worker(
        self,
        commands: List[Dict[str, Any]],
        step_delay_s: float,
        dwell_seconds: float,
        max_laps: Optional[int],
        endpoint: str,
        post_fn: Callable[..., Any],
        start_step_index: int = 0,
        anchor_start_pose: Optional[Dict[str, Any]] = None,
    ) -> None:
        lap = 0
        try:
            while not self._stop_event.is_set():
                if max_laps is not None and lap >= max_laps:
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._patrol_state = "COMPLETED"
                    return

                first_idx = start_step_index if lap == 0 else 0
                for idx in range(first_idx, len(commands)):
                    cmd = commands[idx]
                    if self._stop_event.is_set():
                        self._send_stop_best_effort(endpoint, post_fn)
                        with self._lock:
                            self._patrol_state = "IDLE"
                            self._guidance_phase = "IDLE"
                        return

                    with self._lock:
                        self._current_step_index = idx + 1

                    if str(cmd.get("command", "")).lower() == "forward":
                        if not self._handle_obstacle_before_forward(
                            endpoint=endpoint,
                            post_fn=post_fn,
                            speed=clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
                            wait_clear_s=1.0 if step_delay_s > 0 else 0.0,
                        ):
                            return

                    payload = {
                        "command": str(cmd["command"]),
                        "amount": int(cmd.get("amount", 0)),
                        "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
                    }
                    resp = post_fn(endpoint, json=payload, timeout=5)
                    status_code = getattr(resp, "status_code", 200)
                    body = resp.json() if hasattr(resp, "json") else {}

                    if status_code >= 400:
                        detail = body.get("detail", f"HTTP {status_code}") if isinstance(body, dict) else f"HTTP {status_code}"
                        self._send_stop_best_effort(endpoint, post_fn)
                        with self._lock:
                            self._patrol_state = "ERROR"
                            self._last_error = f"Bridge rejected command #{idx + 1}: {detail}"
                        return

                    if isinstance(body, dict) and "pose" in body:
                        with self._lock:
                            self._last_pose = body["pose"]

                    if step_delay_s > 0 and self._stop_event.wait(step_delay_s):
                        self._send_stop_best_effort(endpoint, post_fn)
                        with self._lock:
                            self._patrol_state = "IDLE"
                        return

                lap += 1
                with self._lock:
                    self._laps_completed = lap

                if max_laps is not None and lap >= max_laps:
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._patrol_state = "COMPLETED"
                    return

                # Re-align to exact lap start pose to prevent multi-lap integer rounding drift
                if anchor_start_pose is not None:
                    with self._lock:
                        cur_pose = dict(self._last_pose) if self._last_pose else None
                    if cur_pose is not None:
                        dx = float(anchor_start_pose.get("x_m", 0.0)) - float(cur_pose.get("x_m", 0.0))
                        dy = float(anchor_start_pose.get("y_m", 0.0)) - float(cur_pose.get("y_m", 0.0))
                        d_err = math.hypot(dx, dy)
                        h_err = abs(normalize_angle_deg(
                            float(anchor_start_pose.get("heading_deg", 0.0)) - float(cur_pose.get("heading_deg", 0.0))
                        ))
                        if d_err > 0.03 or h_err > 1.5:
                            corr_plan = self.motion_service.plan_return_to_pose(cur_pose, anchor_start_pose)
                            for c_cmd in corr_plan.get("commands", []):
                                if c_cmd.get("command") == "stop":
                                    continue
                                if self._stop_event.is_set():
                                    break
                                c_resp = post_fn(endpoint, json=c_cmd, timeout=5)
                                c_body = c_resp.json() if hasattr(c_resp, "json") else {}
                                if isinstance(c_body, dict) and "pose" in c_body:
                                    with self._lock:
                                        self._last_pose = c_body["pose"]

                if dwell_seconds > 0 and self._stop_event.wait(dwell_seconds):
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._patrol_state = "IDLE"
                    return
        except Exception as exc:
            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "ERROR"
                self._last_error = str(exc)

    def _handle_obstacle_before_forward(
        self,
        endpoint: str,
        post_fn: Callable[..., Any],
        speed: int,
        wait_clear_s: float = 1.0,
    ) -> bool:
        """Stop immediately if an obstacle is <= 15 cm, find an alternative path, and resume."""
        assessment = self.obstacle_service.assess_clearance()
        if not assessment.camera_healthy:
            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "ERROR"
                self._last_error = "Camera stream lost — emergency stop engaged"
                self._obstacle_alert = "Camera feed lost — robot stopped"
            return False

        if not assessment.center_blocked:
            return True

        self._send_stop_best_effort(endpoint, post_fn)
        label = assessment.nearest_label or "Obstacle"
        dist = assessment.nearest_distance_cm
        with self._lock:
            self._patrol_state = "AVOIDING_OBSTACLE"
            self._obstacle_alert = (
                f"{label} detected at {dist} cm "
                f"(<= {self.obstacle_service.stop_threshold_cm:.0f} cm) — stopped"
            )

        if wait_clear_s > 0 and self._stop_event.wait(wait_clear_s):
            return False

        recheck = self.obstacle_service.assess_clearance()
        if not recheck.center_blocked:
            with self._lock:
                self._obstacle_alert = None
                self._patrol_state = "RUNNING"
            return True

        turn_dir = recheck.recommended_turn
        if turn_dir is None:
            with self._lock:
                self._obstacle_alert = "Blocked on all sides — waiting for clearance"
            return False

        opp_dir = "right" if turn_dir == "left" else "left"
        with self._lock:
            self._obstacle_alert = f"{label} at {dist} cm — taking {turn_dir} alternative path"

        detour_cmds = [
            {"command": turn_dir, "amount": 45, "speed": speed},
            {"command": "forward", "amount": 35, "speed": speed},
            {"command": opp_dir, "amount": 45, "speed": speed},
            {"command": "forward", "amount": 35, "speed": speed},
            {"command": opp_dir, "amount": 45, "speed": speed},
            {"command": "forward", "amount": 35, "speed": speed},
            {"command": turn_dir, "amount": 45, "speed": speed},
        ]

        for d_cmd in detour_cmds:
            if self._stop_event.is_set():
                self._send_stop_best_effort(endpoint, post_fn)
                return False
            if d_cmd["command"] == "forward":
                if self.obstacle_service.assess_clearance().center_blocked:
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._obstacle_alert = "Obstacle encountered during detour — stopped"
                    return False
            resp = post_fn(endpoint, json=d_cmd, timeout=5)
            if getattr(resp, "status_code", 200) >= 400:
                self._send_stop_best_effort(endpoint, post_fn)
                return False

        with self._lock:
            self._detour_count += 1
            self._obstacle_alert = None
            self._patrol_state = "RUNNING"
        return True

    def _guidance_with_return_worker(
        self,
        forward_commands: List[Dict[str, Any]],
        return_commands: List[Dict[str, Any]],
        step_delay_s: float,
        return_dwell_s: float,
        endpoint: str,
        post_fn: Callable[..., Any],
    ) -> None:
        """Guide user to destination, pause briefly, then autonomously return to start."""
        try:
            # Phase 1: Guide user to destination
            with self._lock:
                self._guidance_phase = "GUIDING"
                self._patrol_state = "RUNNING"
                self._total_steps = len(forward_commands)
                self._current_step_index = 0

            if not self._execute_command_sequence(forward_commands, step_delay_s, endpoint, post_fn):
                return

            self._send_stop_best_effort(endpoint, post_fn)

            # Dwell at destination before returning
            with self._lock:
                self._guidance_phase = "RETURNING"
                self._patrol_state = "RETURNING"
                self._total_steps = len(return_commands)
                self._current_step_index = 0

            if return_dwell_s > 0 and self._stop_event.wait(return_dwell_s):
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return

            # Phase 2: Autonomous return to start
            if not self._execute_command_sequence(return_commands, step_delay_s, endpoint, post_fn):
                return

            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "COMPLETED"
                self._guidance_phase = "COMPLETED"
        except Exception as exc:
            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "ERROR"
                self._last_error = str(exc)

    def _execute_command_sequence(
        self,
        commands: List[Dict[str, Any]],
        step_delay_s: float,
        endpoint: str,
        post_fn: Callable[..., Any],
    ) -> bool:
        for idx, cmd in enumerate(commands):
            if self._stop_event.is_set():
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return False

            with self._lock:
                self._current_step_index = idx + 1

            if str(cmd.get("command", "")).lower() == "forward":
                if not self._handle_obstacle_before_forward(
                    endpoint=endpoint,
                    post_fn=post_fn,
                    speed=clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
                    wait_clear_s=1.0 if step_delay_s > 0 else 0.0,
                ):
                    return False

            payload = {
                "command": str(cmd["command"]),
                "amount": int(cmd.get("amount", 0)),
                "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
            }
            resp = post_fn(endpoint, json=payload, timeout=5)
            status_code = getattr(resp, "status_code", 200)
            body = resp.json() if hasattr(resp, "json") else {}

            if status_code >= 400:
                detail = body.get("detail", f"HTTP {status_code}") if isinstance(body, dict) else f"HTTP {status_code}"
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "ERROR"
                    self._last_error = f"Bridge rejected command #{idx + 1}: {detail}"
                return False

            if isinstance(body, dict) and "pose" in body:
                with self._lock:
                    self._last_pose = body["pose"]

            if step_delay_s > 0 and self._stop_event.wait(step_delay_s):
                self._send_stop_best_effort(endpoint, post_fn)
                with self._lock:
                    self._patrol_state = "IDLE"
                    self._guidance_phase = "IDLE"
                return False
        return True

    @staticmethod
    def _send_stop_best_effort(endpoint: str, post_fn: Callable[..., Any]) -> None:
        try:
            post_fn(endpoint, json={"command": "stop", "amount": 0, "speed": ROBOT_DEFAULT_SPEED}, timeout=2)
        except Exception:
            pass

    def stop_patrol(
        self,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
        wait_timeout_s: float = 2.0,
    ) -> Dict[str, Any]:
        with self._lock:
            was_running = self._patrol_state == "RUNNING"
            if was_running:
                self._patrol_state = "STOPPING"
            self._stop_event.set()
            thread = self._runner_thread

        if thread is not None and thread.is_alive():
            thread.join(timeout=wait_timeout_s)

        target_base = (base_url or get_robot_base_url()).rstrip("/")
        self._send_stop_best_effort(f"{target_base}/manual/base", http_post or requests.post)

        with self._lock:
            if self._patrol_state in ("STOPPING", "RUNNING"):
                self._patrol_state = "IDLE"
            self._runner_thread = None
            return self.get_patrol_status()

    def get_patrol_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": ROBOT_MODE,
                "state": self._patrol_state,
                "active_patrol_name": self._active_patrol_name,
                "laps_completed": self._laps_completed,
                "current_step_index": self._current_step_index,
                "total_steps": self._total_steps,
                "last_pose": self._last_pose,
                "last_error": self._last_error,
                "summon_anchor_pose": self._summon_anchor_pose,
                "resume_patrol_name": self._resume_patrol_name,
                "active_patrol_start_pose": self._active_patrol_start_pose,
                "active_patrol_path_points": list(self._active_patrol_path_points),
                "recording": self.get_recording_status(),
            }

    def save_summon_anchor(self, anchor_pose: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            was_running = self._patrol_state == "RUNNING"
            self._resume_patrol_name = self._active_patrol_name if was_running else None
            self._resume_step_index = self._current_step_index if was_running else 0
            pose = anchor_pose or self._last_pose or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}
            self._summon_anchor_pose = dict(pose)
            return {
                "anchor_pose": dict(self._summon_anchor_pose),
                "resume_patrol_name": self._resume_patrol_name,
                "resume_step_index": self._resume_step_index,
            }

    def clear_summon_anchor(self) -> Optional[str]:
        with self._lock:
            name = self._resume_patrol_name
            self._summon_anchor_pose = None
            self._resume_patrol_name = None
            self._resume_step_index = 0
            return name

    def consume_summon_resume(self) -> Tuple[Optional[str], int]:
        with self._lock:
            name = self._resume_patrol_name
            step_idx = self._resume_step_index
            self._summon_anchor_pose = None
            self._resume_patrol_name = None
            self._resume_step_index = 0
            return name, step_idx

    # ------------------------------------------------------------------
    # Point-to-Point User Guidance (Recorded Route First, Dijkstra Fallback)
    # ------------------------------------------------------------------

    def resolve_guidance_plan(
        self,
        start_id: str,
        destination_id: str,
        start_name: Optional[str] = None,
        destination_name: Optional[str] = None,
        speed: int = ROBOT_DEFAULT_SPEED,
    ) -> Dict[str, Any]:
        """Resolve a guidance command plan: prefer Admin-recorded route, else Dijkstra."""
        recorded = self.find_route(start_id, destination_id)
        if recorded and recorded.get("commands"):
            return {
                "source": "recorded_route",
                "route_name": recorded["name"],
                "start_id": recorded.get("start_id", start_id),
                "start_name": recorded.get("start_name") or start_name or start_id,
                "destination_id": recorded.get("end_id", destination_id),
                "destination_name": recorded.get("end_name") or destination_name or destination_id,
                "commands": list(recorded["commands"]),
                "command_count": len(recorded["commands"]),
                "total_distance_m": recorded.get("total_distance_m", 0.0),
                "paused_at_stairs": False,
            }

        plan = self.motion_service.plan_from_route(
            start_id=start_id,
            destination_id=destination_id,
            speed=speed,
        )
        if "error" in plan:
            raise ValueError(plan["error"])

        commands = list(plan.get("commands", []))
        if not commands:
            raise ValueError(f"No drivable commands generated for {start_id} -> {destination_id}.")

        raw_start = plan.get("start")
        raw_dest = plan.get("destination")
        resolved_start_name = (
            start_name
            or (raw_start.get("name") if isinstance(raw_start, dict) else raw_start)
            or start_id
        )
        resolved_dest_name = (
            destination_name
            or (raw_dest.get("name") if isinstance(raw_dest, dict) else raw_dest)
            or destination_id
        )

        return {
            "source": "dijkstra_map",
            "route_name": f"{resolved_start_name} to {resolved_dest_name}",
            "start_id": start_id,
            "start_name": str(resolved_start_name),
            "destination_id": destination_id,
            "destination_name": str(resolved_dest_name),
            "commands": commands,
            "command_count": len(commands),
            "total_distance_m": plan.get("route_total_distance_m", 0.0),
            "paused_at_stairs": bool(plan.get("paused_at_stairs", False)),
        }

    def start_guidance(
        self,
        start_id: str,
        destination_id: str,
        start_name: Optional[str] = None,
        destination_name: Optional[str] = None,
        speed: int = ROBOT_DEFAULT_SPEED,
        step_delay_s: float = 0.08,
        auto_return: bool = True,
        return_dwell_s: float = 2.5,
        dry_run: bool = False,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Resolve and execute a point-to-point guidance escort to destination_id."""
        resolved = self.resolve_guidance_plan(
            start_id=start_id,
            destination_id=destination_id,
            start_name=start_name,
            destination_name=destination_name,
            speed=speed,
        )
        commands = resolved["commands"]
        return_commands: List[Dict[str, Any]] = []
        if auto_return:
            rev_route = self.find_route(destination_id, start_id)
            if rev_route and rev_route.get("commands"):
                return_commands = list(rev_route["commands"])
            else:
                return_commands = self._build_reverse_commands(commands, speed=clamp_speed(speed))

        if dry_run:
            return {
                "dry_run": True,
                "auto_return": auto_return,
                "guidance": {k: v for k, v in resolved.items() if k != "commands"},
                "commands": commands,
                "return_commands": return_commands,
            }

        self.stop_patrol(base_url=base_url, http_post=http_post)

        with self._lock:
            self._stop_event.clear()
            self._patrol_state = "RUNNING"
            self._guidance_phase = "GUIDING"
            self._active_patrol_name = resolved["route_name"]
            self._laps_completed = 0
            self._current_step_index = 0
            self._total_steps = len(commands)
            self._last_error = None
            self._obstacle_alert = None
            self._detour_count = 0
            self._guidance_meta = {
                **{k: v for k, v in resolved.items() if k != "commands"},
                "auto_return": auto_return,
            }

            target_base = (base_url or get_robot_base_url()).rstrip("/")
            endpoint = f"{target_base}/manual/base"
            post_fn = http_post or requests.post

            if auto_return and return_commands:
                self._runner_thread = threading.Thread(
                    target=self._guidance_with_return_worker,
                    args=(
                        commands,
                        return_commands,
                        float(step_delay_s),
                        max(0.0, float(return_dwell_s)),
                        endpoint,
                        post_fn,
                    ),
                    daemon=True,
                    name=f"DamanGuidance-{start_id}-to-{destination_id}",
                )
            else:
                self._runner_thread = threading.Thread(
                    target=self._patrol_loop_worker,
                    args=(commands, float(step_delay_s), 0.0, 1, endpoint, post_fn),
                    daemon=True,
                    name=f"DamanGuidance-{start_id}-to-{destination_id}",
                )
            self._runner_thread.start()

        return self.get_guidance_status()

    def get_guidance_status(self) -> Dict[str, Any]:
        with self._lock:
            total = self._total_steps
            step = self._current_step_index
            pct = int(round((step / total) * 100)) if total > 0 else 0
            return {
                "state": self._patrol_state,
                "phase": self._guidance_phase,
                "current_step_index": step,
                "total_steps": total,
                "progress_pct": min(100, pct),
                "obstacle_alert": self._obstacle_alert,
                "detour_count": self._detour_count,
                "last_error": self._last_error,
                "guidance": dict(self._guidance_meta) if self._guidance_meta else None,
            }


robot_patrol_service = RobotPatrolService()
