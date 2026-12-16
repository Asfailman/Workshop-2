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
ROBOT_CAMERA_URL = os.getenv("ROBOT_CAMERA_URL", "http://192.168.0.150:8090/video_feed").strip()
OBSTACLE_STOP_DISTANCE_CM = float(os.getenv("OBSTACLE_STOP_DISTANCE_CM", "15.0"))
LOW_BATTERY_THRESHOLD_PCT = int(os.getenv("LOW_BATTERY_THRESHOLD_PCT", "10"))


def get_robot_base_url() -> str:
    """Return the active robot or mock BridgeServer base URL."""
    if ROBOT_PORT == 80:
        return f"http://{ROBOT_IP}"
    return f"http://{ROBOT_IP}:{ROBOT_PORT}"
