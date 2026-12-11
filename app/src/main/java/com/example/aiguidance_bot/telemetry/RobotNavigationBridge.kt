package com.example.aiguidance_bot.telemetry

import android.util.Log
import android.webkit.JavascriptInterface
import org.json.JSONObject

data class RouteTelemetrySnapshot(
    val distanceMeters: Double,
    val estimatedSeconds: Int,
    val waypointsCount: Int,
    val routeMode: String,
    val plannedCommands: List<DamanCommand>,
    val selectedPoint: PatrolMapPoint? = null
)

/**
 * Robot Telemetry Dispatcher:
 * Parses waypoint vectors (distance, heading, floor transitions) and plans DAMAN commands.
 */
class RobotNavigationBridge(
    private val onTelemetryDetailed: ((RouteTelemetrySnapshot) -> Unit)? = null,
    private val onTelemetryReceived: (distanceMeters: Double, estimatedSeconds: Int, waypointsCount: Int) -> Unit
) {
    @JavascriptInterface
    fun onRouteCalculated(payloadJson: String) {
        try {
            val routeData = JSONObject(payloadJson)

            // Extract core navigation metrics for the HUD and Robot dispatch
            val distanceMeters = routeData.optDouble("total_distance_meters", 0.0)
            val estimatedSeconds = routeData.optInt("estimated_escort_seconds", 0)
            val routeMode = routeData.optString("route_mode", "STAIRS")

            val destId = routeData.optString("destination_id", "")
            val destName = routeData.optString("destination_name", destId)
            val floorRaw = routeData.optString("floor", "Aras 1")
            val floorNum = Regex("\\d+").find(floorRaw)?.value?.toIntOrNull() ?: 1
            val targetCoords = routeData.optJSONObject("target_coordinates_pct")
            val selectedPoint = if (targetCoords != null && destName.isNotBlank()) {
                PatrolMapPoint(
                    label = destName,
                    xPct = targetCoords.optDouble("x", 0.0),
                    yPct = targetCoords.optDouble("y", 0.0),
                    floor = floorNum,
                    locationId = destId.ifBlank { null }
                )
            } else {
                null
            }

            // Extract detailed robot vectors (segment_distance_m, heading_deg)
            val robotWaypoints = routeData.optJSONArray("robot_waypoints")
            val waypointsCount = robotWaypoints?.length() ?: 0

            val segments = mutableListOf<WaypointSegment>()
            if (robotWaypoints != null) {
                for (i in 0 until robotWaypoints.length()) {
                    val item = robotWaypoints.optJSONObject(i) ?: continue
                    segments.add(
                        WaypointSegment(
                            nodeId = item.optString("node_id", "WP_$i"),
                            segmentDistanceM = item.optDouble("segment_distance_m", 0.0),
                            headingDeg = item.optDouble("heading_deg", 0.0)
                        )
                    )
                }
            }
            val plannedCommands = DamanWaypointPlanner.plan(segments)

            Log.d("RobotNavBridge", "Dispatching Robot...")
            Log.d("RobotNavBridge", "Total Distance: ${distanceMeters}m")
            Log.d("RobotNavBridge", "ETA: ${estimatedSeconds}s")
            Log.d("RobotNavBridge", "Segments to navigate: $waypointsCount")
            Log.d("RobotNavBridge", "Planned DAMAN commands: ${plannedCommands.size}")

            onTelemetryReceived(distanceMeters, estimatedSeconds, waypointsCount)
            onTelemetryDetailed?.invoke(
                RouteTelemetrySnapshot(
                    distanceMeters = distanceMeters,
                    estimatedSeconds = estimatedSeconds,
                    waypointsCount = waypointsCount,
                    routeMode = routeMode,
                    plannedCommands = plannedCommands,
                    selectedPoint = selectedPoint
                )
            )
        } catch (exception: Exception) {
            Log.e("RobotNavBridge", "Failed to parse telemetry JSON", exception)
        }
    }
}
