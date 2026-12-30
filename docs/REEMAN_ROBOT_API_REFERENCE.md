# Reeman Bigman Robot (`http://192.168.0.238/`) — API & Offline Simulation Reference

Extracted live from the physical robot at `http://192.168.0.238/` (`ROBOT SLAM` / `@reeman`) so you can develop, test, and simulate at home without needing the physical robot online.

---

## 1. Robot Identity & Hardware Snapshot

| Field | Value | Source Endpoint |
|---|---|---|
| **Hostname** | `rmb101a-251023-008-002` | `GET /reeman/hostname` |
| **Firmware Version** | `RMB101-ROS-I5-B2.2.8G` | `GET /reeman/current_version` |
| **Current Map ID** | `930c2eae70c88bda60ccda4b782efa0e` (`320 × 224` PNG) | `GET /reeman/current_map`, `GET /reeman/history_map` |
| **Current Mode** | `2` (`Navi mode`; `1` = `Build mode`) | `GET /reeman/get_mode` |
| **Movebase Status** | `4` | `GET /reeman/movebase_status` |
| **Base Serial** | `/dev/ttyS0` @ `57600` baud | `GET /reeman/config` |
| **Android Serial** | `/dev/ttyS1` @ `115200` baud | `GET /reeman/config` |
| **RFID Serial** | `/dev/ttyS6` @ `57600` baud | `GET /reeman/config` |

---

## 2. Saved Map Positions & Zones (Live Snapshot)

### Named Positions (`GET /reeman/android_target`)
Format: `[x_meters, y_meters, theta_deg]`
```json
{
  "Point_A": ["0.56", "4.14", "-86.23"],
  "Point_b": ["0.84", "0.83", "-85.90"],
  "Point_c": ["0.28", "-2.99", "12.78"],
  "charging_pile": ["-1.04", "5.57", "-81.58"]
}
```

### Special Speed Zone (`GET /reeman/special_polygon`)
```json
{
  "polygons": [
    {
      "name": "laju",
      "speed": 0.8,
      "polygon": [
        [6.099052825257967, 0.8168018309295473],
        [6.434560398974423, -0.31753387969037483],
        [8.160029662251912, -0.013980162799061446],
        [7.904404902225803, 1.136333085690934],
        [6.099052825257967, 0.8168018309295473]
      ]
    }
  ]
}
```

---

## 3. GET Telemetry Endpoints

| Endpoint | Purpose | Sample Response |
|---|---|---|
| `GET /reeman/pose` | Live robot pose `(x, y, theta_rad)` | `{"x":-2.955368,"y":4.839458,"theta":-0.497742}` |
| `GET /reeman/base_encode` | Battery %, charging state, E-stop | `{"battery":52,"chargeFlag":1,"emergencyButton":0}` |
| `GET /reeman/get_mode` | Current SLAM mode (`1`=Build, `2`=Navi) | `{"mode":2}` |
| `GET /reeman/current_map` | Active map hash | `{"name":"930c2eae70c88bda60ccda4b782efa0e"}` |
| `GET /reeman/history_map` | List of saved maps + base64 PNG | `{"maps":[{"name":"...","alias":"","map":{"width":320,"height":224,"image_url":"data:image/png;base64,..."}}]}` |
| `GET /reeman/android_target` | Saved named positions & `charging_pile` | See Section 2 |
| `GET /reeman/movebase_status` | ROS `move_base` status code | `{"status":4}` |
| `GET /reeman/imu` | IMU readings | `{"a":0,"g":0}` |
| `GET /reeman/system_info` | CPU / RAM usage on robot base | `{"cpu_percent":34.07,"memory_percent":22.32,...}` |
| `GET /reeman/navi_routes` | Saved navigation routes | `{}` |
| `GET /reeman/restrict_layer` | Virtual wall coordinates | `{"coordinates":[[3.51,-0.44],...]}` |
| `GET /reeman/special_polygon` | Speed zones | See Section 2 |
| `GET /reeman/polygons` | Work/special polygons | `{"polygons":null}` |
| `GET /reeman/laser` | Live 2D LiDAR scan | Laser scan JSON |
| `GET /reeman/global_plan` | Active global path | Path points |
| `GET /reeman/local_plan` | Active local planner path | Path points |

