import json
import heapq
from pathlib import Path
from typing import Dict, Any

# Locate the campus_map.json file relative to this service file
MAP_FILE = Path(__file__).parent.parent / "knowledge_base" / "data" / "campus_map.json"

class RoutingService:
    def __init__(self):
        self.nodes: Dict[str, dict] = {}
        self.graph: Dict[str, list] = {}
        self.load_map()

    def load_map(self):
        """Loads the JSON map and builds an adjacency list graph."""
        if not MAP_FILE.exists():
            raise FileNotFoundError(f"Map file not found at {MAP_FILE}")
            
        with open(MAP_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        # 1. Map IDs to full node data (name, building, floor)
        for node in data.get("nodes", []):
            self.nodes[node["id"]] = node
            self.graph[node["id"]] = []

        # 2. Build adjacency list
        for edge in data.get("edges", []):
            src = edge["source"]
            tgt = edge["target"]
            dist = edge.get("distance", 1)
            inst = edge.get("instruction", "Proceed.")
            
            # Add forward edge
            self.graph[src].append((tgt, dist, inst))
            # Add reverse edge (assuming two-way walking paths)
            self.graph[tgt].append((src, dist, inst))

    def get_shortest_route(self, start_id: str, destination_id: str) -> dict:
        """
        Runs Dijkstra's algorithm to find the shortest path.
        Returns a dictionary with the route instructions or an error.
        """
        if start_id not in self.graph or destination_id not in self.graph:
            return {"error": f"Invalid location ID. Check that '{start_id}' and '{destination_id}' exist in campus_map.json"}

        if start_id == destination_id:
            return {"error": "Start and destination cannot be the same."}

        # Priority Queue: (total_distance, current_node, path_taken)
        queue = [(0, start_id, [])]
        visited = set()
        min_distances = {start_id: 0}

        while queue:
            current_dist, current_node, path = heapq.heappop(queue)

            if current_node in visited:
                continue
            visited.add(current_node)
            
            # Append current node to the path history
            path = path + [current_node]

            # If we reached the destination, build the response
            if current_node == destination_id:
                return self._build_route_response(path, current_dist)

            # Check neighbors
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