import json
import math
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.services.robot_motion_service import robot_motion_service

ARRIVAL_RADIUS_M = 0.40
LEG_TIMEOUT_S = 120.0
POLL_INTERVAL_S = 1.0
SPEAKING_DWELL_S = 5.0
DEFAULT_TRIGGER_RADIUS_M = 1.2
DEFAULT_STANDOFF_M = 0.6
DEFAULT_SPEAKING_TOUR_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "speaking_tour.json"
)
DEFAULT_LOOP_PATROL_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "loop_patrol.json"
)
DEFAULT_SPEAKING_SAVES_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "speaking_tour_saves.json"
)
DEFAULT_LOOP_SAVES_FILE = (
    Path(__file__).resolve().parent.parent / "knowledge_base" / "data" / "loop_patrol_saves.json"
)


class ReemanLoopService:
    """Runs a repeating multi-point Reeman navigation loop in a background thread."""

    CHARGE_POLL_INTERVAL_S = 5.0

    def __init__(
        self,
        tour_file: Optional[Path] = None,
        loop_file: Optional[Path] = None,
        tour_saves_file: Optional[Path] = None,
        loop_saves_file: Optional[Path] = None,
    ) -> None:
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
        self._loop_file = Path(loop_file) if loop_file else DEFAULT_LOOP_PATROL_FILE
        self._tour_saves_file = Path(tour_saves_file) if tour_saves_file else DEFAULT_SPEAKING_SAVES_FILE
        self._loop_saves_file = Path(loop_saves_file) if loop_saves_file else DEFAULT_LOOP_SAVES_FILE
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

    def save_loop_path(self, points: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        normalized_points = [self._normalize_point(pt, i) for i, pt in enumerate(points)]
        payload = {"points": normalized_points}
        with self._lock:
            self._loop_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_path: Optional[str] = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=str(self._loop_file.parent),
                    prefix=f".{self._loop_file.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_path = tmp_file.name
                    json.dump(payload, tmp_file, indent=2, allow_nan=False)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_path, self._loop_file)
            except Exception:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass
                raise
        return normalized_points

    def load_loop_path(self) -> List[Dict[str, Any]]:
        with self._lock:
            if not self._loop_file.exists():
                return []
            try:
                raw = json.loads(self._loop_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return []
            raw_points = raw if isinstance(raw, list) else (raw.get("points", []) if isinstance(raw, dict) else [])
            loaded: List[Dict[str, Any]] = []
            if isinstance(raw_points, list):
                for i, pt in enumerate(raw_points):
                    if not isinstance(pt, dict):
                        continue
                    try:
                        loaded.append(self._normalize_point(pt, i))
                    except (KeyError, TypeError, ValueError):
                        continue
            return loaded

    def clear_loop_path(self) -> List[Dict[str, Any]]:
        with self._lock:
            if self._loop_file.exists():
                try:
                    self._loop_file.unlink()
                except OSError:
                    pass
        return []

    @staticmethod
    def _write_json_atomic(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(path.parent),
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = tmp_file.name
                json.dump(payload, tmp_file, indent=2, allow_nan=False)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, path)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise

    @staticmethod
    def _read_saves_list(path: Path) -> List[Dict[str, Any]]:
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(raw, dict):
            return []
        saves = raw.get("saves")
        if not isinstance(saves, list):
            return []
        return [entry for entry in saves if isinstance(entry, dict) and entry.get("id") and entry.get("name")]

    @staticmethod
    def _clean_save_name(name: str) -> str:
        clean = str(name or "").strip()
        if not clean:
            raise ValueError("Save point name must not be empty.")
        return clean

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def list_loop_saves(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._read_saves_list(self._loop_saves_file)

    def save_loop_save(
        self,
        name: str,
        points: List[Dict[str, Any]],
        save_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_name = self._clean_save_name(name)
        normalized_points = [self._normalize_point(pt, i) for i, pt in enumerate(points)]
        now = self._now_iso()
        with self._lock:
            saves = self._read_saves_list(self._loop_saves_file)
            target_id = str(save_id).strip() if save_id else ""
            if target_id:
                for entry in saves:
                    if entry.get("id") == target_id:
                        entry["name"] = clean_name
                        entry["points"] = normalized_points
                        entry["updated_at"] = now
                        self._write_json_atomic(self._loop_saves_file, {"saves": saves})
                        return dict(entry)
                new_id = target_id
            else:
                new_id = uuid.uuid4().hex
            record = {
                "id": new_id,
                "name": clean_name,
                "points": normalized_points,
                "updated_at": now,
            }
            saves.append(record)
            self._write_json_atomic(self._loop_saves_file, {"saves": saves})
            return dict(record)

    def update_loop_save(
        self,
        save_id: str,
        name: Optional[str] = None,
        points: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        clean_name = self._clean_save_name(name) if name is not None else None
        normalized_points = (
            [self._normalize_point(pt, i) for i, pt in enumerate(points)]
            if points is not None
            else None
        )
        with self._lock:
            saves = self._read_saves_list(self._loop_saves_file)
            for entry in saves:
                if entry.get("id") == save_id:
                    if clean_name is not None:
                        entry["name"] = clean_name
                    if normalized_points is not None:
                        entry["points"] = normalized_points
                    entry["updated_at"] = self._now_iso()
                    self._write_json_atomic(self._loop_saves_file, {"saves": saves})
                    return dict(entry)
        raise KeyError(f"Loop save point '{save_id}' not found.")

    def delete_loop_save(self, save_id: str) -> bool:
        with self._lock:
            saves = self._read_saves_list(self._loop_saves_file)
            remaining = [entry for entry in saves if entry.get("id") != save_id]
            if len(remaining) == len(saves):
                return False
            self._write_json_atomic(self._loop_saves_file, {"saves": remaining})
            return True

    def list_speaking_saves(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._read_saves_list(self._tour_saves_file)

    def save_speaking_save(
        self,
        name: str,
        path_points: List[Dict[str, Any]],
        info_points: Optional[List[Dict[str, Any]]] = None,
        save_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_name = self._clean_save_name(name)
        normalized_path = [self._normalize_point(pt, i) for i, pt in enumerate(path_points)]
        normalized_info = [self._normalize_info_point(pt, i) for i, pt in enumerate(info_points or [])]
        now = self._now_iso()
        with self._lock:
            saves = self._read_saves_list(self._tour_saves_file)
            target_id = str(save_id).strip() if save_id else ""
            if target_id:
                for entry in saves:
                    if entry.get("id") == target_id:
                        entry["name"] = clean_name
                        entry["path_points"] = normalized_path
                        entry["info_points"] = normalized_info
                        entry["updated_at"] = now
                        self._write_json_atomic(self._tour_saves_file, {"saves": saves})
                        return dict(entry)
                new_id = target_id
            else:
                new_id = uuid.uuid4().hex
            record = {
                "id": new_id,
                "name": clean_name,
                "path_points": normalized_path,
                "info_points": normalized_info,
                "updated_at": now,
            }
            saves.append(record)
            self._write_json_atomic(self._tour_saves_file, {"saves": saves})
            return dict(record)

    def update_speaking_save(
        self,
        save_id: str,
        name: Optional[str] = None,
        path_points: Optional[List[Dict[str, Any]]] = None,
        info_points: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        clean_name = self._clean_save_name(name) if name is not None else None
        normalized_path = (
            [self._normalize_point(pt, i) for i, pt in enumerate(path_points)]
            if path_points is not None
            else None
        )
        normalized_info = (
            [self._normalize_info_point(pt, i) for i, pt in enumerate(info_points)]
            if info_points is not None
            else None
        )
        with self._lock:
            saves = self._read_saves_list(self._tour_saves_file)
            for entry in saves:
                if entry.get("id") == save_id:
                    if clean_name is not None:
                        entry["name"] = clean_name
                    if normalized_path is not None:
                        entry["path_points"] = normalized_path
                    if normalized_info is not None:
                        entry["info_points"] = normalized_info
                    entry["updated_at"] = self._now_iso()
                    self._write_json_atomic(self._tour_saves_file, {"saves": saves})
                    return dict(entry)
        raise KeyError(f"Speaking save point '{save_id}' not found.")

    def delete_speaking_save(self, save_id: str) -> bool:
        with self._lock:
            saves = self._read_saves_list(self._tour_saves_file)
            remaining = [entry for entry in saves if entry.get("id") != save_id]
            if len(remaining) == len(saves):
                return False
            self._write_json_atomic(self._tour_saves_file, {"saves": remaining})
            return True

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
        """Pause an active loop so `/return` resumes directly to the unreached waypoint."""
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

    @staticmethod
    def _project_onto_segment(
        px: float,
        py: float,
        ax: float,
        ay: float,
        bx: float,
        by: float,
    ) -> tuple[float, float, float, float]:
        """Return (proj_x, proj_y, t_clamped, dist) of point (px, py) onto segment A->B."""
        dx = bx - ax
        dy = by - ay
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq <= 1e-12:
            return ax, ay, 0.0, math.hypot(px - ax, py - ay)
        t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
        t_clamped = max(0.0, min(1.0, t))
        proj_x = ax + t_clamped * dx
        proj_y = ay + t_clamped * dy
        return proj_x, proj_y, t_clamped, math.hypot(px - proj_x, py - proj_y)

    @staticmethod
    def _compute_info_side(
        leg_start: Dict[str, Any],
        leg_end: Dict[str, Any],
        stand_x: float,
        stand_y: float,
        info: Dict[str, Any],
    ) -> str:
        """Return 'left' or 'right' indicating which side of the path the info point sits on."""
        leg_dx = float(leg_end["x"]) - float(leg_start["x"])
        leg_dy = float(leg_end["y"]) - float(leg_start["y"])
        to_ix = float(info["x"]) - stand_x
        to_iy = float(info["y"]) - stand_y
        cross = leg_dx * to_iy - leg_dy * to_ix
        return "left" if cross > 1e-6 else "right"

    @classmethod
    def _compute_stand_pose(
        cls,
        info: Dict[str, Any],
        leg_start: Dict[str, Any],
        leg_end: Dict[str, Any],
        standoff_m: float = DEFAULT_STANDOFF_M,
    ) -> tuple[float, float, float]:
        """Compute (stand_x, stand_y, stand_theta_rad) in front of info biased toward segment."""
        ix = float(info["x"])
        iy = float(info["y"])
        ax = float(leg_start["x"])
        ay = float(leg_start["y"])
        bx = float(leg_end["x"])
        by = float(leg_end["y"])

        proj_x, proj_y, _, dist = cls._project_onto_segment(ix, iy, ax, ay, bx, by)
        if dist <= 1e-6:
            # Info sits directly on the path segment: step back along the leg direction
            leg_dx = bx - ax
            leg_dy = by - ay
            leg_len = math.hypot(leg_dx, leg_dy)
            if leg_len <= 1e-6:
                return ix, iy, 0.0
            ux = leg_dx / leg_len
            uy = leg_dy / leg_len
            stand_x = ix - ux * standoff_m
            stand_y = iy - uy * standoff_m
        elif dist > standoff_m:
            ux = (proj_x - ix) / dist
            uy = (proj_y - iy) / dist
            stand_x = ix + ux * standoff_m
            stand_y = iy + uy * standoff_m
        else:
            # Already closer than standoff_m to the path: stay on the projected path point
            stand_x = proj_x
            stand_y = proj_y

        stand_theta = math.atan2(iy - stand_y, ix - stand_x)
        return stand_x, stand_y, stand_theta

    @classmethod
    def _assign_info_points_to_legs(
        cls,
        path_points: List[Dict[str, Any]],
        info_points: List[Dict[str, Any]],
    ) -> Dict[int, List[tuple[float, int, Dict[str, Any]]]]:
        """Assign each info point to the single closest leg (prev_wp -> wp) keyed by leg_end_idx."""
        assigned: Dict[int, List[tuple[float, int, Dict[str, Any]]]] = {}
        n = len(path_points)
        if n < 2 or not info_points:
            return assigned

        for info_idx, info in enumerate(info_points):
            ix = float(info["x"])
            iy = float(info["y"])
            best_leg_end = 0
            best_t = 0.0
            best_dist = float("inf")
            # Check forward legs (1..n-1) before closing leg (0) so ties favor P1->P2
            leg_order = list(range(1, n)) + [0]
            for end_idx in leg_order:
                start_pt = path_points[(end_idx - 1) % n]
                end_pt = path_points[end_idx]
                _, _, t_clamped, dist = cls._project_onto_segment(
                    ix, iy,
                    float(start_pt["x"]), float(start_pt["y"]),
                    float(end_pt["x"]), float(end_pt["y"]),
                )
                if dist < best_dist:
                    best_dist = dist
                    best_leg_end = end_idx
                    best_t = t_clamped
            assigned.setdefault(best_leg_end, []).append((best_t, info_idx, info))

        for items in assigned.values():
            items.sort(key=lambda entry: entry[0])
        return assigned

    @staticmethod
    def _dispatch_gesture_async(gesture: str, hold_seconds: float) -> None:
        """Send upper-body gesture on a daemon thread so speech never blocks on HTTP latency."""
        def _run() -> None:
            try:
                robot_motion_service.dispatch_gesture(gesture, hold_seconds=hold_seconds)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def _navigate_to_pose(
        self,
        ev: threading.Event,
        target_x: float,
        target_y: float,
        target_theta: float,
        label: str,
    ) -> str:
        """Navigate to (target_x, target_y, target_theta).

        Returns one of: 'arrived', 'failed', 'timeout', 'charged', 'stopped'.
        """
        nav_res = robot_motion_service.send_reeman_nav(target_x, target_y, target_theta)
        if nav_res.get("status") != "ok":
            with self._lock:
                self._status_text = f"Nav failed at {label}: {nav_res.get('error', 'error')}"
            if ev.wait(2.0):
                return "stopped"
            return "failed"

        leg_start = time.time()
        saw_active = False
        while not ev.is_set():
            if ev.wait(POLL_INTERVAL_S):
                return "stopped"

            if self._check_and_handle_auto_charge(ev):
                return "charged"

            pose = robot_motion_service.get_reeman_pose()
            if isinstance(pose, dict) and "x" in pose and "y" in pose:
                try:
                    px = float(pose["x"])
                    py = float(pose["y"])
                    if math.hypot(px - target_x, py - target_y) <= ARRIVAL_RADIUS_M:
                        return "arrived"
                except (TypeError, ValueError):
                    pass

            mb = robot_motion_service.get_reeman_movebase_status()
            mb_status = mb.get("status") if isinstance(mb, dict) else None
            if mb_status in (0, 1):
                saw_active = True
            elif mb_status == 4:
                with self._lock:
                    self._status_text = f"Nav to {label} failed (status 4)"
                return "failed"
            elif saw_active and mb_status is not None:
                return "arrived"

            if time.time() - leg_start >= LEG_TIMEOUT_S:
                return "timeout"

        return "stopped"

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
        first_step = True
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
                    points_snapshot = list(self._points)
                    info_snapshot = list(self._info_points)
                    mode = self._mode
                    total = len(points_snapshot)
                    wp = points_snapshot[idx]
                    prev_wp = points_snapshot[(idx - 1) % total]
                    self._active_index = idx
                    self._lap = lap
                    self._status_text = f"Lap {lap} • Point {idx + 1}/{total}: {wp['name']}..."

                charged_during_leg = False

                # On speaking tour, visit info points assigned to leg (prev_wp -> wp) first,
                # except on Lap 1 startup at P1 (skip closing leg Pn -> P1 until actually traversed).
                if mode == "speaking" and info_snapshot and not (first_step and lap == 1 and idx == start_index):
                    assigned = self._assign_info_points_to_legs(points_snapshot, info_snapshot)
                    leg_infos = assigned.get(idx, [])
                    for _, info_idx, info in leg_infos:
                        if ev.is_set():
                            break
                        if info_idx in spoken_in_lap:
                            continue
                        stand_x, stand_y, stand_theta = self._compute_stand_pose(info, prev_wp, wp)
                        with self._lock:
                            self._status_text = f"Lap {lap} • Going in front of {info['name']}..."
                        outcome = self._navigate_to_pose(
                            ev,
                            stand_x,
                            stand_y,
                            stand_theta,
                            info["name"],
                        )
                        if outcome == "stopped":
                            break
                        if outcome == "charged":
                            charged_during_leg = True
                            break
                        if outcome in ("failed", "timeout"):
                            spoken_in_lap.add(info_idx)
                            continue

                        # Arrived in front of info point: stop, raise hand concurrently, speak fixed 5s
                        robot_motion_service.cancel_reeman_nav()
                        robot_motion_service.send_reeman_speed(0.0, 0.0)
                        dwell_s = SPEAKING_DWELL_S
                        side = self._compute_info_side(prev_wp, wp, stand_x, stand_y, info)
                        self._dispatch_gesture_async("hands_up", dwell_s)
                        with self._lock:
                            self._speaking_seq += 1
                            self._speaking_event = {
                                "event_id": f"{lap}-{info_idx}-{self._speaking_seq}",
                                "label": info["name"],
                                "speech_text": info["speech_text"],
                                "info_index": info_idx,
                                "lap": lap,
                                "side": side,
                            }
                            self._status_text = f"Speaking at {info['name']} ({side})..."
                        if ev.wait(dwell_s):
                            break
                        with self._lock:
                            self._speaking_event = None
                            self._status_text = f"Lap {lap} • Point {idx + 1}/{total}: {wp['name']}..."
                        spoken_in_lap.add(info_idx)

                first_step = False
                if ev.is_set():
                    break
                if charged_during_leg:
                    continue

                with self._lock:
                    self._status_text = f"Lap {lap} • Point {idx + 1}/{total}: {wp['name']}..."
                wp_outcome = self._navigate_to_pose(
                    ev,
                    wp["x"],
                    wp["y"],
                    math.radians(wp["theta_deg"]),
                    wp["name"],
                )
                if wp_outcome == "stopped":
                    break
                if wp_outcome == "charged":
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
