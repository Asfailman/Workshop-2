import json
import math
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.services.robot_motion_service import robot_motion_service

ARRIVAL_RADIUS_M = 0.40
LEG_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 1.0
SPEAKING_DWELL_S = 5.0
DEFAULT_TRIGGER_RADIUS_M = 1.2
DEFAULT_SPEAKING_TOUR_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "speaking_tour.json"
)


class ReemanLoopService:
    """Runs a repeating multi-point Reeman navigation loop in a background thread."""

    CHARGE_POLL_INTERVAL_S = 5.0

    def __init__(self, tour_file: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._points: List[Dict[str, Any]] = []
        self._info_points: List[Dict[str, Any]] = []
        self._mode: str = "loop"
        self._active_index = -1
        self._lap = 1
        self._status_text = "Idle"
        self._paused_points: List[Dict[str, Any]] = []
        self._paused_info_points: List[Dict[str, Any]] = []
        self._paused_mode: str = "loop"
        self._paused_index = 0
        self._paused_lap = 1
        self._charging = False
        self._last_battery: Optional[int] = None
        self._last_charge_flag: Optional[int] = None
        self._low_battery_pct = 20
        self._resume_battery_pct = 80
        self._charge_point = "charging_pile"
        self._tour_file = Path(tour_file) if tour_file else DEFAULT_SPEAKING_TOUR_FILE
        self._speaking_event: Optional[Dict[str, Any]] = None
        self._speaking_seq = 0

    @staticmethod
    def _normalize_point(pt: Dict[str, Any], idx: int) -> Dict[str, Any]:
        raw_speech = pt.get("speech_text")
        speech_text = str(raw_speech).strip() if raw_speech is not None else ""
        x = float(pt["x"])
        y = float(pt["y"])
        theta_deg = float(pt.get("theta_deg", 0.0))
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(theta_deg)):
            raise ValueError(f"Waypoint {idx + 1} coordinates must be finite numbers.")
        name = str(pt.get("name") or "").strip() or f"W{idx + 1}"
        return {
            "name": name,
            "x": x,
            "y": y,
            "theta_deg": theta_deg,
            "speech_text": speech_text if speech_text else None,
        }

    @staticmethod
    def _normalize_info_point(pt: Dict[str, Any], idx: int) -> Dict[str, Any]:
        x = float(pt["x"])
        y = float(pt["y"])
        trigger_radius_m = float(pt.get("trigger_radius_m", DEFAULT_TRIGGER_RADIUS_M))
        if (
            not (math.isfinite(x) and math.isfinite(y) and math.isfinite(trigger_radius_m))
            or trigger_radius_m <= 0.0
        ):
            raise ValueError(
                f"Info point {idx + 1} coordinates must be finite and trigger_radius_m must be > 0."
            )
        speech_text = str(pt.get("speech_text") or "").strip()
        if not speech_text:
            raise ValueError(f"Info point {idx + 1} speech_text must not be empty.")
        name = str(pt.get("name") or "").strip() or f"Info {idx + 1}"
        return {
            "name": name,
            "x": x,
            "y": y,
            "speech_text": speech_text,
            "trigger_radius_m": trigger_radius_m,
        }

    def save_speaking_tour(
        self,
        path_points: List[Dict[str, Any]],
        info_points: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        normalized_path = [self._normalize_point(pt, i) for i, pt in enumerate(path_points)]
        normalized_info = [self._normalize_info_point(pt, i) for i, pt in enumerate(info_points or [])]
        payload = {"path_points": normalized_path, "info_points": normalized_info}
        with self._lock:
            self._tour_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_path: Optional[str] = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=str(self._tour_file.parent),
                    prefix=f".{self._tour_file.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_path = tmp_file.name
                    json.dump(payload, tmp_file, indent=2, allow_nan=False)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_path, self._tour_file)
            except Exception:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                raise
        return payload

    def load_speaking_tour(self) -> Dict[str, List[Dict[str, Any]]]:
        with self._lock:
            if not self._tour_file.exists():
                return {"path_points": [], "info_points": []}
            try:
                raw = json.loads(self._tour_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return {"path_points": [], "info_points": []}

            if isinstance(raw, list):
                raw_path = raw
                raw_info: Any = []
            elif isinstance(raw, dict):
                if "path_points" not in raw and "info_points" not in raw and "points" in raw:
                    legacy_points = raw.get("points")
                    raw_path = []
                    raw_info = []
                    if isinstance(legacy_points, list):
                        for pt in legacy_points:
                            if not isinstance(pt, dict):
                                continue
                            raw_speech = pt.get("speech_text")
                            speech_text = str(raw_speech).strip() if raw_speech is not None else ""
                            if speech_text:
                                raw_info.append(pt)
                            else:
                                raw_path.append(pt)
                else:
                    raw_path = raw.get("path_points", [])
                    raw_info = raw.get("info_points", [])
            else:
                return {"path_points": [], "info_points": []}

            loaded_path: List[Dict[str, Any]] = []
            if isinstance(raw_path, list):
                for i, pt in enumerate(raw_path):
                    if not isinstance(pt, dict):
                        continue
                    try:
                        loaded_path.append(self._normalize_point(pt, i))
                    except (KeyError, TypeError, ValueError):
                        continue

            loaded_info: List[Dict[str, Any]] = []
            if isinstance(raw_info, list):
                for i, pt in enumerate(raw_info):
                    if not isinstance(pt, dict):
                        continue
                    try:
                        loaded_info.append(self._normalize_info_point(pt, i))
                    except (KeyError, TypeError, ValueError):
                        continue

            return {"path_points": loaded_path, "info_points": loaded_info}

    def clear_speaking_tour(self) -> Dict[str, List[Dict[str, Any]]]:
        with self._lock:
            if self._tour_file.exists():
                try:
                    self._tour_file.unlink()
                except OSError:
                    pass
        return {"path_points": [], "info_points": []}

    def start_loop(
        self,
        points: List[Dict[str, Any]],
        start_index: int = 0,
        start_lap: int = 1,
        low_battery_pct: int = 20,
        resume_battery_pct: int = 80,
        charge_point: str = "charging_pile",
        info_points: Optional[List[Dict[str, Any]]] = None,
        mode: str = "loop",
    ) -> Dict[str, Any]:
        if len(points) < 2:
            raise ValueError("At least 2 waypoints are required to start a repeating loop.")
        clean_mode = str(mode or "loop").strip().lower() or "loop"
        normalized_points = [self._normalize_point(pt, i) for i, pt in enumerate(points)]
        normalized_info = (
            [self._normalize_info_point(pt, i) for i, pt in enumerate(info_points or [])]
            if clean_mode == "speaking"
            else []
        )
        self.stop_loop(cancel_nav=False, clear_paused=True)
        with self._lock:
            self._points = normalized_points
            self._info_points = normalized_info
            self._mode = clean_mode
            safe_idx = start_index % len(self._points)
            run_stop_event = threading.Event()
            self._stop_event = run_stop_event
            self._running = True
            self._charging = False
            self._speaking_event = None
            self._low_battery_pct = int(low_battery_pct)
            self._resume_battery_pct = int(resume_battery_pct)
            self._charge_point = str(charge_point or "charging_pile")
            self._active_index = safe_idx
            self._lap = max(1, start_lap)
            self._status_text = f"Lap {self._lap} • Going to {self._points[safe_idx]['name']}..."
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(run_stop_event, safe_idx, self._lap),
                daemon=True,
            )
            self._thread.start()
        return self.get_status()

    def pause_for_summon(self) -> Dict[str, Any]:
        """Pause an active loop so `/return` can resume it after conversation ends."""
        with self._lock:
            if self._running and self._points:
                self._paused_points = list(self._points)
                self._paused_info_points = list(self._info_points)
                self._paused_mode = self._mode
                self._paused_index = max(0, self._active_index)
                self._paused_lap = max(1, self._lap)
        return self.stop_loop(cancel_nav=False, clear_paused=False)

    def has_paused_loop(self) -> bool:
        with self._lock:
            return len(self._paused_points) >= 2

    def resume_from_summon(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            pts = list(self._paused_points)
            info_pts = list(self._paused_info_points)
            mode = self._paused_mode
            idx = self._paused_index
            lap = self._paused_lap
            low_pct = self._low_battery_pct
            resume_pct = self._resume_battery_pct
            charge_pt = self._charge_point
            self._paused_points = []
            self._paused_info_points = []
            self._paused_mode = "loop"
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
            info_points=info_pts,
            mode=mode,
        )

    def stop_loop(self, cancel_nav: bool = True, clear_paused: bool = True) -> Dict[str, Any]:
        thread_to_join: Optional[threading.Thread] = None
        with self._lock:
            self._stop_event.set()
            was_running = self._running
            self._running = False
            self._charging = False
            self._speaking_event = None
            self._active_index = -1
            self._status_text = "Stopped" if was_running else "Idle"
            if clear_paused:
                self._paused_points = []
                self._paused_info_points = []
                self._paused_mode = "loop"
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
                "mode": self._mode,
                "active_index": self._active_index,
                "lap": self._lap,
                "point_count": len(self._points),
                "points": list(self._points),
                "info_points": list(self._info_points),
                "status_text": self._status_text,
                "charging": self._charging,
                "battery": self._last_battery,
                "charge_flag": self._last_charge_flag,
                "low_battery_pct": self._low_battery_pct,
                "resume_battery_pct": self._resume_battery_pct,
                "speaking_event": dict(self._speaking_event) if self._speaking_event else None,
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

    def _check_and_handle_auto_charge(self, stop_event: Optional[threading.Event] = None) -> bool:
        """Check base battery; if low and unpaused, dock to charge until >= resume threshold."""
        ev = stop_event or self._stop_event
        with self._lock:
            self._speaking_event = None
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

        while not ev.is_set():
            if ev.wait(self.CHARGE_POLL_INTERVAL_S):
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

    def _run_loop(
        self,
        stop_event: Optional[threading.Event] = None,
        start_index: int = 0,
        start_lap: int = 1,
    ) -> None:
        ev = stop_event or self._stop_event
        idx = start_index
        lap = start_lap
        spoken_in_lap: set[int] = set()
        try:
            while not ev.is_set():
                with self._lock:
                    if not self._running or not self._points:
                        break

                if self._check_and_handle_auto_charge(ev) and ev.is_set():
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
                    if ev.wait(2.0):
                        break

                leg_start = time.time()
                saw_active = False
                charged_during_leg = False
                while not ev.is_set():
                    if ev.wait(POLL_INTERVAL_S):
                        break

                    if self._check_and_handle_auto_charge(ev):
                        charged_during_leg = True
                        break

                    pose = robot_motion_service.get_reeman_pose()
                    if isinstance(pose, dict) and "x" in pose and "y" in pose:
                        try:
                            px = float(pose["x"])
                            py = float(pose["y"])
                        except (TypeError, ValueError):
                            px = None
                            py = None

                        if px is not None and py is not None:
                            with self._lock:
                                info_points = list(self._info_points)
                            triggered_info = None
                            triggered_idx = -1
                            for i, info in enumerate(info_points):
                                if i in spoken_in_lap:
                                    continue
                                if math.hypot(px - info["x"], py - info["y"]) <= info["trigger_radius_m"]:
                                    triggered_info = info
                                    triggered_idx = i
                                    break

                            if triggered_info is not None:
                                robot_motion_service.cancel_reeman_nav()
                                robot_motion_service.send_reeman_speed(0.0, 0.0)
                                with self._lock:
                                    self._speaking_seq += 1
                                    self._speaking_event = {
                                        "event_id": f"{lap}-{triggered_idx}-{self._speaking_seq}",
                                        "label": triggered_info["name"],
                                        "speech_text": triggered_info["speech_text"],
                                        "info_index": triggered_idx,
                                        "lap": lap,
                                    }
                                    self._status_text = f"Speaking at {triggered_info['name']}..."
                                dwell_s = SPEAKING_DWELL_S
                                if SPEAKING_DWELL_S >= 1.0:
                                    dwell_s = max(
                                        SPEAKING_DWELL_S,
                                        min(12.0, 2.0 + len(triggered_info["speech_text"]) * 0.08),
                                    )
                                if ev.wait(dwell_s):
                                    break
                                with self._lock:
                                    self._speaking_event = None
                                    self._status_text = f"Lap {lap} • Point {idx + 1}/{total}: {wp['name']}..."
                                spoken_in_lap.add(triggered_idx)
                                if math.hypot(px - wp["x"], py - wp["y"]) <= ARRIVAL_RADIUS_M:
                                    break
                                resume_res = robot_motion_service.send_reeman_nav(
                                    wp["x"],
                                    wp["y"],
                                    math.radians(wp["theta_deg"]),
                                )
                                if resume_res.get("status") != "ok":
                                    with self._lock:
                                        self._status_text = (
                                            f"Resume nav failed at {wp['name']}: {resume_res.get('error', 'error')}"
                                        )
                                saw_active = False
                                leg_start = time.time()
                                continue

                            if math.hypot(px - wp["x"], py - wp["y"]) <= ARRIVAL_RADIUS_M:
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

                if ev.is_set():
                    break
                if charged_during_leg:
                    continue
                if ev.wait(0.8):
                    break
                with self._lock:
                    point_count = len(self._points)
                if point_count == 0:
                    break
                idx = (idx + 1) % point_count
                if idx == 0:
                    lap += 1
                    spoken_in_lap.clear()
        finally:
            with self._lock:
                if ev is self._stop_event:
                    self._running = False
                    self._active_index = -1
                    self._speaking_event = None


reeman_loop_service = ReemanLoopService()
