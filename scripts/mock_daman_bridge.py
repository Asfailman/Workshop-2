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
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

VALID_COMMANDS = ("forward", "backward", "left", "right", "stop")
LINEAR_MIN_CM = 2
LINEAR_MAX_CM = 50
TURN_MIN_DEG = 1
TURN_MAX_DEG = 90
SPEED_MIN = 1
SPEED_MAX = 600


class ManualBaseRequest(BaseModel):
    command: str = Field(..., description="Movement command: forward, backward, left, right, stop")
    amount: int = Field(default=0, description="Distance in cm (2..50) or turn angle in degrees (1..90)")
    speed: int = Field(default=200, description="Motor speed parameter (1..600)")


class EStopRequest(BaseModel):
    active: bool = Field(default=True, description="True to engage E-stop, False to release")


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
    trail: List[Dict[str, float]] = field(default_factory=lambda: [{"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}])
    command_history: List[Dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            self.x_m = 0.0
            self.y_m = 0.0
            self.heading_deg = 0.0
            self.total_distance_m = 0.0
            self.estop_active = False
            self.last_command = None
            self.trail = [{"x_m": 0.0, "y_m": 0.0, "heading_deg": 0.0}]
            self.command_history = []
            return self._snapshot_locked()

    def set_estop(self, active: bool) -> Dict[str, Any]:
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

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> Dict[str, Any]:
        return {
            "mode": "SIMULATION",
            "estop_active": self.estop_active,
            "last_command": self.last_command,
            "pose": {
                "x_m": round(self.x_m, 4),
                "y_m": round(self.y_m, 4),
                "heading_deg": round(self.heading_deg, 2),
            },
            "total_distance_m": round(self.total_distance_m, 4),
            "command_count": len(self.command_history),
            "trail": list(self.trail),
            "command_history": list(self.command_history[-100:]),
        }


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>DAMAN Robot Simulator (Port 8088)</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 20px; }
    .wrap { max-width: 1020px; margin: 0 auto; display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px; }
    .card { background: #1e293b; border-radius: 12px; padding: 16px; border: 1px solid #334155; }
    h1 { margin: 0 0 8px 0; font-size: 20px; color: #38bdf8; }
    .meta { font-size: 13px; color: #94a3b8; margin-bottom: 12px; }
    canvas { width: 100%; height: 420px; background: #020617; border-radius: 8px; border: 1px solid #334155; }
    .btns { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
    button { background: #0284c7; color: #fff; border: none; border-radius: 6px; padding: 8px 12px; cursor: pointer; font-weight: 600; }
    button.danger { background: #dc2626; }
    button.secondary { background: #475569; }
    pre { background: #020617; padding: 10px; border-radius: 8px; max-height: 360px; overflow-y: auto; font-size: 12px; }
    .stat { font-size: 14px; margin: 4px 0; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>DAMAN Base Simulator (Mock BridgeServer :8088)</h1>
      <div class="meta">Listening on <code>POST /manual/base</code> | Safe limits: 2–50 cm, 1–90 deg, speed 1–600</div>
      <canvas id="simCanvas" width="540" height="420"></canvas>
      <div class="btns">
        <button onclick="sendMove('forward', 30)">Forward 30cm</button>
        <button onclick="sendMove('left', 90)">Left 90°</button>
        <button onclick="sendMove('right', 90)">Right 90°</button>
        <button onclick="sendMove('backward', 20)">Back 20cm</button>
        <button class="secondary" onclick="sendMove('stop', 0)">Stop</button>
        <button class="danger" onclick="toggleEstop()">Toggle E-Stop</button>
        <button class="secondary" onclick="resetSim()">Reset Pose</button>
      </div>
    </div>
    <div class="card">
      <h1>Live Telemetry</h1>
      <div class="stat" id="poseStat">Pose: x=0.00m, y=0.00m, heading=0.0°</div>
      <div class="stat" id="distStat">Total Distance: 0.00m | Commands: 0</div>
      <div class="stat" id="estopStat">E-Stop: OFF</div>
      <h2 style="font-size:15px;margin:14px 0 6px;">Command History (Latest 100)</h2>
      <pre id="historyLog">Waiting for commands...</pre>
    </div>
  </div>
  <script>
    let estop = false;
    async function sendMove(command, amount) {
      await fetch('/manual/base', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ command, amount, speed: 200 })
      });
      refresh();
    }
    async function resetSim() {
      await fetch('/sim/reset', { method: 'POST' });
      refresh();
    }
    async function toggleEstop() {
      await fetch('/sim/estop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active: !estop })
      });
      refresh();
    }
    function drawTrail(state) {
      const c = document.getElementById('simCanvas');
      const ctx = c.getContext('2d');
      ctx.clearRect(0, 0, c.width, c.height);
      const trail = state.trail || [{ x_m: 0, y_m: 0, heading_deg: 0 }];
      let minX = -2, maxX = 2, minY = -2, maxY = 2;
      for (const p of trail) {
        minX = Math.min(minX, p.x_m - 1);
        maxX = Math.max(maxX, p.x_m + 1);
        minY = Math.min(minY, p.y_m - 1);
        maxY = Math.max(maxY, p.y_m + 1);
      }
      const span = Math.max(maxX - minX, maxY - minY, 4);
      const scale = (Math.min(c.width, c.height) - 50) / span;
      const cx = (minX + maxX) / 2;
      const cy = (minY + maxY) / 2;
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

      ctx.strokeStyle = '#38bdf8';
      ctx.lineWidth = 3;
      ctx.beginPath();
      trail.forEach((p, idx) => {
        const [px, py] = toPx(p.x_m, p.y_m);
        if (idx === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      });
      ctx.stroke();

      const [rx, ry] = toPx(state.pose.x_m, state.pose.y_m);
      const rad = state.pose.heading_deg * Math.PI / 180;
      ctx.fillStyle = state.estop_active ? '#ef4444' : '#22c55e';
      ctx.beginPath(); ctx.arc(rx, ry, 7, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = '#f8fafc';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(rx, ry);
      ctx.lineTo(rx + Math.cos(rad) * 18, ry + Math.sin(rad) * 18);
      ctx.stroke();
    }
    async function refresh() {
      const res = await fetch('/sim/state');
      const s = await res.json();
      estop = s.estop_active;
      document.getElementById('poseStat').textContent =
        `Pose: x=${s.pose.x_m.toFixed(2)}m, y=${s.pose.y_m.toFixed(2)}m, heading=${s.pose.heading_deg.toFixed(1)}°`;
      document.getElementById('distStat').textContent =
        `Total Distance: ${s.total_distance_m.toFixed(2)}m | Commands: ${s.command_count}`;
      document.getElementById('estopStat').textContent = `E-Stop: ${s.estop_active ? 'ACTIVE' : 'OFF'}`;
      const lines = [...s.command_history].reverse().map(c =>
        `#${c.seq} ${c.command.toUpperCase()} amt=${c.executed_amount} spd=${c.executed_speed}${c.clamped ? ' (clamped)' : ''} -> (${c.pose.x_m}, ${c.pose.y_m}, ${c.pose.heading_deg}°)`
      );
      document.getElementById('historyLog').textContent = lines.length ? lines.join('\\n') : 'No commands executed yet.';
      drawTrail(s);
    }
    setInterval(refresh, 750);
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

    @app.get("/sim/state")
    async def get_sim_state():
        return sim_state.snapshot()

    @app.post("/sim/reset")
    async def reset_sim_state():
        return sim_state.reset()

    @app.post("/sim/estop")
    async def set_sim_estop(req: EStopRequest):
        return sim_state.set_estop(req.active)

    return app


app = create_mock_bridge_app()


if __name__ == "__main__":
    print("Starting DAMAN Mock BridgeServer on http://0.0.0.0:8088 (Dashboard: http://127.0.0.1:8088/) ...")
    uvicorn.run(app, host="0.0.0.0", port=8088)
