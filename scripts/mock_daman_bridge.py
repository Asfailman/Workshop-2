"""
Mock DAMAN BridgeServer (Simulation Mode)
-----------------------------------------
Drop-in local simulator implementing the DAMAN humanoid base HTTP contract:
    POST http://<ROBOT_IP>:8088/manual/base

Run directly from the repository root:
    python scripts/mock_daman_bridge.py

Then visit http://127.0.0.1:8088/ for the live 2D pose & command log viewer,
or http://127.0.0.1:8088/docs for Swagger API docs.
"""

from __future__ import annotations

import math
import os
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

VALID_COMMANDS = ("forward", "backward", "left", "right", "stop")
LINEAR_MIN_CM = 2
LINEAR_MAX_CM = 50
TURN_MIN_DEG = 1
TURN_MAX_DEG = 90
SPEED_MIN = 1
SPEED_MAX = 600
DEFAULT_INITIAL_IDLE_SECONDS = 30.0


def get_lan_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


SIM_PORT = int(os.getenv("ROBOT_PORT", "8088"))


class ManualBaseRequest(BaseModel):
    command: str = Field(..., description="Movement command: forward, backward, left, right, stop")
    amount: int = Field(default=0, description="Distance in cm (2..50) or turn angle in degrees (1..90)")
    speed: int = Field(default=200, description="Motor speed parameter (1..600)")


class ManualGestureRequest(BaseModel):
    gesture: str = Field(..., min_length=1, description="Upper-body gesture name (e.g. hands_up, wave, stop_wave)")
    hold_seconds: float = Field(default=1.5, ge=0.0, le=10.0, description="Duration to hold the gesture")


class EStopRequest(BaseModel):
    active: bool = Field(default=True, description="True to engage E-stop, False to release")


class SimPatrolRequest(BaseModel):
    active: bool = Field(default=True, description="True to start demo patrol loop, False to stop")
    step_delay_s: float = Field(default=0.25, ge=0.05, le=2.0, description="Delay between patrol steps")


class SimSummonRequest(BaseModel):
    bearing_deg: float = Field(default=0.0, ge=-180.0, le=180.0)
    estimated_distance_cm: float = Field(default=100.0, ge=0.0, le=500.0)
    stop_distance_cm: float = Field(default=15.0, ge=5.0, le=100.0)
    speed: int = Field(default=200, ge=1, le=600)
    gesture: str = Field(default="hands_up")
    idle_timeout_s: float = Field(default=DEFAULT_INITIAL_IDLE_SECONDS, ge=1.0, le=600.0)


class SimReturnRequest(BaseModel):
    speed: int = Field(default=200, ge=1, le=600)
    resume_patrol: Optional[bool] = Field(default=None, description="Override whether to resume patrol after returning")


class SimPingActivityRequest(BaseModel):
    idle_timeout_s: Optional[float] = Field(default=None, ge=1.0, le=600.0)


class SimObstacleItem(BaseModel):
    x_m: float
    y_m: float
    radius_m: float = Field(default=0.35, ge=0.05, le=2.0)
    label: str = Field(default="obstacle")


class SimObstaclesRequest(BaseModel):
    obstacles: List[SimObstacleItem] = Field(default_factory=list)


