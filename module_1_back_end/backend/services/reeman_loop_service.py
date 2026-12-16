import math
import threading
import time
from typing import Any, Dict, List, Optional

from backend.services.robot_motion_service import robot_motion_service

ARRIVAL_RADIUS_M = 0.40
LEG_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 1.0


class ReemanLoopService:
    """Runs a repeating multi-point Reeman navigation loop in a background thread."""

    CHARGE_POLL_INTERVAL_S = 5.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._points: List[Dict[str, Any]] = []
        self._active_index = -1
        self._lap = 1
        self._status_text = "Idle"
        self._paused_points: List[Dict[str, Any]] = []
        self._paused_index = 0
        self._paused_lap = 1
        self._charging = False
        self._last_battery: Optional[int] = None
        self._last_charge_flag: Optional[int] = None
        self._low_battery_pct = 20
        self._resume_battery_pct = 80
        self._charge_point = "charging_pile"

    def start_loop(
        self,
        points: List[Dict[str, Any]],
        start_index: int = 0,
        start_lap: int = 1,
        low_battery_pct: int = 20,
        resume_battery_pct: int = 80,
        charge_point: str = "charging_pile",
    ) -> Dict[str, Any]:
        if len(points) < 2:
            raise ValueError("At least 2 waypoints are required to start a repeating loop.")
        self.stop_loop(cancel_nav=False, clear_paused=True)
        with self._lock:
            self._points = [
                {
                    "name": str(pt.get("name") or f"W{i + 1}"),
                    "x": float(pt["x"]),
                    "y": float(pt["y"]),
                    "theta_deg": float(pt.get("theta_deg", 0.0)),
                }
                for i, pt in enumerate(points)
            ]
            safe_idx = start_index % len(self._points)
            self._stop_event.clear()
            self._running = True
            self._charging = False
            self._low_battery_pct = int(low_battery_pct)
            self._resume_battery_pct = int(resume_battery_pct)
            self._charge_point = str(charge_point or "charging_pile")
            self._active_index = safe_idx
            self._lap = max(1, start_lap)
            self._status_text = f"Lap {self._lap} • Going to {self._points[safe_idx]['name']}..."
            self._thread = threading.Thread(target=self._run_loop, args=(safe_idx, self._lap), daemon=True)
            self._thread.start()
        return self.get_status()

    def pause_for_summon(self) -> Dict[str, Any]:
        """Pause an active loop so `/return` can resume it after conversation ends."""
        with self._lock:
            if self._running and self._points:
                self._paused_points = list(self._points)
                self._paused_index = max(0, self._active_index)
                self._paused_lap = max(1, self._lap)
        return self.stop_loop(cancel_nav=False, clear_paused=False)

    def has_paused_loop(self) -> bool:
        with self._lock:
            return len(self._paused_points) >= 2

    def resume_from_summon(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            pts = list(self._paused_points)
            idx = self._paused_index
            lap = self._paused_lap
            low_pct = self._low_battery_pct
            resume_pct = self._resume_battery_pct
            charge_pt = self._charge_point
            self._paused_points = []
            self._paused_index = 0
            self._paused_lap = 1
        if len(pts) < 2:
            return None
        return self.start_loop(
            pts,
            start_index=idx,
            start_lap=lap,
            low_battery_pct=low_pct,
            resume_battery_pct=resume_pct,
            charge_point=charge_pt,
        )

    def stop_loop(self, cancel_nav: bool = True, clear_paused: bool = True) -> Dict[str, Any]:
        thread_to_join: Optional[threading.Thread] = None
        with self._lock:
            self._stop_event.set()
            was_running = self._running
            self._running = False
            self._charging = False
            self._active_index = -1
            self._status_text = "Stopped" if was_running else "Idle"
            if clear_paused:
                self._paused_points = []
                self._paused_index = 0
                self._paused_lap = 1
            thread_to_join = self._thread
            self._thread = None
        if thread_to_join and thread_to_join.is_alive():
            thread_to_join.join(timeout=1.5)
        if cancel_nav:
            robot_motion_service.cancel_reeman_nav()
            robot_motion_service.send_reeman_speed(0.0, 0.0)
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "active_index": self._active_index,
                "lap": self._lap,
                "point_count": len(self._points),
                "points": list(self._points),
                "status_text": self._status_text,
                "charging": self._charging,
                "battery": self._last_battery,
                "charge_flag": self._last_charge_flag,
                "low_battery_pct": self._low_battery_pct,
                "resume_battery_pct": self._resume_battery_pct,
            }

    @staticmethod
    def _parse_base_status(status: Any) -> Optional[tuple[int, int, int]]:
        if not isinstance(status, dict) or status.get("battery") is None:
            return None
        try:
            battery = int(status["battery"])
            charge_flag = int(status.get("chargeFlag", 0))
            emergency_button = int(status.get("emergencyButton", 0))
            return battery, charge_flag, emergency_button
        except (TypeError, ValueError):
            return None

    def _check_and_handle_auto_charge(self) -> bool:
        """Check base battery; if low and unpaused, dock to charge until >= resume threshold."""
        parsed = self._parse_base_status(robot_motion_service.get_reeman_base_status())
        if parsed is None:
            return False

        battery, charge_flag, emergency_button = parsed
        with self._lock:
            self._last_battery = battery
            self._last_charge_flag = charge_flag
            low_pct = self._low_battery_pct
            resume_pct = self._resume_battery_pct
            charge_point = self._charge_point

        if not (battery < low_pct and charge_flag == 0 and emergency_button == 0):
            return False

        with self._lock:
            self._charging = True
            self._status_text = f"Low battery ({battery}%) — going to {charge_point}..."

        robot_motion_service.send_reeman_charge(point=charge_point, dock_type=1)

        while not self._stop_event.is_set():
            if self._stop_event.wait(self.CHARGE_POLL_INTERVAL_S):
                break
            poll_parsed = self._parse_base_status(robot_motion_service.get_reeman_base_status())
            if poll_parsed is None:
                continue
            bat, c_flag, _ = poll_parsed
            with self._lock:
                self._last_battery = bat
                self._last_charge_flag = c_flag
                if bat >= self._resume_battery_pct:
                    self._charging = False
                    self._status_text = f"Charged ({bat}%) — resuming loop..."
                    return True
                self._status_text = f"Charging ({bat}%) — resumes at {resume_pct}%"

        with self._lock:
            self._charging = False
        return False

    def _run_loop(self, start_index: int = 0, start_lap: int = 1) -> None:
        idx = start_index
        lap = start_lap
        while not self._stop_event.is_set():
            with self._lock:
                if not self._running or not self._points:
                    break

            if self._check_and_handle_auto_charge() and self._stop_event.is_set():
                break

            with self._lock:
                if not self._running or not self._points:
                    break
                wp = self._points[idx]
                total = len(self._points)
                self._active_index = idx
                self._lap = lap
                self._status_text = f"Lap {lap} • Point {idx + 1}/{total}: {wp['name']}..."

            nav_res = robot_motion_service.send_reeman_nav(
                wp["x"],
                wp["y"],
                math.radians(wp["theta_deg"]),
            )
            if nav_res.get("status") != "ok":
                with self._lock:
                    self._status_text = f"Nav failed at {wp['name']}: {nav_res.get('error', 'error')}"
                if self._stop_event.wait(2.0):
                    break

            leg_start = time.time()
            saw_active = False
            charged_during_leg = False
            while not self._stop_event.is_set():
                if self._stop_event.wait(POLL_INTERVAL_S):
                    break

                if self._check_and_handle_auto_charge():
                    charged_during_leg = True
                    break

                pose = robot_motion_service.get_reeman_pose()
                if isinstance(pose, dict) and "x" in pose and "y" in pose:
                    dx = float(pose["x"]) - wp["x"]
                    dy = float(pose["y"]) - wp["y"]
                    if math.hypot(dx, dy) <= ARRIVAL_RADIUS_M:
                        break

                mb = robot_motion_service.get_reeman_movebase_status()
                mb_status = mb.get("status") if isinstance(mb, dict) else None
                if mb_status in (0, 1):
                    saw_active = True
                elif mb_status == 4:
                    with self._lock:
                        self._status_text = f"Leg {idx + 1} ({wp['name']}) failed (status 4)"
                    break
                elif saw_active and mb_status is not None:
                    break

                if time.time() - leg_start >= LEG_TIMEOUT_S:
                    break

            if self._stop_event.is_set():
                break
            if charged_during_leg:
                continue
            if self._stop_event.wait(0.8):
                break
            idx = (idx + 1) % len(self._points)
            if idx == 0:
                lap += 1

        with self._lock:
            self._running = False
            self._active_index = -1


reeman_loop_service = ReemanLoopService()