---

## 4. POST Control & Mapping Endpoints

### Movement (Manual Joystick / Teleop)
- **`POST /cmd/speed`**
  - Forward: `{"vx": 0.3, "vth": 0}` (or `0.5`)
  - Backward: `{"vx": -0.3, "vth": 0}` (or `-0.5`)
  - Turn Left: `{"vx": 0, "vth": 0.5}`
  - Turn Right: `{"vx": 0, "vth": -0.5}`
  - Stop: `{"vx": 0, "vth": 0}`

### Navigation & Relocalization
- **`POST /cmd/nav`** — Navigate to coordinates: `{"x": 0.56, "y": 4.14, "theta": -1.505}` (radians)
- **`POST /cmd/cancel_goal`** — Cancel current navigation goal: `{}`
- **`POST /cmd/resume_nav`** — Resume paused navigation: `{}`
- **`POST /cmd/reloc_pose`** — Relocalize robot on map: `{"x": <float>, "y": <float>, "theta": <rad>}`
- **`POST /cmd/nav_list`** — Multi-point navigation list
- **`POST /cmd/navi_route`** — Navigate along a named route

### Charging & Auto-Docking
- **`POST /cmd/charge`**
  - Navigate to `charging_pile` and dock: `{"type": 1, "point": "charging_pile"}`
  - Direct dock when near charger: `{"type": 0, "point": "charging_pile"}`

### Cruise / Patrol
- **`POST /cmd/cruise_start`** — Start patrol cruise
- **`POST /cmd/cruise_pause`** — Pause patrol cruise
- **`POST /cmd/cruise_resume`** — Resume patrol cruise
- **`POST /cmd/cruise_stop`** — Stop patrol cruise
- **`POST /cmd/save_routes`** — Save patrol routes

### Mapping & Map Management
- **`POST /cmd/set_mode`** — `{"mode": 1}` (`Build mode` / mapping) or `{"mode": 2}` (`Navi mode`)
- **`POST /cmd/save_map`** — `{}` (save current SLAM map)
- **`POST /cmd/apply_map`** — `{"name": "<map_id>"}` (load saved map)
- **`POST /cmd/delete_map`** — `{"name": "<map_id>"}`
- **`POST /cmd/rename_map`** — Rename a saved map
- **`POST /cmd/android_target`** — Save/update named positions (`Point_A`, `charging_pile`, etc.)
- **`POST /cmd/restrict_layer`** — Save virtual walls
- **`POST /cmd/special_polygon`** — Save speed zones (`{"polygons": [...]}`)
- **`POST /cmd/nav_max_vel_x_config`** — Set global navigation max linear velocity (`{"max_vel": <float>}`, read back from `GET /reeman/config` → `navigation.max_vel_x`; verified live on `RMB101-ROS-I5-B2.2.8G`)

---

## 5. Offline Home Simulation Guide

You can simulate the Reeman robot at home in two ways:

### Option A: Use the Existing Backend Simulation Mode
In PowerShell from the repo root:
```powershell
$env:ROBOT_MODE = "simulation"
$env:ROBOT_IP = "127.0.0.1"
$env:ROBOT_PORT = "8088"
python scripts/run_backend.py
```

### Option B: Mock Reeman Server (Drop-in Replacement for `http://192.168.0.238/`)
Run a quick local Python FastAPI mock on port `8080` (or `80`) implementing:
- `GET /reeman/pose` → returns simulated `x, y, theta` (updated when `POST /cmd/speed` or `POST /cmd/nav` is called)
- `GET /reeman/base_encode` → returns `{"battery": 52, "chargeFlag": 0, "emergencyButton": 0}` (set `battery` to `8` to test `< 10%` auto-return-to-charger!)
- `POST /cmd/speed` → updates simulated velocity & pose
- `POST /cmd/charge` → moves simulated pose back to `(-1.04, 5.57)` (`charging_pile`) and sets `chargeFlag: 1`
- `GET /reeman/android_target` → returns the saved positions above

Then point the Admin App (**URL → Robot Bridge Control URL**) to `http://<YOUR_PC_IP>:8080` to test teleop, Mini-Map pose, **⚡ Charge**, and `< 10%` auto-return from home.
