"""
Optional ROS LiDAR (905 nm, 270 deg) + Ultrasonic -> HTTP `/sensors/obstacle` helper
for the DAMAN robot's Linux ROS navigation system.

Run this on the DAMAN robot's Linux PC (or integrate `compute_sector_obstacle`
into your port-8088 BridgeServer) so `GET /sensors/obstacle` returns:
    {
        "blocked": bool,
        "front_distance_cm": float | null,
        "left_clear": bool,
        "right_clear": bool,
        "sensor": "ros_lidar_270"
    }
"""

from __future__ import annotations

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Dict, List, Optional


def compute_sector_obstacle(
    ranges: List[float],
    angle_min_rad: float,
    angle_increment_rad: float,
    stop_distance_cm: float = 65.0,
    side_clear_cm: float = 75.0,
    ultrasonic_cm: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute front/left/right obstacle clearance from a ROS LaserScan + ultrasonic reading."""
    front_min_cm: Optional[float] = ultrasonic_cm if (ultrasonic_cm is not None and ultrasonic_cm > 0) else None
    left_clear = True
    right_clear = True

    for idx, dist_m in enumerate(ranges):
        if dist_m is None or math.isnan(dist_m) or math.isinf(dist_m) or dist_m <= 0.05:
            continue
        dist_cm = dist_m * 100.0
        deg = math.degrees(angle_min_rad + idx * angle_increment_rad)
        if abs(deg) <= 35.0:
            if front_min_cm is None or dist_cm < front_min_cm:
                front_min_cm = round(dist_cm, 1)
        elif 35.0 < deg <= 110.0 and dist_cm < side_clear_cm:
            left_clear = False
        elif -110.0 <= deg < -35.0 and dist_cm < side_clear_cm:
            right_clear = False

    blocked = front_min_cm is not None and front_min_cm < stop_distance_cm
    return {
        "blocked": blocked,
        "front_distance_cm": round(front_min_cm, 1) if front_min_cm is not None else None,
        "left_clear": left_clear,
        "right_clear": right_clear,
        "sensor": "ros_lidar_270",
    }


def main() -> None:
    try:
        import rospy  # type: ignore
        from sensor_msgs.msg import LaserScan  # type: ignore
    except ImportError as exc:
        raise SystemExit("Run this script inside the DAMAN Linux ROS environment (rospy required).") from exc

    lock = threading.Lock()
    latest: Dict[str, Any] = {
        "blocked": False,
        "front_distance_cm": None,
        "left_clear": True,
        "right_clear": True,
        "sensor": "ros_lidar_270",
    }

    def on_scan(msg: Any) -> None:
        reading = compute_sector_obstacle(
            ranges=list(msg.ranges),
            angle_min_rad=float(msg.angle_min),
            angle_increment_rad=float(msg.angle_increment),
        )
        with lock:
            latest.update(reading)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?")[0] != "/sensors/obstacle":
                self.send_response(404)
                self.end_headers()
                return
            with lock:
                body = json.dumps(latest).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    rospy.init_node("daman_obstacle_http_bridge", anonymous=True)
    rospy.Subscriber("/scan", LaserScan, on_scan, queue_size=1)
    server = HTTPServer(("0.0.0.0", 8089), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    rospy.spin()


if __name__ == "__main__":
    main()
