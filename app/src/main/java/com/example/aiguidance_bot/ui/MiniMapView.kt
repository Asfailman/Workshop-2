package com.example.aiguidance_bot.ui

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.util.AttributeSet
import android.view.View
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

data class MiniMapPoint(val x: Float, val y: Float)

data class MiniMapBounds(
    val minX: Float,
    val maxX: Float,
    val minY: Float,
    val maxY: Float
) {
    val span: Float get() = max(maxX - minX, maxY - minY).coerceAtLeast(1.0f)
}

object MiniMapProjection {
    fun computeBounds(
        pathPoints: List<MiniMapPoint>,
        trailPoints: List<MiniMapPoint>,
        robotPose: MiniMapPoint?
    ): MiniMapBounds {
        val all = ArrayList<MiniMapPoint>(pathPoints.size + trailPoints.size + 2)
        all.addAll(pathPoints)
        all.addAll(trailPoints)
        if (robotPose != null) all.add(robotPose)
        if (all.isEmpty()) return MiniMapBounds(-1.5f, 1.5f, -1.5f, 1.5f)

        var minX = Float.POSITIVE_INFINITY
        var maxX = Float.NEGATIVE_INFINITY
        var minY = Float.POSITIVE_INFINITY
        var maxY = Float.NEGATIVE_INFINITY
        for (p in all) {
            minX = min(minX, p.x)
            maxX = max(maxX, p.x)
            minY = min(minY, p.y)
            maxY = max(maxY, p.y)
        }
        val rawSpan = max(maxX - minX, maxY - minY).coerceAtLeast(2.0f)
        val pad = rawSpan * 0.18f
        val cx = (minX + maxX) / 2f
        val cy = (minY + maxY) / 2f
        val half = rawSpan / 2f + pad
        return MiniMapBounds(cx - half, cx + half, cy - half, cy + half)
    }

    fun toScreen(
        pt: MiniMapPoint,
        bounds: MiniMapBounds,
        widthPx: Float,
        heightPx: Float,
        paddingPx: Float = 18f
    ): Pair<Float, Float> {
        val drawW = (widthPx - paddingPx * 2f).coerceAtLeast(1f)
        val drawH = (heightPx - paddingPx * 2f).coerceAtLeast(1f)
        val scale = min(drawW, drawH) / bounds.span
        val offsetX = paddingPx + (drawW - bounds.span * scale) / 2f
        val offsetY = paddingPx + (drawH - bounds.span * scale) / 2f
        val sx = offsetX + (pt.x - bounds.minX) * scale
        val sy = heightPx - (offsetY + (pt.y - bounds.minY) * scale)
        return sx to sy
    }

    fun totalDistanceMeters(points: List<MiniMapPoint>): Float {
        if (points.size < 2) return 0f
        var sum = 0.0
        for (i in 1 until points.size) {
            val dx = (points[i].x - points[i - 1].x).toDouble()
            val dy = (points[i].y - points[i - 1].y).toDouble()
            sum += kotlin.math.hypot(dx, dy)
        }
        return sum.toFloat()
    }
}

/**
 * Lightweight 2D top-down mini-map showing the recorded patrol path (A -> B -> C -> D -> A),
 * live robot pose & heading arrow, and recent trail.
 */
