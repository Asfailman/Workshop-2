import os

# Robot configuration: defaults to local simulation ("127.0.0.1") until SV approves hardware testing.
ROBOT_MODE = os.getenv("ROBOT_MODE", "simulation").strip().lower()
ROBOT_IP = os.getenv(
    "ROBOT_IP",
    "127.0.0.1" if ROBOT_MODE == "simulation" else "192.168.1.50",
)
ROBOT_PORT = int(os.getenv("ROBOT_PORT", "8088"))
ROBOT_DEFAULT_SPEED = int(os.getenv("ROBOT_DEFAULT_SPEED", "200"))
ROBOT_GESTURE_PATH = os.getenv("ROBOT_GESTURE_PATH", "/manual/gesture").strip() or "/manual/gesture"
ROBOT_CAMERA_URL = os.getenv("ROBOT_CAMERA_URL", "").strip()
OBSTACLE_STOP_DISTANCE_CM = float(os.getenv("OBSTACLE_STOP_DISTANCE_CM", "15.0"))


def get_robot_base_url() -> str:
    """Return the active DAMAN robot or mock BridgeServer base URL."""
    return f"http://{ROBOT_IP}:{ROBOT_PORT}"
