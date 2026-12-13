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
    ):
        self.motion_service = motion_service or RobotMotionService()
        self.store_path = Path(store_path) if store_path else DEFAULT_PATROL_FILE
        self._lock = threading.RLock()

        # Live teleop recording state
        self._recording_active: bool = False
        self._recording_name: Optional[str] = None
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

        # Obstacle avoidance state
        self._obstacle_blocked: bool = False
        self._obstacle_source: Optional[str] = None
        self._obstacle_distance_cm: Optional[float] = None
        self._obstacle_left_clear: bool = True
        self._obstacle_right_clear: bool = True
        self._obstacle_updated_at: float = 0.0
        self._obstacle_ttl_s: float = 2.0
        self._avoiding_obstacle: bool = False
        self._avoidance_count: int = 0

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
                    "source_type": p.get("source_type", "unknown"),
                    "points_count": len(p.get("points", [])),
                    "command_count": len(p.get("commands", [])),
                    "total_distance_m": p.get("total_distance_m", 0.0),
                    "dwell_seconds": p.get("dwell_seconds", 0.5),
                    "created_at": p.get("created_at"),
                }
                for p in patrols.values()
            ]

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

    def save_patrol(self, patrol: Dict[str, Any]) -> Dict[str, Any]:
        key = str(patrol.get("name", "")).strip()
        if not key:
            raise ValueError("Patrol name must not be empty.")
        with self._lock:
            patrols = self._load_all_patrols()
            patrol["name"] = key
            patrol.setdefault("created_at", datetime.now(timezone.utc).isoformat())
            patrols[key] = patrol
            self._save_all_patrols(patrols)
            return patrol

    # ------------------------------------------------------------------
    # Live Teleop Recording (A -> B -> C -> D -> A)
    # ------------------------------------------------------------------

    def start_recording(self, name: str) -> Dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Recording patrol name must not be empty.")
        with self._lock:
            if self._patrol_state == "RUNNING":
                raise RuntimeError("Stop the active patrol before starting a new recording.")
            self._recording_active = True
            self._recording_name = clean_name
            self._recording_commands = []
            self._rec_x_m = 0.0
            self._rec_y_m = 0.0
            self._rec_heading_deg = 0.0
            self._rec_distance_m = 0.0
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

    def stop_recording(
        self,
        auto_close_loop: bool = True,
        dwell_seconds: float = 0.5,
        speed: int = ROBOT_DEFAULT_SPEED,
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

            patrol = self.save_patrol(
                {
                    "name": self._recording_name,
                    "source_type": "teleop",
                    "points": [
                        {"label": "A (Start)", "x_m": 0.0, "y_m": 0.0},
                        {
                            "label": "Recorded End Before Close",
                            "x_m": round(self._rec_x_m, 3),
                            "y_m": round(self._rec_y_m, 3),
                        },
                    ],
                    "commands": commands,
                    "command_count": len(commands),
                    "total_distance_m": round(total_dist_m, 2),
                    "dwell_seconds": max(0.0, float(dwell_seconds)),
                    "auto_closed_to_start": auto_closed,
                }
            )

            self._recording_active = False
            self._recording_name = None
            self._recording_commands = []
            return patrol

    def get_recording_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "recording": self._recording_active,
                "name": self._recording_name,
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

    def start_patrol(
        self,
        name: str,
        step_delay_s: float = 0.08,
        dwell_seconds: Optional[float] = None,
        max_laps: Optional[int] = None,
        start_step_index: int = 0,
        base_url: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
        http_get: Optional[Callable[..., Any]] = None,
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

            lap_dwell = float(dwell_seconds) if dwell_seconds is not None else float(patrol.get("dwell_seconds", 0.5))
            target_base = (base_url or get_robot_base_url()).rstrip("/")
            endpoint = f"{target_base}/manual/base"
            post_fn = http_post or requests.post
            get_fn = http_get or requests.get

            self._runner_thread = threading.Thread(
                target=self._patrol_loop_worker,
                args=(commands, float(step_delay_s), max(0.0, lap_dwell), max_laps, safe_start_idx, target_base, endpoint, post_fn, get_fn),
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
        start_step_index: int,
        target_base: str,
        endpoint: str,
        post_fn: Callable[..., Any],
        get_fn: Callable[..., Any],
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
                        return

                    with self._lock:
                        self._current_step_index = idx + 1

                    payload = {
                        "command": str(cmd["command"]),
                        "amount": int(cmd.get("amount", 0)),
                        "speed": clamp_speed(int(cmd.get("speed", ROBOT_DEFAULT_SPEED))),
                    }

                    if payload["command"] == "forward":
                        obstacle = self._check_obstacle(target_base, get_fn)
                        if obstacle.get("blocked"):
                            rejoined = self._avoid_obstacle_and_rejoin(
                                target_base=target_base,
                                endpoint=endpoint,
                                post_fn=post_fn,
                                get_fn=get_fn,
                                initial_obstacle=obstacle,
                                speed=payload["speed"],
                            )
                            if not rejoined:
                                return

                    ok = self._execute_patrol_command(
                        endpoint=endpoint,
                        post_fn=post_fn,
                        payload=payload,
                        step_label=f"#{idx + 1}",
                    )
                    if not ok:
                        return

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

    def _execute_patrol_command(
        self,
        endpoint: str,
        post_fn: Callable[..., Any],
        payload: Dict[str, Any],
        step_label: str = "step",
    ) -> bool:
        resp = post_fn(endpoint, json=payload, timeout=5)
        status_code = getattr(resp, "status_code", 200)
        body = resp.json() if hasattr(resp, "json") else {}

        if status_code >= 400:
            detail = body.get("detail", f"HTTP {status_code}") if isinstance(body, dict) else f"HTTP {status_code}"
            self._send_stop_best_effort(endpoint, post_fn)
            with self._lock:
                self._patrol_state = "ERROR"
                self._last_error = f"Bridge rejected command {step_label}: {detail}"
            return False

        with self._lock:
            if isinstance(body, dict) and "pose" in body:
                self._last_pose = body["pose"]
            else:
                self._apply_dead_reckoning_pose(payload)
        return True

    def _apply_dead_reckoning_pose(self, payload: Dict[str, Any]) -> None:
        pose = dict(self._last_pose or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0})
        cmd = payload.get("command", "")
        amt = float(payload.get("amount", 0))
        heading = float(pose.get("heading_deg", 0.0))
        rad = math.radians(heading)
        if cmd == "forward":
            pose["x_m"] = round(float(pose.get("x_m", 0.0)) + (amt / 100.0) * math.cos(rad), 4)
            pose["y_m"] = round(float(pose.get("y_m", 0.0)) + (amt / 100.0) * math.sin(rad), 4)
        elif cmd == "backward":
            pose["x_m"] = round(float(pose.get("x_m", 0.0)) - (amt / 100.0) * math.cos(rad), 4)
            pose["y_m"] = round(float(pose.get("y_m", 0.0)) - (amt / 100.0) * math.sin(rad), 4)
        elif cmd == "right":
            pose["heading_deg"] = round(normalize_angle_deg(heading + amt), 2)
        elif cmd == "left":
            pose["heading_deg"] = round(normalize_angle_deg(heading - amt), 2)
        self._last_pose = pose

    def report_obstacle(
        self,
        blocked: bool,
        source: str = "tablet_camera",
        distance_cm: Optional[float] = None,
        left_clear: bool = True,
        right_clear: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            self._obstacle_blocked = bool(blocked)
            self._obstacle_source = source
            self._obstacle_distance_cm = distance_cm
            self._obstacle_left_clear = bool(left_clear)
            self._obstacle_right_clear = bool(right_clear)
            self._obstacle_updated_at = time.monotonic()
            return self.get_patrol_status()

    def _check_obstacle(self, target_base: str, get_fn: Callable[..., Any]) -> Dict[str, Any]:
        with self._lock:
            if self._obstacle_blocked and (time.monotonic() - self._obstacle_updated_at) <= self._obstacle_ttl_s:
                return {
                    "blocked": True,
                    "source": self._obstacle_source or "tablet_camera",
                    "distance_cm": self._obstacle_distance_cm,
                    "left_clear": self._obstacle_left_clear,
                    "right_clear": self._obstacle_right_clear,
                }

        try:
            resp = get_fn(f"{target_base}/sensors/obstacle", timeout=0.4)
            if getattr(resp, "status_code", 500) < 400:
                data = resp.json() if hasattr(resp, "json") else {}
                if isinstance(data, dict):
                    dist = data.get("front_distance_cm")
                    blocked = bool(data.get("blocked")) or (
                        dist is not None and float(dist) < 65.0
                    )
                    with self._lock:
                        self._obstacle_blocked = blocked
                        self._obstacle_source = "bridge_sensor" if blocked else None
                        self._obstacle_distance_cm = float(dist) if dist is not None else None
                        self._obstacle_left_clear = bool(data.get("left_clear", True))
                        self._obstacle_right_clear = bool(data.get("right_clear", True))
                        self._obstacle_updated_at = time.monotonic()
                    return {
                        "blocked": blocked,
                        "source": "bridge_sensor",
                        "distance_cm": float(dist) if dist is not None else None,
                        "left_clear": bool(data.get("left_clear", True)),
                        "right_clear": bool(data.get("right_clear", True)),
                    }
        except Exception:
            pass

        return {"blocked": False, "left_clear": True, "right_clear": True}

    def _avoid_obstacle_and_rejoin(
        self,
        target_base: str,
        endpoint: str,
        post_fn: Callable[..., Any],
        get_fn: Callable[..., Any],
        initial_obstacle: Dict[str, Any],
        speed: int,
    ) -> bool:
        self._send_stop_best_effort(endpoint, post_fn)
        with self._lock:
            self._avoiding_obstacle = True
            self._avoidance_count += 1
            pre_avoid_pose = dict(self._last_pose or {"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0})

        try:
            turn_cmd = "left" if initial_obstacle.get("left_clear", True) else (
                "right" if initial_obstacle.get("right_clear", True) else None
            )
            if turn_cmd is None:
                with self._lock:
                    self._patrol_state = "ERROR"
                    self._last_error = "Obstacle detected on all sides; patrol paused for safety."
                return False

            opposite_cmd = "right" if turn_cmd == "left" else "left"
            detour_steps = [
                {"command": turn_cmd, "amount": 45, "speed": speed},
                {"command": "forward", "amount": 45, "speed": speed},
                {"command": opposite_cmd, "amount": 45, "speed": speed},
                {"command": "forward", "amount": 45, "speed": speed},
            ]

            for step in detour_steps:
                if self._stop_event.is_set():
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._patrol_state = "IDLE"
                    return False
                if not self._execute_patrol_command(endpoint, post_fn, step, step_label="detour"):
                    return False

            with self._lock:
                current_pose = dict(self._last_pose or pre_avoid_pose)
            rejoin_plan = self.motion_service.plan_return_to_pose(
                current_pose=current_pose,
                anchor_pose=pre_avoid_pose,
                speed=speed,
            )
            for cmd in rejoin_plan.get("commands", []):
                if self._stop_event.is_set():
                    self._send_stop_best_effort(endpoint, post_fn)
                    with self._lock:
                        self._patrol_state = "IDLE"
                    return False
                if not self._execute_patrol_command(endpoint, post_fn, cmd, step_label="rejoin"):
                    return False

            with self._lock:
                self._obstacle_blocked = False
            return True
        finally:
            with self._lock:
                self._avoiding_obstacle = False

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
                "obstacle": {
                    "blocked": self._obstacle_blocked,
                    "avoiding": self._avoiding_obstacle,
                    "avoidance_count": self._avoidance_count,
                    "source": self._obstacle_source,
                    "distance_cm": self._obstacle_distance_cm,
                },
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


robot_patrol_service = RobotPatrolService()