class MiniMapView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    private var pathPoints: List<MiniMapPoint> = emptyList()
    private var trailPoints: List<MiniMapPoint> = emptyList()
    private var robotPose: MiniMapPoint? = null
    private var robotHeadingDeg: Float = 0f
    private var obstaclePoints: List<MiniMapPoint> = emptyList()

    private val gridPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#1E293B")
        strokeWidth = 1.5f
        style = Paint.Style.STROKE
    }
    private val pathPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        strokeWidth = 4.5f
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val trailPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#4ADE80")
        alpha = 110
        strokeWidth = 2.5f
        style = Paint.Style.STROKE
    }
    private val startPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F59E0B")
        style = Paint.Style.FILL
    }
    private val robotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22C55E")
        style = Paint.Style.FILL
    }
    private val headingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        strokeWidth = 4f
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val obstaclePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EF4444")
        style = Paint.Style.FILL
    }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 22f
        isFakeBoldText = true
    }
    private val originPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#64748B")
        strokeWidth = 2f
        style = Paint.Style.STROKE
    }
    private val scaleTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#94A3B8")
        textSize = 18f
        isFakeBoldText = true
    }

    fun updateMap(
        recordedPath: List<MiniMapPoint>,
        trail: List<MiniMapPoint>,
        pose: MiniMapPoint?,
        headingDeg: Float,
        obstacles: List<MiniMapPoint> = emptyList()
    ) {
        this.pathPoints = recordedPath
        this.trailPoints = trail
        this.robotPose = pose
        this.robotHeadingDeg = headingDeg
        this.obstaclePoints = obstacles
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        canvas.drawColor(Color.parseColor("#0B1120"))

        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        // Subtle 4x4 grid
        val stepX = w / 4f
        val stepY = h / 4f
        for (i in 1..3) {
            canvas.drawLine(stepX * i, 0f, stepX * i, h, gridPaint)
            canvas.drawLine(0f, stepY * i, w, stepY * i, gridPaint)
        }

        val bounds = MiniMapProjection.computeBounds(pathPoints, trailPoints, robotPose)

        // Draw origin (0,0) crosshair so operator always has a fixed spatial anchor
        val (ox0, oy0) = MiniMapProjection.toScreen(MiniMapPoint(0f, 0f), bounds, w, h)
        canvas.drawLine(ox0 - 7f, oy0, ox0 + 7f, oy0, originPaint)
        canvas.drawLine(ox0, oy0 - 7f, ox0, oy0 + 7f, originPaint)
        canvas.drawText("0,0", ox0 + 6f, oy0 + 14f, scaleTextPaint)

        // Draw grid scale indicator in top-left (1 grid cell = span / 4 meters)
        val gridCellMeters = bounds.span / 4f
        canvas.drawText(
            String.format(java.util.Locale.US, "1sq = %.1fm", gridCellMeters),
            10f,
            20f,
            scaleTextPaint
        )

        // Draw trail
        if (trailPoints.size >= 2) {
            val trailPath = Path()
            trailPoints.forEachIndexed { idx, pt ->
                val (sx, sy) = MiniMapProjection.toScreen(pt, bounds, w, h)
                if (idx == 0) trailPath.moveTo(sx, sy) else trailPath.lineTo(sx, sy)
            }
            canvas.drawPath(trailPath, trailPaint)
        }

        // Draw recorded/active path + Start 'A' marker
        if (pathPoints.size >= 2) {
            val routePath = Path()
            pathPoints.forEachIndexed { idx, pt ->
                val (sx, sy) = MiniMapProjection.toScreen(pt, bounds, w, h)
                if (idx == 0) routePath.moveTo(sx, sy) else routePath.lineTo(sx, sy)
            }
            canvas.drawPath(routePath, pathPaint)
        }
        pathPoints.firstOrNull()?.let { startPt ->
            val (sx, sy) = MiniMapProjection.toScreen(startPt, bounds, w, h)
            canvas.drawCircle(sx, sy, 9f, startPaint)
            canvas.drawText("A", sx + 10f, sy - 6f, labelPaint)
        }

        // Draw obstacles
        for (obs in obstaclePoints) {
            val (ox, oy) = MiniMapProjection.toScreen(obs, bounds, w, h)
            canvas.drawCircle(ox, oy, 7f, obstaclePaint)
        }

        // Draw live robot pose + heading arrow
        robotPose?.let { pose ->
            val (rx, ry) = MiniMapProjection.toScreen(pose, bounds, w, h)
            canvas.drawCircle(rx, ry, 10f, robotPaint)
            val rad = Math.toRadians(robotHeadingDeg.toDouble())
            val tipX = rx + (18f * cos(rad)).toFloat()
            val tipY = ry - (18f * sin(rad)).toFloat()
            canvas.drawLine(rx, ry, tipX, tipY, headingPaint)
        }
    }
}