@dataclass
class MockDamanState:
    """Thread-safe 2D kinematic state for the simulated DAMAN base.

    Coordinate convention (matches 2D map screen/SVG axes):
        - heading_deg = 0 deg points along +X
        - heading_deg = 90 deg points along +Y
        - 'right' turns clockwise (+heading_deg)
        - 'left' turns counter-clockwise (-heading_deg)
    """

    x_m: float = 0.0
    y_m: float = 0.0
    heading_deg: float = 0.0
    total_distance_m: float = 0.0
    estop_active: bool = False
    last_command: Optional[str] = None
    last_gesture: Optional[str] = None
    gesture_hold_until: float = 0.0
    patrol_active: bool = False
    target_user: Optional[Dict[str, float]] = None
    anchor_pose: Optional[Dict[str, float]] = None
    resume_patrol_after_return: bool = False
    conversation_active: bool = False
    idle_timeout_s: float = DEFAULT_INITIAL_IDLE_SECONDS
    idle_deadline: Optional[float] = None
    last_speech: Optional[str] = None
    trail: List[Dict[str, float]] = field(default_factory=lambda: [{"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}])
    obstacles: List[Dict[str, Any]] = field(default_factory=list)
    command_history: List[Dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _patrol_stop: threading.Event = field(default_factory=threading.Event, repr=False)
    _patrol_thread: Optional[threading.Thread] = field(default=None, repr=False)

    def reset(self) -> Dict[str, Any]:
        self.stop_demo_patrol()
        with self._lock:
            self.x_m = 0.0
            self.y_m = 0.0
            self.heading_deg = 0.0
            self.total_distance_m = 0.0
            self.estop_active = False
            self.last_command = None
            self.last_gesture = None
            self.gesture_hold_until = 0.0
            self.patrol_active = False
            self.target_user = None
            self.anchor_pose = None
            self.resume_patrol_after_return = False
            self.conversation_active = False
            self.idle_deadline = None
            self.obstacles = []
            self.last_speech = None
            self.trail = [{"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}]
            self.command_history = []
            return self._snapshot_locked()

    def set_estop(self, active: bool) -> Dict[str, Any]:
        if active:
            self.stop_demo_patrol()
        with self._lock:
            self.estop_active = active
            if active:
                self.last_command = "estop"
                self.command_history.append({
                    "seq": len(self.command_history) + 1,
                    "timestamp": round(time.time(), 3),
                    "command": "estop",
                    "requested_amount": 0,
                    "executed_amount": 0,
                    "executed_speed": 0,
                    "clamped": False,
                    "pose": {"x_m": round(self.x_m, 4), "y_m": round(self.y_m, 4), "heading_deg": round(self.heading_deg, 2)},
                })
            return self._snapshot_locked()

    def apply_command(self, command: str, amount: int, speed: int) -> Dict[str, Any]:
        cmd = command.strip().lower()
        if cmd not in VALID_COMMANDS:
            raise ValueError(f"Unsupported command '{command}'. Expected one of {VALID_COMMANDS}.")
        if amount < 0:
            raise ValueError("Amount must be non-negative.")
        if speed <= 0:
            raise ValueError("Speed must be greater than 0.")

        with self._lock:
            if cmd == "stop":
                self._patrol_stop.set()
                self.patrol_active = False
            if self.estop_active and cmd != "stop":
                raise RuntimeError("Emergency stop is active. Clear E-stop or reset simulator before moving.")

            executed_amount = amount
            if cmd in ("forward", "backward"):
                executed_amount = max(LINEAR_MIN_CM, min(amount, LINEAR_MAX_CM))
            elif cmd in ("left", "right"):
                executed_amount = max(TURN_MIN_DEG, min(amount, TURN_MAX_DEG))
            else:
                executed_amount = 0

            executed_speed = max(SPEED_MIN, min(speed, SPEED_MAX))
            clamped = (executed_amount != amount) or (executed_speed != speed)

            if cmd == "forward":
                dist_m = executed_amount / 100.0
                rad = math.radians(self.heading_deg)
                self.x_m += dist_m * math.cos(rad)
                self.y_m += dist_m * math.sin(rad)
                self.total_distance_m += dist_m
            elif cmd == "backward":
                dist_m = executed_amount / 100.0
                rad = math.radians(self.heading_deg)
                self.x_m -= dist_m * math.cos(rad)
                self.y_m -= dist_m * math.sin(rad)
                self.total_distance_m += dist_m
            elif cmd == "right":
                self.heading_deg = (self.heading_deg + executed_amount) % 360.0
            elif cmd == "left":
                self.heading_deg = (self.heading_deg - executed_amount) % 360.0

            self.last_command = cmd
            pose = {
                "x_m": round(self.x_m, 4),
                "y_m": round(self.y_m, 4),
                "heading_deg": round(self.heading_deg, 2),
            }
            if cmd in ("forward", "backward", "left", "right"):
                self.trail.append(dict(pose))
                if len(self.trail) > 1000:
                    self.trail = self.trail[-1000:]

            entry = {
                "seq": len(self.command_history) + 1,
                "timestamp": round(time.time(), 3),
                "command": cmd,
                "requested_amount": amount,
                "executed_amount": executed_amount,
                "executed_speed": executed_speed,
                "clamped": clamped,
                "pose": pose,
            }
            self.command_history.append(entry)
            if len(self.command_history) > 500:
                self.command_history = self.command_history[-500:]

            return {
                "status": "ok",
                "mode": "SIMULATION",
                "command": cmd,
                "requested_amount": amount,
                "executed_amount": executed_amount,
                "executed_speed": executed_speed,
                "clamped": clamped,
                "estop_active": self.estop_active,
                "pose": pose,
                "total_distance_m": round(self.total_distance_m, 4),
            }

    def apply_gesture(self, gesture: str, hold_seconds: float = 1.5) -> Dict[str, Any]:
        """Record and simulate an upper-body gesture such as `hands_up` or `wave`."""
        clean_gesture = gesture.strip().lower()
        if not clean_gesture:
            raise ValueError("Gesture name must not be empty.")
        with self._lock:
            if self.estop_active:
                raise RuntimeError("Emergency stop is active. Clear E-stop or reset simulator before gesturing.")
            self.last_gesture = clean_gesture
            self.gesture_hold_until = time.time() + max(0.5, float(hold_seconds))
            pose = {
                "x_m": round(self.x_m, 4),
                "y_m": round(self.y_m, 4),
                "heading_deg": round(self.heading_deg, 2),
            }
            self.command_history.append({
                "seq": len(self.command_history) + 1,
                "timestamp": round(time.time(), 3),
                "command": f"gesture:{clean_gesture}",
                "requested_amount": int(round(hold_seconds * 1000)),
                "executed_amount": int(round(hold_seconds * 1000)),
                "executed_speed": 0,
                "clamped": False,
                "pose": pose,
            })
            if len(self.command_history) > 500:
                self.command_history = self.command_history[-500:]
            return {
                "status": "ok",
                "mode": "SIMULATION",
                "gesture": clean_gesture,
                "hold_seconds": hold_seconds,
                "estop_active": self.estop_active,
                "pose": pose,
            }

    def stop_demo_patrol(self) -> Dict[str, Any]:
        self._patrol_stop.set()
        thread = self._patrol_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        with self._lock:
            self.patrol_active = False
            return self._snapshot_locked()

    def start_demo_patrol(self, step_delay_s: float = 0.25) -> Dict[str, Any]:
        self.stop_demo_patrol()
        with self._lock:
            if self.estop_active:
                raise RuntimeError("Emergency stop is active. Clear E-stop before starting patrol.")
            self.patrol_active = True
            self.target_user = None
            self.last_speech = None
            self._patrol_stop.clear()

        def _patrol_worker() -> None:
            loop_cmds = [
                ("forward", 45), ("forward", 45), ("right", 90),
                ("forward", 45), ("forward", 45), ("right", 90),
                ("forward", 45), ("forward", 45), ("right", 90),
                ("forward", 45), ("forward", 45), ("right", 90),
            ]
            idx = 0
            while not self._patrol_stop.is_set():
                cmd, amt = loop_cmds[idx % len(loop_cmds)]
                try:
                    if cmd == "forward":
                        sensor = self.get_obstacle_reading()
                        if sensor.get("blocked"):
                            with self._lock:
                                anchor = {"x_m": self.x_m, "y_m": self.y_m, "heading_deg": self.heading_deg}
                            turn_cmd = "left" if sensor.get("left_clear", True) else "right"
                            opp_cmd = "right" if turn_cmd == "left" else "left"
                            for d_cmd, d_amt in ((turn_cmd, 45), ("forward", 45), (opp_cmd, 45), ("forward", 45)):
                                if self._patrol_stop.is_set():
                                    return
                                self.apply_command(d_cmd, d_amt, 200)
                                if self._patrol_stop.wait(step_delay_s):
                                    return
                            # Return toward recorded path heading & lateral offset
                            with self._lock:
                                dx = anchor["x_m"] - self.x_m
                                dy = anchor["y_m"] - self.y_m
                                cur_h = self.heading_deg
                                target_h = anchor["heading_deg"]
                            # Steer back toward path line, then align to recorded heading
                            perp_turn = "right" if turn_cmd == "left" else "left"
                            self.apply_command(perp_turn, 30, 200)
                            self.apply_command("forward", 20, 200)
                            delta = ((target_h - self.heading_deg + 180.0) % 360.0) - 180.0
                            self._turn_by_delta(delta, 200)
                    self.apply_command(cmd, amt, 200)
                except Exception:
                    break
                idx += 1
                if self._patrol_stop.wait(step_delay_s):
                    break
            with self._lock:
                self.patrol_active = False

        self._patrol_thread = threading.Thread(target=_patrol_worker, daemon=True)
        self._patrol_thread.start()
        return self.snapshot()

    def summon_to_user(
        self,
        bearing_deg: float = 0.0,
        estimated_distance_cm: float = 100.0,
        stop_distance_cm: float = 15.0,
        speed: int = 200,
        gesture: str = "hands_up",
        idle_timeout_s: float = DEFAULT_INITIAL_IDLE_SECONDS,
    ) -> Dict[str, Any]:
        with self._lock:
            was_patrolling = self.patrol_active
        self.stop_demo_patrol()
        with self._lock:
            if self.estop_active:
                raise RuntimeError("Emergency stop is active. Clear E-stop before summoning.")
            self.anchor_pose = {
                "x_m": round(self.x_m, 4),
                "y_m": round(self.y_m, 4),
                "heading_deg": round(self.heading_deg, 2),
            }
            self.resume_patrol_after_return = was_patrolling
            self.idle_timeout_s = max(1.0, float(idle_timeout_s))
            user_heading_rad = math.radians(self.heading_deg + bearing_deg)
            dist_m = max(0.0, estimated_distance_cm) / 100.0
            self.target_user = {
                "x_m": round(self.x_m + dist_m * math.cos(user_heading_rad), 4),
                "y_m": round(self.y_m + dist_m * math.sin(user_heading_rad), 4),
                "stop_distance_m": round(max(0.05, stop_distance_cm / 100.0), 4),
            }

        # Turn toward user and approach in closed-loop steps with obstacle avoidance
        self._turn_by_delta(bearing_deg, speed)
        with self._lock:
            target_x = float(self.target_user["x_m"])
            target_y = float(self.target_user["y_m"])
            stop_m = float(self.target_user["stop_distance_m"])
        self._move_toward_target_avoiding_obstacles(
            target_x=target_x,
            target_y=target_y,
            stop_distance_m=stop_m,
            speed=speed,
        )

        self.apply_command("stop", 0, speed)
        self.apply_gesture(gesture, hold_seconds=2.5)
        with self._lock:
            self.last_speech = "How can I help you?"
            self.conversation_active = True
            self.idle_deadline = time.time() + self.idle_timeout_s
            return self._snapshot_locked()

    def ping_conversation_activity(self, idle_timeout_s: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            if idle_timeout_s is not None:
                self.idle_timeout_s = max(1.0, float(idle_timeout_s))
            if self.conversation_active:
                self.idle_deadline = time.time() + self.idle_timeout_s
            return self._snapshot_locked()

    def _turn_by_delta(self, delta_deg: float, speed: int) -> None:
        rounded = int(round((delta_deg + 180.0) % 360.0 - 180.0))
        if abs(rounded) < TURN_MIN_DEG:
            return
        cmd = "right" if rounded > 0 else "left"
        rem = abs(rounded)
        while rem > 0:
            step = min(TURN_MAX_DEG, rem)
            self.apply_command(cmd, step, speed)
            rem -= step

    def _move_toward_target_avoiding_obstacles(
        self,
        target_x: float,
        target_y: float,
        stop_distance_m: float,
        speed: int,
        max_steps: int = 40,
    ) -> None:
        avoidance_streak = 0
        for _ in range(max_steps):
            with self._lock:
                if self.estop_active:
                    return
                cur_x, cur_y, cur_heading = self.x_m, self.y_m, self.heading_deg
            dx = target_x - cur_x
            dy = target_y - cur_y
            dist_m = math.hypot(dx, dy)
            remaining_m = dist_m - max(0.0, stop_distance_m)
            if remaining_m < (LINEAR_MIN_CM / 100.0):
                return

            target_heading = math.degrees(math.atan2(dy, dx))
            self._turn_by_delta(target_heading - cur_heading, speed)

            obs = self.get_obstacle_reading()
            if obs.get("blocked"):
                if avoidance_streak >= 6:
                    return
                turn_cmd = "left" if obs.get("left_clear", True) else ("right" if obs.get("right_clear", True) else None)
                if turn_cmd is None:
                    return
                self.apply_command(turn_cmd, 55, speed)
                self.apply_command("forward", 45, speed)
                avoidance_streak += 1
                continue

            avoidance_streak = 0
            step_cm = min(LINEAR_MAX_CM, max(LINEAR_MIN_CM, int(round(remaining_m * 100.0))))
            self.apply_command("forward", step_cm, speed)

    def return_to_anchor_and_resume(
        self,
        speed: int = 200,
        resume_patrol: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if self.estop_active:
                raise RuntimeError("Emergency stop is active. Clear E-stop before returning.")
            anchor = dict(self.anchor_pose) if self.anchor_pose else None
            should_resume = self.resume_patrol_after_return if resume_patrol is None else bool(resume_patrol)

        if anchor is not None:
            self._move_toward_target_avoiding_obstacles(
                target_x=float(anchor["x_m"]),
                target_y=float(anchor["y_m"]),
                stop_distance_m=0.0,
                speed=speed,
            )
            with self._lock:
                cur_heading = self.heading_deg
            self._turn_by_delta(float(anchor["heading_deg"]) - cur_heading, speed)
            self.apply_command("stop", 0, speed)

        with self._lock:
            self.target_user = None
            self.anchor_pose = None
            self.conversation_active = False
            self.idle_deadline = None
            self.obstacles = []
            self.last_speech = None
            self.resume_patrol_after_return = False

        if should_resume:
            return self.start_demo_patrol()
        return self.snapshot()

    def get_obstacle_reading(self) -> Dict[str, Any]:
        with self._lock:
            return self._compute_obstacle_sensor_locked()

    def _compute_obstacle_sensor_locked(self) -> Dict[str, Any]:
        rx, ry, rhead = self.x_m, self.y_m, self.heading_deg
        front_min_cm: Optional[float] = None
        left_clear = True
        right_clear = True
        for obs in self.obstacles:
            dx = float(obs["x_m"]) - rx
            dy = float(obs["y_m"]) - ry
            dist_m = max(0.0, math.hypot(dx, dy) - float(obs.get("radius_m", 0.35)))
            angle_deg = math.degrees(math.atan2(dy, dx))
            rel_deg = ((angle_deg - rhead + 180.0) % 360.0) - 180.0
            if abs(rel_deg) <= 35.0:
                dist_cm = round(dist_m * 100.0, 1)
                if front_min_cm is None or dist_cm < front_min_cm:
                    front_min_cm = dist_cm
            elif -110.0 <= rel_deg < -35.0 and dist_m < 0.75:
                left_clear = False
            elif 35.0 < rel_deg <= 110.0 and dist_m < 0.75:
                right_clear = False

        blocked = front_min_cm is not None and front_min_cm < 65.0
        return {
            "blocked": blocked,
            "front_distance_cm": front_min_cm,
            "left_clear": left_clear,
            "right_clear": right_clear,
            "sensor": "sim_lidar_270",
        }

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> Dict[str, Any]:
        active_gesture = (
            self.last_gesture
            if self.last_gesture and time.time() <= self.gesture_hold_until
            else None
        )
        idle_remaining_s = (
            max(0.0, round(self.idle_deadline - time.time(), 1))
            if self.conversation_active and self.idle_deadline is not None
            else None
        )
        return {
            "mode": "SIMULATION",
            "lan_bridge_url": f"http://{get_lan_ip()}:{SIM_PORT}",
            "estop_active": self.estop_active,
            "patrol_active": self.patrol_active,
            "conversation_active": self.conversation_active,
            "idle_remaining_s": idle_remaining_s,
            "last_command": self.last_command,
            "last_gesture": self.last_gesture,
            "active_gesture": active_gesture,
            "target_user": self.target_user,
            "anchor_pose": self.anchor_pose,
            "last_speech": self.last_speech,
            "pose": {
                "x_m": round(self.x_m, 4),
                "y_m": round(self.y_m, 4),
                "heading_deg": round(self.heading_deg, 2),
            },
            "total_distance_m": round(self.total_distance_m, 4),
            "command_count": len(self.command_history),
            "obstacles": list(self.obstacles),
            "obstacle_sensor": self._compute_obstacle_sensor_locked(),
            "trail": list(self.trail),
            "command_history": list(self.command_history[-100:]),
        }


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DAMAN Robot Simulator & Gesture Lab (:8088)</title>
  <style>
    :root {
      --bg: #0b1120;
      --card: #111827;
      --border: #1f2937;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      margin: 0;
      padding: 16px;
    }
    .topbar {
      max-width: 1440px;
      margin: 0 auto 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    .topbar h1 { margin: 0; font-size: 20px; color: var(--accent); }
    .topbar .sub { font-size: 13px; color: var(--muted); }
    .badges { display: flex; gap: 8px; flex-wrap: wrap; }
    .badge {
      padding: 5px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      background: #1e293b;
      border: 1px solid #334155;
    }
    .badge.ok { background: rgba(34,197,94,0.16); color: #4ade80; border-color: rgba(34,197,94,0.4); }
    .badge.warn { background: rgba(245,158,11,0.16); color: #fbbf24; border-color: rgba(245,158,11,0.4); }
    .badge.danger { background: rgba(239,68,68,0.18); color: #f87171; border-color: rgba(239,68,68,0.45); }
    .grid {
      max-width: 1440px;
      margin: 0 auto;
      display: grid;
      grid-template-columns: 1.25fr 1fr 1fr;
      gap: 16px;
    }
    @media (max-width: 1120px) { .grid { grid-template-columns: 1fr; } }
    .card {
      background: var(--card);
      border-radius: 14px;
      padding: 16px;
      border: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    h2 { margin: 0; font-size: 16px; color: #f8fafc; }
    .canvas-box { position: relative; width: 100%; }
    canvas#simCanvas {
      width: 100%;
      height: 390px;
      background: #020617;
      border-radius: 10px;
      border: 1px solid #334155;
      display: block;
    }
    .cam-wrap {
      position: relative;
      width: 100%;
      aspect-ratio: 4 / 3;
      background: #020617;
      border-radius: 10px;
      border: 1px solid #334155;
      overflow: hidden;
    }
    video#camVideo, canvas#camOverlay {
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      object-fit: cover;
      transform: scaleX(-1);
    }
    .cam-status {
      padding: 10px 12px;
      border-radius: 10px;
      font-weight: 700;
      font-size: 14px;
      background: #0f172a;
      border: 1px solid #334155;
    }
    .cam-status.detected {
      background: rgba(34,197,94,0.18);
      border-color: #22c55e;
      color: #4ade80;
    }
    .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
    .dpad {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 6px;
      max-width: 280px;
    }
    button {
      background: #0284c7;
      color: #fff;
      border: none;
      border-radius: 8px;
      padding: 9px 12px;
      cursor: pointer;
      font-weight: 600;
      font-size: 13px;
    }
    button:hover { filter: brightness(1.1); }
    button.danger { background: #dc2626; }
    button.warn { background: #d97706; }
    button.ok { background: #16a34a; }
    button.secondary { background: #334155; }
    .kpis {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 8px;
    }
    .kpi {
      background: #0f172a;
      border: 1px solid #1e293b;
      border-radius: 10px;
      padding: 10px;
    }
    .kpi .label { font-size: 11px; color: var(--muted); text-transform: uppercase; }
    .kpi .val { font-size: 15px; font-weight: 700; margin-top: 2px; }
    .chat-box {
      background: #020617;
      border: 1px solid #334155;
      border-radius: 10px;
      padding: 10px;
      height: 170px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 8px;
      font-size: 13px;
    }
    .msg { padding: 8px 10px; border-radius: 8px; max-width: 90%; line-height: 1.35; }
    .msg.bot { background: #1e293b; align-self: flex-start; border: 1px solid #334155; }
    .msg.user { background: #0369a1; align-self: flex-end; }
    input[type="text"] {
      flex: 1;
      background: #0f172a;
      border: 1px solid #334155;
      color: #fff;
      border-radius: 8px;
      padding: 8px 10px;
      font-size: 13px;
    }
    pre {
      background: #020617;
      padding: 10px;
      border-radius: 10px;
      border: 1px solid #1e293b;
      height: 165px;
      overflow-y: auto;
      font-size: 11.5px;
      margin: 0;
    }
    label.chk { font-size: 13px; display: flex; align-items: center; gap: 6px; cursor: pointer; }
  </style>
</head>
<body>
  <div class="topbar">
    <div>
      <h1>DAMAN Robot Simulator & Gesture Lab</h1>
      <div class="sub">BridgeServer LAN URL: <strong id="lanUrlText" style="color:#38bdf8;">http://127.0.0.1:8088</strong> (put this in Admin App URL / gradle.properties) | Latest: <strong id="latestActionText" style="color:#4ade80;">Waiting for commands...</strong></div>
    </div>
    <div class="badges">
      <span class="badge ok" id="badgeMode">SIMULATION</span>
      <span class="badge" id="badgePatrol">Patrol: IDLE</span>
      <span class="badge" id="badgeGesture">Gesture: NONE</span>
      <span class="badge" id="badgeEstop">E-Stop: OFF</span>
    </div>
  </div>

  <div class="grid">
    <!-- Left: 2D Robot Arena & Controls -->
    <div class="card">
      <h2>1. 2D Robot Arena (Top-Down View)</h2>
      <div class="canvas-box">
        <canvas id="simCanvas" width="580" height="390"></canvas>
      </div>

      <div class="row" style="justify-content: space-between;">
        <div class="dpad">
          <div></div>
          <button onclick="sendMove('forward', 30)">▲ Fwd 30cm</button>
          <div></div>
          <button onclick="sendMove('left', 45)">◄ Left 45°</button>
          <button class="secondary" onclick="sendMove('stop', 0)">■ Stop</button>
          <button onclick="sendMove('right', 45)">Right 45° ►</button>
          <div></div>
          <button onclick="sendMove('backward', 20)">▼ Back 20cm</button>
          <div></div>
        </div>

        <div style="flex:1; min-width:210px; display:flex; flex-direction:column; gap:8px;">
          <label style="font-size:12px; color:#94a3b8;">
            Speed: <strong id="speedVal">200</strong>
            <input id="speedSlider" type="range" min="50" max="600" step="25" value="200" style="width:100%;" oninput="document.getElementById('speedVal').textContent=this.value" />
          </label>
          <div class="row">
            <button class="ok" id="btnPatrol" onclick="togglePatrol()">▶ Start Patrol</button>
            <button onclick="sendGesture('hands_up')">🙌 Hands Up</button>
            <button class="secondary" onclick="sendGesture('wave')">👋 Wave</button>
          </div>
          <div class="row">
            <button class="danger" onclick="toggleEstop()">🛑 E-Stop</button>
            <button class="secondary" onclick="resetSim()">↺ Reset</button>
          </div>
          <div class="row">
            <button class="warn" onclick="addObstacleAhead()">🚧 Obstacle Ahead</button>
            <button class="secondary" onclick="clearObstacles()">🧹 Clear Obstacles</button>
            <span id="badgeObstacle" class="badge">LiDAR: CLEAR</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Center: Live Camera Gesture Checker -->
    <div class="card">
      <h2>2. Camera Hand-Up Gesture Checker</h2>
      <div class="cam-wrap">
        <video id="camVideo" autoplay playsinline muted></video>
        <canvas id="camOverlay"></canvas>
      </div>
      <div class="cam-status" id="camStatus">Camera OFF — click "Start Camera" to test your hand gesture.</div>
      <div class="row">
        <button id="btnCam" onclick="toggleCamera()">📷 Start Camera</button>
        <button class="warn" onclick="simulateUserSummon()">⚡ Simulate Hands Up</button>
      </div>
      <label class="chk">
        <input type="checkbox" id="chkAutoSummon" checked />
        Auto-summon robot to 15 cm + open chatbot when Hands Up is detected
      </label>
      <div style="font-size:12px; color:#94a3b8;">
        Show an <strong>Open Palm 🖐️</strong> (5 fingers spread open or waving). Closed fists, thumbs-up, and other gestures are ignored.
      </div>
    </div>

    <!-- Right: Telemetry, Speech & Chatbot -->
    <div class="card">
      <h2>3. Telemetry, Speech & Chatbot</h2>
      <div class="kpis">
        <div class="kpi"><div class="label">Pose (x, y, heading)</div><div class="val" id="kpiPose">0.00m, 0.00m, 0.0°</div></div>
        <div class="kpi"><div class="label">Total Distance</div><div class="val" id="kpiDist">0.00 m (0 cmds)</div></div>
        <div class="kpi"><div class="label">Robot Gesture</div><div class="val" id="kpiGesture">None</div></div>
        <div class="kpi"><div class="label">Last Speech</div><div class="val" id="kpiSpeech">Idle</div></div>
      </div>

      <h2 style="font-size:14px;">Chatbot Preview (:8000)</h2>
      <div class="chat-box" id="chatBox">
        <div class="msg bot">🤖 Raise your hand in front of the camera (or click "Simulate Hands Up") to summon me!</div>
      </div>
      <div class="row">
        <input id="chatInput" type="text" placeholder="Ask about FTMK / FAIX labs..." onkeydown="if(event.key==='Enter') sendChat()" />
        <button onclick="sendChat()">Send</button>
        <button class="ok" onclick="returnToPath()">✅ Done / Return</button>
      </div>

      <h2 style="font-size:14px;">Command Log</h2>
      <pre id="historyLog">Waiting for commands...</pre>
    </div>
  </div>

  <script type="module">
    let estop = false;
    let patrolActive = false;
    let wasConversing = false;
    let hasAnsweredInChat = false;
    let lastPingAtMs = 0;

    function pingIdleActivity(force = false) {
      if (!wasConversing) return;
      const now = Date.now();
      if (!force && now - lastPingAtMs < 1200) return;
      lastPingAtMs = now;
      fetch('/sim/ping_activity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ idle_timeout_s: 30 })
      }).catch(() => {});
    }
    let lastSpokenText = null;
    let camStream = null;
    let gestureRecognizer = null;
    let camRunning = false;
    let consecutiveHandsUp = 0;
    let summonCooldownUntil = 0;

    function getSpeed() {
      return parseInt(document.getElementById('speedSlider').value, 10) || 200;
    }

    window.sendMove = async function(command, amount) {
      await fetch('/manual/base', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command, amount, speed: getSpeed() })
      });
      refresh();
    };

    window.sendGesture = async function(gesture) {
      await fetch('/manual/gesture', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ gesture, hold_seconds: 2.5 })
      });
      refresh();
    };

    window.togglePatrol = async function() {
      await fetch('/sim/patrol', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active: !patrolActive, step_delay_s: 0.28 })
      });
      refresh();
    };

    window.simulateUserSummon = async function(bearingDeg = 20, estDistCm = 115) {
      const res = await fetch('/sim/summon', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          bearing_deg: bearingDeg,
          estimated_distance_cm: estDistCm,
          stop_distance_cm: 15,
          speed: getSpeed(),
          gesture: 'hands_up'
        })
      });
      if (res.ok) {
        onRobotGreeted('How can I help you?');
      }
      refresh();
    };

    window.resetSim = async function() {
      lastSpokenText = null;
      await fetch('/sim/reset', { method: 'POST' });
      refresh();
    };

    window.toggleEstop = async function() {
      await fetch('/sim/estop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active: !estop })
      });
      refresh();
    };

    function appendChat(text, who) {
      const box = document.getElementById('chatBox');
      const div = document.createElement('div');
      div.className = 'msg ' + who;
      div.textContent = text;
      box.appendChild(div);
      box.scrollTop = box.scrollHeight;
    }

    function onRobotGreeted(text) {
      if (lastSpokenText === text) return;
      lastSpokenText = text;
      appendChat('🤖 ' + text, 'bot');
      document.getElementById('chatInput').focus();
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
      }
    }

    window.sendChat = async function() {
      const input = document.getElementById('chatInput');
      const msg = input.value.trim();
      if (!msg) return;
      input.value = '';
      appendChat(msg, 'user');

      if (/\\b(thank\\s*you|thanks|thank\\s*u|thx|tq|terima\\s*kasih)\\b/i.test(msg)) {
        await returnToPath(true);
        return;
      }

      pingIdleActivity(true);
      try {
        const res = await fetch('http://127.0.0.1:8000/api/v1/assistant/query', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: 'daman_sim', message: msg, current_location_id: 'MAIN_ENTRANCE' })
        });
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const data = await res.json();
        appendChat('🤖 ' + (data.reply || 'No reply'), 'bot');
        hasAnsweredInChat = true;
        pingIdleActivity(true);
      } catch (e) {
        appendChat('⚠️ Backend (:8000) unreachable — start FastAPI with `python scripts/run_backend.py`.', 'bot');
      }
    };

    window.returnToPath = async function(fromThankYou = false) {
      lastSpokenText = null;
      wasConversing = false;
      hasAnsweredInChat = false;
      const closing = fromThankYou
        ? "🤖 You're most welcome! Happy to help anytime. Thank you and have a great day at FAIX! ✨"
        : "🤖 Thank you for chatting with me! Returning to my patrol path now. ✨";
      const spoken = fromThankYou
        ? "You're welcome! Thank you and have a great day!"
        : "Thank you! Returning to patrol path.";
      appendChat(closing, 'bot');
      if ('speechSynthesis' in window) {
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(spoken));
      }
      await fetch('/sim/return', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speed: getSpeed() })
      });
      refresh();
    };

    // Reset idle countdown whenever user types, clicks, or touches in the simulator
    document.getElementById('chatInput').addEventListener('input', () => pingIdleActivity(false));
    document.addEventListener('pointerdown', () => pingIdleActivity(false));
    document.addEventListener('keydown', () => pingIdleActivity(false));

    // Keyboard teleop (WASD / Arrow keys)
    document.addEventListener('keydown', (e) => {
      if (document.activeElement && document.activeElement.tagName === 'INPUT') return;
      const k = e.key.toLowerCase();
      if (k === 'w' || k === 'arrowup') sendMove('forward', 25);
      else if (k === 's' || k === 'arrowdown') sendMove('backward', 20);
      else if (k === 'a' || k === 'arrowleft') sendMove('left', 30);
      else if (k === 'd' || k === 'arrowright') sendMove('right', 30);
      else if (k === ' ') sendMove('stop', 0);
    });

    // Live Webcam Gesture Checker (MediaPipe GestureRecognizer: Open_Palm / Wave only)
    async function initGestureRecognizer() {
      if (gestureRecognizer) return gestureRecognizer;
      const vision = await import('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs');
      const fileset = await vision.FilesetResolver.forVisionTasks(
        'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm'
      );
      gestureRecognizer = await vision.GestureRecognizer.createFromOptions(fileset, {
        baseOptions: {
          modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task',
          delegate: 'GPU'
        },
        runningMode: 'VIDEO',
        numHands: 2
      });
      return gestureRecognizer;
    }

    function isOpenPalmUpright(lm) {
      if (!lm || lm.length < 21) return false;
      // Palm upright: middle MCP (9) above wrist (0)
      if (lm[9].y >= lm[0].y) return false;
      // All 4 main fingers extended: tip (8,12,16,20) above PIP joint (6,10,14,18)
      const fingersOpen =
        lm[8].y < lm[6].y &&
        lm[12].y < lm[10].y &&
        lm[16].y < lm[14].y &&
        lm[20].y < lm[18].y;
      // Thumb spread away from palm center
      const palmWidth = Math.max(0.03, Math.hypot(lm[5].x - lm[17].x, lm[5].y - lm[17].y));
      const thumbOpen = Math.hypot(lm[4].x - lm[9].x, lm[4].y - lm[9].y) > palmWidth * 0.55;
      return fingersOpen && thumbOpen;
    }

    window.toggleCamera = async function() {
      const btn = document.getElementById('btnCam');
      const statusEl = document.getElementById('camStatus');
      const video = document.getElementById('camVideo');
      const overlay = document.getElementById('camOverlay');

      if (camRunning) {
        camRunning = false;
        if (camStream) camStream.getTracks().forEach(t => t.stop());
        camStream = null;
        video.srcObject = null;
        overlay.getContext('2d').clearRect(0, 0, overlay.width, overlay.height);
        btn.textContent = '📷 Start Camera';
        statusEl.className = 'cam-status';
        statusEl.textContent = 'Camera OFF';
        return;
      }

      try {
        statusEl.textContent = 'Starting webcam & loading Open-Palm recognizer...';
        camStream = await navigator.mediaDevices.getUserMedia({ video: { width: 480, height: 360, facingMode: 'user' } });
        video.srcObject = camStream;
        await video.play();
        overlay.width = video.videoWidth || 480;
        overlay.height = video.videoHeight || 360;
        await initGestureRecognizer();
        camRunning = true;
        btn.textContent = '⏹ Stop Camera';
        statusEl.textContent = 'WATCHING — Show Open Palm 🖐️ (5 fingers open / wave)';
        requestAnimationFrame(cameraLoop);
      } catch (err) {
        statusEl.className = 'cam-status';
        statusEl.textContent = 'Camera/Detector unavailable: ' + err.message + ' (Use "Simulate Hands Up" button).';
      }
    };

    function cameraLoop() {
      if (!camRunning || !gestureRecognizer) return;
      const video = document.getElementById('camVideo');
      const overlay = document.getElementById('camOverlay');
      const ctx = overlay.getContext('2d');
      const statusEl = document.getElementById('camStatus');

      if (video.readyState >= 2) {
        const result = gestureRecognizer.recognizeForVideo(video, performance.now());
        ctx.clearRect(0, 0, overlay.width, overlay.height);

        let matchedPalm = null;
        let ignoredGesture = null;

        if (result.landmarks && result.landmarks.length > 0) {
          for (let i = 0; i < result.landmarks.length; i++) {
            const lm = result.landmarks[i];
            const topGesture = result.gestures && result.gestures[i] && result.gestures[i][0];
            const gName = topGesture ? topGesture.categoryName : 'None';
            const gScore = topGesture ? topGesture.score : 0;
            const isAccepted = (gName === 'Open_Palm' && gScore >= 0.60 && isOpenPalmUpright(lm));

            // Draw 21 hand landmarks (green if accepted Open_Palm, amber if ignored)
            ctx.fillStyle = isAccepted ? '#22c55e' : '#f59e0b';
            for (const pt of lm) {
              ctx.beginPath();
              ctx.arc(pt.x * overlay.width, pt.y * overlay.height, 4.5, 0, Math.PI * 2);
              ctx.fill();
            }

            if (isAccepted && !matchedPalm) {
              matchedPalm = { lm, score: gScore };
            } else if (!isAccepted && gName && gName !== 'None') {
              ignoredGesture = `${gName} (${(gScore * 100).toFixed(0)}%)`;
            }
          }
        }

        if (matchedPalm) {
          consecutiveHandsUp += 1;
          const lm = matchedPalm.lm;
          const palmCenterX = lm[9].x;
          const bearingDeg = ((0.5 - palmCenterX) * 60);
          const handSpan = Math.max(0.04, Math.hypot(lm[0].x - lm[12].x, lm[0].y - lm[12].y));
          const estDistCm = Math.min(350, Math.max(20, (0.28 / handSpan) * 100));

          statusEl.className = 'cam-status detected';
          statusEl.textContent = `OPEN PALM / WAVE DETECTED 🖐️✅ (bearing ${bearingDeg.toFixed(0)}°, ~${estDistCm.toFixed(0)} cm)`;

          if (consecutiveHandsUp >= 4 && document.getElementById('chkAutoSummon').checked && Date.now() > summonCooldownUntil) {
            summonCooldownUntil = Date.now() + 5000;
            consecutiveHandsUp = 0;
            simulateUserSummon(bearingDeg, estDistCm);
          }
        } else {
          consecutiveHandsUp = 0;
          statusEl.className = 'cam-status';
          statusEl.textContent = ignoredGesture
            ? `IGNORED: ${ignoredGesture} — Show Open Palm 🖐️ only`
            : 'WATCHING — Show Open Palm 🖐️ (5 fingers open / wave)';
        }
      }
      requestAnimationFrame(cameraLoop);
    }

    function drawTrail(state) {
      const c = document.getElementById('simCanvas');
      const ctx = c.getContext('2d');
      ctx.clearRect(0, 0, c.width, c.height);
      const trail = state.trail || [{ x_m: 0, y_m: 0, heading_deg: 0 }];
      let minX = -2, maxX = 2, minY = -2, maxY = 2;
      for (const p of trail) {
        minX = Math.min(minX, p.x_m - 0.8); maxX = Math.max(maxX, p.x_m + 0.8);
        minY = Math.min(minY, p.y_m - 0.8); maxY = Math.max(maxY, p.y_m + 0.8);
      }
      if (state.target_user) {
        minX = Math.min(minX, state.target_user.x_m - 0.8); maxX = Math.max(maxX, state.target_user.x_m + 0.8);
        minY = Math.min(minY, state.target_user.y_m - 0.8); maxY = Math.max(maxY, state.target_user.y_m + 0.8);
      }
      const span = Math.max(maxX - minX, maxY - minY, 3.5);
      const scale = (Math.min(c.width, c.height) - 50) / span;
      const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
      const toPx = (x, y) => [c.width / 2 + (x - cx) * scale, c.height / 2 + (y - cy) * scale];

      ctx.strokeStyle = '#1e293b';
      ctx.lineWidth = 1;
      for (let gx = Math.floor(minX); gx <= Math.ceil(maxX); gx++) {
        const [px] = toPx(gx, 0);
        ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, c.height); ctx.stroke();
      }
      for (let gy = Math.floor(minY); gy <= Math.ceil(maxY); gy++) {
        const [, py] = toPx(0, gy);
        ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(c.width, py); ctx.stroke();
      }

      // Path trail
      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 3;
      ctx.beginPath();
      trail.forEach((p, idx) => {
        const [px, py] = toPx(p.x_m, p.y_m);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      });
      ctx.stroke();

      // Path anchor pose (where robot left patrol)
      if (state.anchor_pose) {
        const [ax, ay] = toPx(state.anchor_pose.x_m, state.anchor_pose.y_m);
        ctx.strokeStyle = '#a855f7';
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(ax, ay, 9, 0, Math.PI * 2); ctx.stroke();
        ctx.fillStyle = '#d8b4fe';
        ctx.font = 'bold 11px sans-serif';
        ctx.fillText('📍 PATH ANCHOR', ax + 12, ay + 4);
      }

      // Virtual user & 15cm stop ring
      if (state.target_user) {
        const [ux, uy] = toPx(state.target_user.x_m, state.target_user.y_m);
        const stopPx = (state.target_user.stop_distance_m || 0.15) * scale;
        ctx.strokeStyle = 'rgba(245,158,11,0.75)';
        ctx.setLineDash([4, 4]);
        ctx.beginPath(); ctx.arc(ux, uy, Math.max(10, stopPx), 0, Math.PI * 2); ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = '#f59e0b';
        ctx.beginPath(); ctx.arc(ux, uy, 8, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#fde68a';
        ctx.font = 'bold 11px sans-serif';
        ctx.fillText('USER (15cm zone)', ux + 12, uy - 6);
      }

      // Virtual obstacles
      for (const obs of (state.obstacles || [])) {
        const [ox, oy] = toPx(obs.x_m, obs.y_m);
        const rPx = Math.max(8, (obs.radius_m || 0.35) * scale);
        ctx.fillStyle = 'rgba(239,68,68,0.28)';
        ctx.strokeStyle = '#ef4444';
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(ox, oy, rPx, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#fca5a5';
        ctx.font = 'bold 11px sans-serif';
        ctx.fillText('🚧 ' + (obs.label || 'obstacle'), ox + rPx + 4, oy + 4);
      }

      // Robot avatar + 270-deg LiDAR arc + raised arms when hands_up
      const [rx, ry] = toPx(state.pose.x_m, state.pose.y_m);
      const rad = state.pose.heading_deg * Math.PI / 180;
      const lidarR = Math.max(18, 0.65 * scale);
      ctx.strokeStyle = (state.obstacle_sensor && state.obstacle_sensor.blocked)
        ? 'rgba(239,68,68,0.55)'
        : 'rgba(56,189,248,0.28)';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(rx, ry, lidarR, rad - (135 * Math.PI / 180), rad + (135 * Math.PI / 180));
      ctx.stroke();
      const handsUp = state.active_gesture === 'hands_up';
      if (handsUp) {
        ctx.strokeStyle = '#4ade80';
        ctx.lineWidth = 4;
        ctx.beginPath();
        ctx.moveTo(rx - 10, ry - 4); ctx.lineTo(rx - 16, ry - 20);
        ctx.moveTo(rx + 10, ry - 4); ctx.lineTo(rx + 16, ry - 20);
        ctx.stroke();
      }
      ctx.fillStyle = state.estop_active ? '#ef4444' : (handsUp ? '#4ade80' : '#22c55e');
      ctx.beginPath(); ctx.arc(rx, ry, 10, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#f8fafc';
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.moveTo(rx, ry);
      ctx.lineTo(rx + Math.cos(rad) * 22, ry + Math.sin(rad) * 22);
      ctx.stroke();
      if (handsUp) {
        ctx.fillStyle = '#4ade80';
        ctx.font = 'bold 12px sans-serif';
        ctx.fillText('🙌 HANDS UP!', rx - 34, ry - 26);
      }
    }

    let latestSimState = null;

    async function addObstacleAhead() {
      const s = latestSimState || await (await fetch('/sim/state')).json();
      const rad = (s.pose.heading_deg || 0) * Math.PI / 180;
      const obs = (s.obstacles || []).concat([{
        x_m: +(s.pose.x_m + Math.cos(rad) * 0.7).toFixed(2),
        y_m: +(s.pose.y_m + Math.sin(rad) * 0.7).toFixed(2),
        radius_m: 0.30,
        label: 'human/table'
      }]);
      await fetch('/sim/obstacles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ obstacles: obs })
      });
      refresh();
    }

    async function clearObstacles() {
      await fetch('/sim/obstacles', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ obstacles: [] })
      });
      refresh();
    }

    async function refresh() {
      const res = await fetch('/sim/state');
      const s = await res.json();
      latestSimState = s;
      if (s.lan_bridge_url) {
        const lanEl = document.getElementById('lanUrlText');
        if (lanEl) lanEl.textContent = s.lan_bridge_url;
      }
      const actionEl = document.getElementById('latestActionText');
      if (actionEl) {
        if (s.estop_active) {
          actionEl.textContent = 'E-STOP ACTIVE (motion blocked)';
          actionEl.style.color = '#f87171';
        } else if (s.obstacle_sensor && s.obstacle_sensor.blocked) {
          actionEl.textContent = 'Obstacle in front (' + s.obstacle_sensor.front_distance_cm + ' cm) -> avoiding';
          actionEl.style.color = '#fbbf24';
        } else if (s.last_command) {
          actionEl.textContent = 'Last command: ' + s.last_command + ' (pose x=' + s.pose.x_m + 'm, y=' + s.pose.y_m + 'm, ' + s.pose.heading_deg + '°)';
          actionEl.style.color = '#4ade80';
        }
      }
      const obsBadge = document.getElementById('badgeObstacle');
      if (obsBadge && s.obstacle_sensor) {
        if (s.obstacle_sensor.blocked) {
          obsBadge.textContent = 'LiDAR: BLOCKED (' + s.obstacle_sensor.front_distance_cm + ' cm)';
          obsBadge.className = 'badge danger';
        } else {
          obsBadge.textContent = 'LiDAR: CLEAR';
          obsBadge.className = 'badge ok';
        }
      }
      estop = s.estop_active;
      patrolActive = !!s.patrol_active;

      document.getElementById('btnPatrol').textContent = patrolActive ? '⏹ Stop Patrol' : '▶ Start Patrol';
      document.getElementById('btnPatrol').className = patrolActive ? 'warn' : 'ok';

      document.getElementById('badgePatrol').textContent = patrolActive ? 'Patrol: RUNNING' : 'Patrol: IDLE';
      document.getElementById('badgePatrol').className = 'badge ' + (patrolActive ? 'warn' : '');

      const idleBadge = document.getElementById('badgeIdle');
      if (s.conversation_active) {
        wasConversing = true;
      } else {
        if (wasConversing) {
          wasConversing = false;
          hasAnsweredInChat = false;
          appendChat('🤖 Thank you for chatting with me! Returning to my patrol path now. ✨', 'bot');
          if ('speechSynthesis' in window) {
            window.speechSynthesis.cancel();
            window.speechSynthesis.speak(new SpeechSynthesisUtterance('Thank you! Returning to patrol path.'));
          }
        }
        lastSpokenText = null;
      }

      const gLabel = s.active_gesture || s.last_gesture || 'NONE';
      document.getElementById('badgeGesture').textContent = 'Gesture: ' + gLabel.toUpperCase();
      document.getElementById('badgeGesture').className = 'badge ' + (s.active_gesture ? 'ok' : '');

      document.getElementById('badgeEstop').textContent = estop ? 'E-Stop: ACTIVE' : 'E-Stop: OFF';
      document.getElementById('badgeEstop').className = 'badge ' + (estop ? 'danger' : '');

      document.getElementById('kpiPose').textContent =
        `${s.pose.x_m.toFixed(2)}m, ${s.pose.y_m.toFixed(2)}m, ${s.pose.heading_deg.toFixed(1)}°`;
      document.getElementById('kpiDist').textContent =
        `${s.total_distance_m.toFixed(2)} m (${s.command_count} cmds)`;
      document.getElementById('kpiGesture').textContent = s.active_gesture ? `🙌 ${s.active_gesture}` : (s.last_gesture || 'None');
      document.getElementById('kpiSpeech').textContent = s.last_speech || 'Idle';

      if (s.last_speech) onRobotGreeted(s.last_speech);

      const lines = [...s.command_history].reverse().map(c =>
        `#${c.seq} ${c.command.toUpperCase()} amt=${c.executed_amount} spd=${c.executed_speed}${c.clamped ? ' (clamped)' : ''} -> (${c.pose.x_m}, ${c.pose.y_m}, ${c.pose.heading_deg}°)`
      );
      document.getElementById('historyLog').textContent = lines.length ? lines.join('\\n') : 'No commands executed yet.';
      drawTrail(s);
    }

    setInterval(refresh, 400);
    refresh();
  </script>
