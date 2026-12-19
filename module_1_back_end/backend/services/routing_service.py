import heapq
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Locate campus_map.json (legacy fallback) and canonical map_geometry.json (aligned with 3D map)
DATA_DIR = Path(__file__).parent.parent / "knowledge_base" / "data"
MAP_FILE = DATA_DIR / "campus_map.json"
GEOMETRY_FILE = DATA_DIR / "map_geometry.json"


def _js_round(value: float) -> int:
    """Round non-negative numbers half-up to match JavaScript Math.round."""
    return int(math.floor(value + 0.5))


class RoutingService:
    def __init__(self):
        self.nodes: Dict[str, dict] = {}
        self.graph: Dict[str, list] = {}
        self.pct_to_meters: float = 1.45
        self.vertical_meters_per_floor: float = 6.5
        self.corridor_nodes: Dict[str, dict] = {}
        self.corridor_adj: Dict[str, List[Tuple[str, float]]] = {}
        self.stairway_nodes: List[dict] = []
        self.geo_locations: Dict[str, dict] = {}
        self.load_map()

    def load_map(self):
        """Loads canonical 3D map geometry (primary) and campus_map.json (fallback)."""
        if not MAP_FILE.exists():
            raise FileNotFoundError(f"Map file not found at {MAP_FILE}")

        with open(MAP_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        # Legacy graph for fallback node IDs
        for node in data.get("nodes", []):
            self.nodes[node["id"]] = node
            self.graph[node["id"]] = []

        for edge in data.get("edges", []):
            src = edge["source"]
            tgt = edge["target"]
            dist = edge.get("distance", 1)
            inst = edge.get("instruction", "Proceed.")
            self.graph[src].append((tgt, dist, inst))
            self.graph[tgt].append((src, dist, inst))

        # Canonical 3D map geometry (shared with ftmk_map.html)
        if GEOMETRY_FILE.exists():
            with open(GEOMETRY_FILE, "r", encoding="utf-8") as f:
                geo = json.load(f)
            self.pct_to_meters = float(geo.get("pct_to_meters", 1.45))
            self.vertical_meters_per_floor = float(geo.get("vertical_meters_per_floor", 6.5))
            self.corridor_nodes = geo.get("corridor_nodes", {})
            self.stairway_nodes = geo.get("stairway_nodes", [])
            self.geo_locations = geo.get("locations", {})
            self.corridor_adj = {nid: [] for nid in self.corridor_nodes}
            for u, v in geo.get("corridor_edges", []):
                nu = self.corridor_nodes.get(u)
                nv = self.corridor_nodes.get(v)
                if nu and nv:
                    w = math.hypot(nu["x"] - nv["x"], nu["y"] - nv["y"])
                    self.corridor_adj[u].append((v, w))
                    self.corridor_adj[v].append((u, w))

    def _shortest_corridor_path(self, start_key: str, end_key: str) -> List[str]:
        """Dijkstra shortest path on CORRIDOR_NODES matching ftmk_map.html."""
        if start_key not in self.corridor_nodes or end_key not in self.corridor_nodes:
            return []
        if start_key == end_key:
            return [start_key]

        dist: Dict[str, float] = {k: float("inf") for k in self.corridor_nodes}
        prev: Dict[str, Optional[str]] = {}
        visited = set()
        dist[start_key] = 0.0

        while True:
            u = None
            best = float("inf")
            for k in self.corridor_nodes:
                if k not in visited and dist[k] < best:
                    best = dist[k]
                    u = k
            if u is None or u == end_key:
                break
            visited.add(u)
            for nxt, w in self.corridor_adj.get(u, []):
                alt = dist[u] + w
                if alt < dist[nxt]:
                    dist[nxt] = alt
                    prev[nxt] = u

        if end_key not in prev:
            return []
        path: List[str] = []
        curr: Optional[str] = end_key
        while curr is not None:
            path.insert(0, curr)
            curr = prev.get(curr)
        return path

    def _measure_corridor_pct(self, node_ids: List[str]) -> float:
        total = 0.0
        for i in range(1, len(node_ids)):
            a = self.corridor_nodes.get(node_ids[i - 1])
            b = self.corridor_nodes.get(node_ids[i])
            if a and b:
                total += math.hypot(b["x"] - a["x"], b["y"] - a["y"])
        return total

    @staticmethod
    def _measure_points_pct(pts: List[Tuple[float, float]]) -> float:
        total = 0.0
        for i in range(1, len(pts)):
            total += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
        return total

    @staticmethod
    def _format_bridge_label(node_id: str, raw_label: str, floor: int) -> str:
        """Return floor-accurate bridge/walkway descriptions for chatbot directions."""
        if node_id == "RW_BRIDGE_UPPER":
            by_floor = {
                1: "Right Wing Connecting Walkway (Block B ↔ Block C)",
                2: "Right Wing Upper Bridge (AI Lab 3 ↔ Database Lab 3)",
                3: "Right Wing Upper Bridge (SKK Lab ↔ Systems & Hardware Lab)",
                4: "Right Wing Upper Bridge (AdViT Lab ↔ Programming Lab 3)",
            }
            return by_floor.get(floor, raw_label)
        if node_id == "LW_BRIDGE_UPPER":
            by_floor = {
                1: "Left Wing Connecting Walkway (Block D ↔ Block E)",
                2: "Left Wing Skybridge (CLeaR Room ↔ Cybersecurity Competence Center)",
                3: "Left Wing Skybridge (Multimedia Lab 4 ↔ Wireless Lab)",
                4: "Left Wing Upper Skybridge",
            }
            return by_floor.get(floor, raw_label)
        return raw_label

    @classmethod
    def _format_corridor_label(cls, node_id: str, raw_label: str, floor: int) -> str:
        """Clean cross-floor parentheticals and remove lift mentions in stair-prioritized steps."""
        if node_id == "HUB_A_LIFT":
            return "Block A Central Stairs"
        if "_BRIDGE_" in node_id:
            return cls._format_bridge_label(node_id, raw_label, floor)
        # Remove multi-floor room lists in parentheses so Level 3 directions don't mention Level 1/2/4 rooms
        idx = raw_label.find(" (")
        return raw_label[:idx] if idx > 0 else raw_label

    def _build_corridor_walk_segments(
        self,
        node_seq: List[str],
        floor: int,
        building: str,
        step_prefix: str = "",
    ) -> List[Dict[str, Any]]:
        """Convert corridor node sequence into WALK and BRIDGE steps with exact segment meters."""
        if not node_seq:
            return []

        segments: List[Dict[str, Any]] = []
        walk_dist_pct = 0.0
        walk_end_node = node_seq[0]

        for i in range(1, len(node_seq)):
            u_id = node_seq[i - 1]
            v_id = node_seq[i]
            nu = self.corridor_nodes[u_id]
            nv = self.corridor_nodes[v_id]
            seg_pct = math.hypot(nv["x"] - nu["x"], nv["y"] - nu["y"])

            if "_BRIDGE_" in v_id:
                bridge_label = self._format_bridge_label(v_id, nv["label"], floor)
                if walk_dist_pct > 0:
                    walk_title = self._format_corridor_label(
                        walk_end_node, self.corridor_nodes[walk_end_node]["label"], floor
                    )
                    segments.append({
                        "node_id": walk_end_node,
                        "type": "WALK",
                        "title": walk_title,
                        "instruction": f"Walk along the Level {floor} corridor toward {bridge_label}.",
                        "building": building,
                        "floor": floor,
                        "raw_meters": walk_dist_pct * self.pct_to_meters,
                        "landmark": f"Follow the main corridor along {building}, Level {floor}.",
                    })
                    walk_dist_pct = 0.0
                segments.append({
                    "node_id": v_id,
                    "type": "BRIDGE",
                    "title": bridge_label,
                    "instruction": f"Cross {bridge_label} on Level {floor}.",
                    "building": building,
                    "floor": floor,
                    "raw_meters": seg_pct * self.pct_to_meters,
                    "landmark": f"Follow the covered inter-block walkway/bridge ({bridge_label}) on Level {floor}.",
                })
                walk_end_node = v_id
            else:
                walk_dist_pct += seg_pct
                walk_end_node = v_id

        if walk_dist_pct > 0:
            end_label = self._format_corridor_label(
                walk_end_node, self.corridor_nodes[walk_end_node]["label"], floor
            )
            segments.append({
                "node_id": walk_end_node,
                "type": "WALK",
                "title": end_label,
                "instruction": f"{step_prefix}Follow the Level {floor} corridor toward {end_label}.",
                "building": building,
                "floor": floor,
                "raw_meters": walk_dist_pct * self.pct_to_meters,
                "landmark": f"Follow the corridor along {building}, Level {floor}.",
            })

        return segments

    def _get_geometry_route(self, start_id: str, destination_id: str) -> dict:
        """Compute route using canonical 3D map geometry (matches ftmk_map.html 100%)."""
        orig = self.geo_locations[start_id]
        dest = self.geo_locations[destination_id]

        start_wp = orig.get("start_wp", orig["wp"])
        start_x = float(orig.get("start_x", orig["x"]))
        start_y = float(orig.get("start_y", orig["y"]))
        start_direct = bool(orig.get("start_direct", False))
        start_floor = int(orig["floor"])
        start_bld = orig.get("building", "FTMK")
        start_name = orig.get("name", start_id)

        dest_wp = dest["wp"]
        dest_x = float(dest["x"])
        dest_y = float(dest["y"])
        dest_floor = int(dest["floor"])
        dest_bld = dest.get("building", "FTMK")
        dest_name = dest.get("name", destination_id)

        same_floor = (start_floor == dest_floor)
        floor_diff = abs(dest_floor - start_floor)

        via_node: Optional[str] = None
        via_label: Optional[str] = None

        if not same_floor and self.stairway_nodes:
            tiers = (
                [st for st in self.stairway_nodes if st.get("tier") == 1],
                [st for st in self.stairway_nodes if st.get("tier") != 1],
            )
            for tier_nodes in tiers:
                if via_node:
                    break
                best_cost = float("inf")
                for st in tier_nodes:
                    st_node = st["node"]
                    leg1 = self._shortest_corridor_path(start_wp, st_node)
                    leg2 = self._shortest_corridor_path(st_node, dest_wp)
                    if not leg1 or not leg2:
                        continue
                    cost = self._measure_corridor_pct(leg1) + self._measure_corridor_pct(leg2)
                    if cost < best_cost - 1e-6:
                        best_cost = cost
                        via_node = st_node
                        via_label = st["label"]

        raw_steps: List[Dict[str, Any]] = []
        used_nodes: List[str] = []

        if same_floor:
            node_seq = self._shortest_corridor_path(start_wp, dest_wp)
            if not node_seq:
                return {"error": "No valid path found (disconnected route)."}
            used_nodes = node_seq
            corridor_pts = [(self.corridor_nodes[n]["x"], self.corridor_nodes[n]["y"]) for n in node_seq]
            if start_direct:
                pts = corridor_pts + [(dest_x, dest_y)]
                entry_raw = 0.0
            else:
                pts = [(start_x, start_y)] + corridor_pts + [(dest_x, dest_y)]
                entry_raw = math.hypot(corridor_pts[0][0] - start_x, corridor_pts[0][1] - start_y) * self.pct_to_meters
            total_dist_pct = self._measure_points_pct(pts)

            raw_steps.append({
                "node_id": start_wp,
                "type": "START",
                "title": start_name,
                "instruction": f"Start from {start_name} ({start_bld}, Level {start_floor}) and enter the corridor.",
                "building": start_bld,
                "floor": start_floor,
                "raw_meters": entry_raw,
                "landmark": f"Start from {start_name} heading toward {self._format_corridor_label(start_wp, self.corridor_nodes[start_wp]['label'], start_floor)}.",
            })
            raw_steps.extend(self._build_corridor_walk_segments(node_seq, start_floor, start_bld))
            exit_raw = math.hypot(dest_x - corridor_pts[-1][0], dest_y - corridor_pts[-1][1]) * self.pct_to_meters
            raw_steps.append({
                "node_id": destination_id,
                "type": "ARRIVE",
                "title": dest_name,
                "instruction": f"Arrive at {dest_name} ({dest_bld}, Level {dest_floor}).",
                "building": dest_bld,
                "floor": dest_floor,
                "raw_meters": exit_raw,
                "landmark": f"Look for the room nameplate: {dest_name} ({dest_bld}, Level {dest_floor}).",
            })
        else:
            if not via_node or not via_label:
                return {"error": "No valid stairwell route found."}
            origin_nodes = self._shortest_corridor_path(start_wp, via_node)
            dest_nodes = self._shortest_corridor_path(via_node, dest_wp)
            if not origin_nodes or not dest_nodes:
                return {"error": "No valid path found (disconnected route)."}
            used_nodes = origin_nodes + dest_nodes

            orig_corridor_pts = [(self.corridor_nodes[n]["x"], self.corridor_nodes[n]["y"]) for n in origin_nodes]
            dest_corridor_pts = [(self.corridor_nodes[n]["x"], self.corridor_nodes[n]["y"]) for n in dest_nodes]

            if start_direct:
                start_pts = orig_corridor_pts
                entry_raw = 0.0
            else:
                start_pts = [(start_x, start_y)] + orig_corridor_pts
                entry_raw = math.hypot(orig_corridor_pts[0][0] - start_x, orig_corridor_pts[0][1] - start_y) * self.pct_to_meters

            dest_pts = dest_corridor_pts + [(dest_x, dest_y)]
            total_dist_pct = self._measure_points_pct(start_pts) + self._measure_points_pct(dest_pts)

            raw_steps.append({
                "node_id": start_wp,
                "type": "START",
                "title": start_name,
                "instruction": f"Start from {start_name} ({start_bld}, Level {start_floor}) toward {via_label}.",
                "building": start_bld,
                "floor": start_floor,
                "raw_meters": entry_raw,
                "landmark": f"Start from {start_name} heading toward {via_label}.",
            })
            raw_steps.extend(self._build_corridor_walk_segments(origin_nodes, start_floor, start_bld))

            direction_word = "up" if dest_floor > start_floor else "down"
            raw_steps.append({
                "node_id": via_node,
                "type": "STAIRS",
                "title": via_label,
                "instruction": f"Take {via_label} {direction_word} from Level {start_floor} to Level {dest_floor}.",
                "building": start_bld,
                "floor": dest_floor,
                "raw_meters": floor_diff * self.vertical_meters_per_floor,
                "landmark": f"Look for {via_label} signboard (Level {start_floor} to Level {dest_floor}).",
            })

            raw_steps.extend(self._build_corridor_walk_segments(dest_nodes, dest_floor, dest_bld))
            exit_raw = math.hypot(dest_x - dest_corridor_pts[-1][0], dest_y - dest_corridor_pts[-1][1]) * self.pct_to_meters
            raw_steps.append({
                "node_id": destination_id,
                "type": "ARRIVE",
                "title": dest_name,
                "instruction": f"Arrive at {dest_name} ({dest_bld}, Level {dest_floor}).",
                "building": dest_bld,
                "floor": dest_floor,
                "raw_meters": exit_raw,
                "landmark": f"Look for the room nameplate: {dest_name} ({dest_bld}, Level {dest_floor}).",
            })

        vertical_meters = floor_diff * self.vertical_meters_per_floor
        total_distance = _js_round(total_dist_pct * self.pct_to_meters + vertical_meters)
        est_seconds = _js_round(total_distance / 0.55 + (18 if floor_diff > 0 else 0))
        estimated_minutes = 0 if total_distance == 0 else max(1, _js_round(est_seconds / 60.0))

        # Distribute integer distances so step distances sum cleanly to total_distance
        step_distances = [_js_round(s["raw_meters"]) for s in raw_steps]
        diff = total_distance - sum(step_distances)
        if step_distances and diff != 0:
            if step_distances[-1] + diff >= 0:
                step_distances[-1] += diff
            else:
                largest_idx = max(range(len(step_distances)), key=lambda i: step_distances[i])
                step_distances[largest_idx] = max(0, step_distances[largest_idx] + diff)

        steps: List[Dict[str, Any]] = []
        instructions: List[str] = []
        for idx, s in enumerate(raw_steps):
            instructions.append(s["instruction"])
            steps.append({
                "step_number": idx + 1,
                "node_id": s["node_id"],
                "type": s["type"],
                "title": s["title"],
                "instruction": s["instruction"],
                "building": s["building"],
                "floor": s["floor"],
                "distance_meters": step_distances[idx],
                "landmark": s["landmark"],
                "image": f"{s['node_id'].lower()}.jpg",
            })

        bridge_crossings: List[str] = []
        for nid in used_nodes:
            if "_BRIDGE_" in nid and nid in self.corridor_nodes:
                lbl = self.corridor_nodes[nid]["label"]
                if lbl not in bridge_crossings:
                    bridge_crossings.append(lbl)

        return {
            "status": "success",
            "start": start_name,
            "destination": dest_name,
            "total_distance": total_distance,
            "estimated_minutes": estimated_minutes,
            "estimated_seconds": est_seconds,
            "via_node": via_node,
            "via_label": via_label,
            "bridge_crossings": bridge_crossings,
            "route_mode": "STAIRS",
            "path_ids": [start_id] + used_nodes + [destination_id],
            "instructions": instructions,
            "steps": steps,
        }

    def get_shortest_route(self, start_id: str, destination_id: str) -> dict:
        """
        Calculates the shortest stair-prioritized route using canonical 3D map geometry
        (falling back to campus_map.json for raw internal graph nodes).
        """
        if start_id == destination_id:
            return {"error": "Start and destination cannot be the same."}

        if start_id in self.geo_locations and destination_id in self.geo_locations and self.corridor_nodes:
            return self._get_geometry_route(start_id, destination_id)

        if start_id not in self.graph or destination_id not in self.graph:
            return {"error": f"Invalid location ID. Check that '{start_id}' and '{destination_id}' exist in campus_map.json"}

        # Fallback: Dijkstra on legacy campus_map.json
        queue = [(0, start_id, [])]
        visited = set()
        min_distances = {start_id: 0}

        while queue:
            current_dist, current_node, path = heapq.heappop(queue)

            if current_node in visited:
                continue
            visited.add(current_node)

            path = path + [current_node]

            if current_node == destination_id:
                return self._build_route_response(path, current_dist)

            for neighbor, weight, _ in self.graph[current_node]:
                if neighbor not in visited:
                    new_dist = current_dist + weight
                    if new_dist < min_distances.get(neighbor, float('inf')):
                        min_distances[neighbor] = new_dist
                        heapq.heappush(queue, (new_dist, neighbor, path))

        return {"error": "No valid path found (disconnected route)."}

    def _classify_step_type(self, idx: int, total_hops: int, u: str, v: str, u_node: dict, v_node: dict) -> str:
        """Classify a route hop into START, WALK, STAIRS, BRIDGE, or ARRIVE."""
        if idx == total_hops - 1:
            return "ARRIVE"
        if u_node.get("floor") != v_node.get("floor") or ("STAIRS" in u and "CORRIDOR" in v):
            return "STAIRS"
        if "BRIDGE" in v or "BRIDGE" in u or u_node.get("building") != v_node.get("building"):
            return "BRIDGE"
        if idx == 0:
            return "START"
        return "WALK"

    @staticmethod
    def _normalize_step_instruction(inst: str, u_node: dict, v_node: dict, step_type: str) -> str:
        """Ensure reverse-edge stairs/level instructions accurately reflect up vs down."""
        u_flr = u_node.get("floor")
        v_flr = v_node.get("floor")
        if step_type == "STAIRS" and isinstance(u_flr, int) and isinstance(v_flr, int) and u_flr != v_flr:
            if v_flr > u_flr:
                return f"Take the stairs up from Level {u_flr} to Level {v_flr}."
            else:
                return f"Take the stairs down from Level {u_flr} to Level {v_flr}."
        return inst

    @staticmethod
    def _build_step_landmark(u_node: dict, v_node: dict, step_type: str) -> str:
        """Provide a clear visual landmark cue for the step checkpoint."""
        v_bld = v_node.get("building", "FTMK")
        v_flr = v_node.get("floor", 1)
        v_name = v_node.get("name", "checkpoint")
        if step_type == "STAIRS":
            return f"Look for the {v_bld} stairwell signboard (Level {u_node.get('floor', 1)} to Level {v_flr})."
        if step_type == "BRIDGE":
            return f"Follow the covered inter-block walkway/bridge into {v_bld}, Level {v_flr}."
        if step_type == "ARRIVE":
            return f"Look for the room nameplate: {v_name} ({v_bld}, Level {v_flr})."
        if step_type == "START":
            return f"Start from {u_node.get('name', 'Starting Point')} heading toward {v_name}."
        return f"Follow the main corridor along {v_bld}, Level {v_flr}."

    def _build_route_response(self, path: list, total_distance: int) -> dict:
        """Translates the node path into human-readable instructions and structured flowchart steps."""
        instructions = []
        steps = []
        total_hops = len(path) - 1

        for i in range(total_hops):
            u = path[i]
            v = path[i + 1]
            u_node = self.nodes.get(u, {"id": u, "name": u, "building": "FTMK", "floor": 1})
            v_node = self.nodes.get(v, {"id": v, "name": v, "building": "FTMK", "floor": 1})

            edge_weight = 0
            raw_inst = "Proceed along the route."
            for neighbor, weight, inst in self.graph[u]:
                if neighbor == v:
                    edge_weight = weight
                    raw_inst = inst
                    break

            step_type = self._classify_step_type(i, total_hops, u, v, u_node, v_node)
            step_inst = self._normalize_step_instruction(raw_inst, u_node, v_node, step_type)
            instructions.append(step_inst)

            steps.append({
                "step_number": i + 1,
                "node_id": v,
                "type": step_type,
                "title": v_node.get("name", v),
                "instruction": step_inst,
                "building": v_node.get("building", "FTMK"),
                "floor": v_node.get("floor", 1),
                "distance_meters": edge_weight,
                "landmark": self._build_step_landmark(u_node, v_node, step_type),
                "image": f"{v.lower()}.jpg",
            })

        estimated_minutes = max(1, round(total_distance / 65)) if total_distance > 30 else 1

        return {
            "status": "success",
            "start": self.nodes[path[0]]["name"],
            "destination": self.nodes[path[-1]]["name"],
            "total_distance": total_distance,
            "estimated_minutes": estimated_minutes,
            "path_ids": path,
            "instructions": instructions,
            "steps": steps,
        }
