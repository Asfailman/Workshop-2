import os

# Robot configuration: defaults to Reeman Bigman SLAM HTTP API ("192.168.0.238:80").
# Override with ROBOT_MODE=simulation ROBOT_IP=127.0.0.1 ROBOT_PORT=8088 for local mock testing.
ROBOT_MODE = os.getenv("ROBOT_MODE", "hardware").strip().lower()
ROBOT_IP = os.getenv(
    "ROBOT_IP",
    "127.0.0.1" if ROBOT_MODE == "simulation" else "192.168.0.238",
)
ROBOT_PORT = int(os.getenv("ROBOT_PORT", "8088" if ROBOT_MODE == "simulation" else "80"))
ROBOT_PROTOCOL = os.getenv(
    "ROBOT_PROTOCOL",
    "daman" if ROBOT_MODE == "simulation" else "reeman",
).strip().lower()
ROBOT_DEFAULT_SPEED = int(os.getenv("ROBOT_DEFAULT_SPEED", "200"))
ROBOT_GESTURE_PATH = os.getenv("ROBOT_GESTURE_PATH", "/manual/gesture").strip() or "/manual/gesture"
ROBOT_CAMERA_URL = os.getenv("ROBOT_CAMERA_URL", "").strip()
OBSTACLE_STOP_DISTANCE_CM = float(os.getenv("OBSTACLE_STOP_DISTANCE_CM", "15.0"))
LOW_BATTERY_THRESHOLD_PCT = int(os.getenv("LOW_BATTERY_THRESHOLD_PCT", "10"))

# Backend YOLO11-Pose + ByteTrack gesture summon configuration (1 m–10 m range)
GESTURE_POSE_MODEL = os.getenv("GESTURE_POSE_MODEL", "yolo11s-pose.pt").strip() or "yolo11s-pose.pt"
GESTURE_IMGSZ = int(os.getenv("GESTURE_IMGSZ", "960"))
GESTURE_MIN_BOX_HEIGHT_PX = float(os.getenv("GESTURE_MIN_BOX_HEIGHT_PX", "40.0"))
GESTURE_HFOV_DEG = float(os.getenv("GESTURE_HFOV_DEG", "62.0"))
GESTURE_INVERT_BEARING = os.getenv("GESTURE_INVERT_BEARING", "true").strip().lower() in (
    "1",
    "true",
    "yes",
)
GESTURE_DEVICE = os.getenv("GESTURE_DEVICE", "auto").strip().lower() or "auto"
GESTURE_ALLOW_LEGACY_FALLBACK = os.getenv("GESTURE_ALLOW_LEGACY_FALLBACK", "false").strip().lower() in (
    "1",
    "true",
    "yes",
)


def get_robot_base_url() -> str:
    """Return the active robot or mock BridgeServer base URL."""
    if ROBOT_PORT == 80:
        return f"http://{ROBOT_IP}"
    return f"http://{ROBOT_IP}:{ROBOT_PORT}"