</body>
</html>
"""


def create_mock_bridge_app(state: Optional[MockDamanState] = None) -> FastAPI:
    """Create the FastAPI application simulating DAMAN's BridgeServer on port 8088."""
    sim_state = state or MockDamanState()
    app = FastAPI(title="DAMAN Mock BridgeServer (Simulation)", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.sim_state = sim_state

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard():
        return DASHBOARD_HTML

    @app.get("/health")
    async def health():
        return {"status": "ok", "mode": "SIMULATION", "estop_active": sim_state.estop_active}

    @app.post("/manual/base")
    async def manual_base(req: ManualBaseRequest):
        try:
            return sim_state.apply_command(req.command, req.amount, req.speed)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/manual/gesture")
    async def manual_gesture(req: ManualGestureRequest):
        try:
            return sim_state.apply_gesture(req.gesture, req.hold_seconds)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/sim/state")
    async def get_sim_state():
        return sim_state.snapshot()

    @app.post("/sim/reset")
    async def reset_sim_state():
        return sim_state.reset()

    @app.post("/sim/estop")
    async def set_sim_estop(req: EStopRequest):
        return sim_state.set_estop(req.active)

    @app.post("/sim/patrol")
    async def set_sim_patrol(req: SimPatrolRequest):
        try:
            if req.active:
                return sim_state.start_demo_patrol(step_delay_s=req.step_delay_s)
            return sim_state.stop_demo_patrol()
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/sim/summon")
    async def sim_summon(req: SimSummonRequest):
        try:
            return sim_state.summon_to_user(
                bearing_deg=req.bearing_deg,
                estimated_distance_cm=req.estimated_distance_cm,
                stop_distance_cm=req.stop_distance_cm,
                speed=req.speed,
                gesture=req.gesture,
                idle_timeout_s=req.idle_timeout_s,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/sim/return")
    async def sim_return(req: SimReturnRequest):
        try:
            return sim_state.return_to_anchor_and_resume(
                speed=req.speed,
                resume_patrol=req.resume_patrol,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/sim/ping_activity")
    async def sim_ping_activity(req: SimPingActivityRequest):
        return sim_state.ping_conversation_activity(idle_timeout_s=req.idle_timeout_s)

    @app.post("/sim/obstacles")
    async def set_sim_obstacles(req: SimObstaclesRequest):
        with sim_state._lock:
            sim_state.obstacles = [item.model_dump() for item in req.obstacles]
            return {"obstacles": list(sim_state.obstacles)}

    @app.get("/sensors/obstacle")
    async def get_obstacle_sensor():
        return sim_state.get_obstacle_reading()

    @app.get("/camera/view", response_class=HTMLResponse, include_in_schema=False)
    async def simulated_camera_view():
        return CAMERA_VIEW_HTML

    @app.get("/camera/stream", include_in_schema=False)
    async def webcam_mjpeg_stream():
        try:
            import cv2  # type: ignore
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail="OpenCV (opencv-python) is not installed. Use /camera/view for simulated POV or run: pip install opencv-python",
            ) from exc

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            cap.release()
            raise HTTPException(
                status_code=503,
                detail="No PC webcam detected on index 0. Use /camera/view for the simulated robot POV.",
            )

        def generate_frames():
            try:
                while True:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    ok, buffer = cv2.imencode(".jpg", frame)
                    if not ok:
                        continue
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + buffer.tobytes() + b"\r\n"
                    )
                    time.sleep(0.05)
            finally:
                cap.release()

        return StreamingResponse(
            generate_frames(),
            media_type="multipart/x-mixed-replace; boundary=frame",
        )

    return app


CAMERA_VIEW_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>DAMAN Simulated Robot Camera</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: #020617; color: #f8fafc; font-family: system-ui, -apple-system, sans-serif; overflow: hidden; height: 100vh; }
    canvas { display: block; width: 100vw; height: 100vh; }
    .hud {
      position: fixed; top: 12px; left: 12px; right: 12px;
      display: flex; justify-content: space-between; align-items: center;
      pointer-events: none; font-size: 12px;
    }
    .badge {
      background: rgba(15, 23, 42, 0.78); border: 1px solid rgba(56, 189, 248, 0.4);
      padding: 6px 10px; border-radius: 8px; backdrop-filter: blur(4px);
    }
    .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #22c55e; margin-right: 6px; }
  </style>
</head>
<body>
  <canvas id="pov"></canvas>
  <div class="hud">
    <div class="badge"><span class="dot"></span>SIMULATED ROBOT CAM</div>
    <div class="badge" id="telemetry">x=0.00m y=0.00m hdg=0° | cmd=idle</div>
  </div>
  <script>
    const canvas = document.getElementById('pov');
    const ctx = canvas.getContext('2d');
    const telemetryEl = document.getElementById('telemetry');
    let pose = { x_m: 0, y_m: 0, heading_deg: 0, last_command: 'idle', estop_active: false };

    function resize() {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    }
    window.addEventListener('resize', resize);
    resize();

    async function poll() {
      try {
        const res = await fetch('/sim/state');
        if (res.ok) {
          const data = await res.json();
          pose = {
            x_m: data.x_m || 0,
            y_m: data.y_m || 0,
            heading_deg: data.heading_deg || 0,
            last_command: data.last_command || 'idle',
            estop_active: !!data.estop_active
          };
          telemetryEl.textContent =
            `x=${pose.x_m.toFixed(2)}m y=${pose.y_m.toFixed(2)}m hdg=${pose.heading_deg.toFixed(0)}° | cmd=${pose.last_command}`;
        }
      } catch (_) {}
      setTimeout(poll, 140);
    }

    function draw() {
      const w = canvas.width, h = canvas.height;
      const horizon = h * 0.45;

      // Sky / ceiling
      const skyGrad = ctx.createLinearGradient(0, 0, 0, horizon);
      skyGrad.addColorStop(0, '#0f172a');
      skyGrad.addColorStop(1, '#1e293b');
      ctx.fillStyle = skyGrad;
      ctx.fillRect(0, 0, w, horizon);

      // Floor
      const floorGrad = ctx.createLinearGradient(0, horizon, 0, h);
      floorGrad.addColorStop(0, '#090d16');
      floorGrad.addColorStop(1, '#172554');
      ctx.fillStyle = floorGrad;
      ctx.fillRect(0, horizon, w, h - horizon);

      // Perspective floor grid reacting to robot (x_m, y_m, heading_deg)
      const rad = (pose.heading_deg * Math.PI) / 180;
      const fwdOffset = (pose.x_m * Math.cos(rad) + pose.y_m * Math.sin(rad)) * 2.0;
      const yawShift = ((pose.heading_deg % 360) / 360) * w * 1.4;

      ctx.strokeStyle = 'rgba(56, 189, 248, 0.28)';
      ctx.lineWidth = 1.2;
      // Horizontal depth lines
      for (let i = 1; i <= 14; i++) {
        const t = ((i + (fwdOffset % 1 + 1) % 1) / 14);
        const y = horizon + Math.pow(t, 2.1) * (h - horizon);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
      // Radiating perspective lines
      const vanishX = w / 2 - ((yawShift % 160) - 80);
      for (let k = -8; k <= 8; k++) {
        ctx.beginPath();
        ctx.moveTo(vanishX + k * 14, horizon);
        ctx.lineTo(w / 2 + k * (w * 0.14) - (yawShift % 80), h);
        ctx.stroke();
      }

      // Crosshair & compass
      ctx.strokeStyle = 'rgba(248, 250, 252, 0.35)';
      ctx.beginPath();
      ctx.arc(w / 2, horizon, 14, 0, Math.PI * 2);
      ctx.stroke();

      // Mini-map radar in bottom-right
      const mr = 42, mx = w - mr - 16, my = h - mr - 16;
      ctx.fillStyle = 'rgba(15, 23, 42, 0.8)';
      ctx.beginPath();
      ctx.arc(mx, my, mr, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = 'rgba(56, 189, 248, 0.5)';
      ctx.stroke();

      // Robot arrow on mini-map
      ctx.save();
      ctx.translate(mx, my);
      ctx.rotate(rad);
      ctx.fillStyle = '#38bdf8';
      ctx.beginPath();
      ctx.moveTo(12, 0);
      ctx.lineTo(-8, -7);
      ctx.lineTo(-4, 0);
      ctx.lineTo(-8, 7);
      ctx.closePath();
      ctx.fill();
      ctx.restore();

      requestAnimationFrame(draw);
    }

    poll();
    draw();
  </script>
</body>
</html>"""


app = create_mock_bridge_app()


if __name__ == "__main__":
    lan_ip = get_lan_ip()
    print(f"Starting DAMAN Mock BridgeServer on http://0.0.0.0:{SIM_PORT}")
    print(f"  -> Open Dashboard in browser: http://127.0.0.1:{SIM_PORT}/")
    print(f"  -> Connect Android App (User/Admin) to Bridge URL: http://{lan_ip}:{SIM_PORT}")
    uvicorn.run(app, host="0.0.0.0", port=SIM_PORT)
