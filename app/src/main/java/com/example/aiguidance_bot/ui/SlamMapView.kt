package com.example.aiguidance_bot.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import com.example.aiguidance_bot.telemetry.ReemanMapMetadata
import com.example.aiguidance_bot.telemetry.ReemanMapProjection
import com.example.aiguidance_bot.telemetry.ReemanSavedPosition
import com.example.aiguidance_bot.telemetry.SpeakingInfoPoint
import kotlin.math.atan2
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * Pure Kotlin gesture and hit-test helpers for [SlamMapView] so tap thresholds and
 * pin proximity calculations can be unit-tested on the JVM without Android View dependencies.
 */
object SlamMapGestureMath {

    /**
     * Returns `true` when pointer displacement `(dxPx, dyPx)` stays within [slopPx].
     */
    fun isSingleTap(dxPx: Float, dyPx: Float, slopPx: Float = 12f): Boolean {
        if (!dxPx.isFinite() || !dyPx.isFinite() || !slopPx.isFinite() || slopPx < 0f) {
            return false
        }
        return hypot(dxPx.toDouble(), dyPx.toDouble()) <= slopPx.toDouble()
    }

    /**
     * Returns the nearest [ReemanSavedPosition] within [hitRadiusPx] of `(tapX, tapY)`,
     * or `null` when [screenPins] is empty or all pins lie outside [hitRadiusPx].
     */
    fun findNearestPosition(
        tapX: Float,
        tapY: Float,
        screenPins: List<Pair<ReemanSavedPosition, Pair<Float, Float>>>,
        hitRadiusPx: Float = 36f
    ): ReemanSavedPosition? {
        if (screenPins.isEmpty() || !tapX.isFinite() || !tapY.isFinite() || !hitRadiusPx.isFinite() || hitRadiusPx < 0f) {
            return null
        }
        var nearest: ReemanSavedPosition? = null
        var nearestDist = Double.POSITIVE_INFINITY
        val maxDist = hitRadiusPx.toDouble()
        for ((position, screenPt) in screenPins) {
            val (px, py) = screenPt
            if (!px.isFinite() || !py.isFinite()) continue
            val dist = hypot((tapX - px).toDouble(), (tapY - py).toDouble())
            if (dist <= maxDist && dist < nearestDist) {
                nearestDist = dist
                nearest = position
            }
        }
        return nearest
    }

    /**
     * Wraps [angleRad] into `(-π, π]`. Returns `0.0` for non-finite values.
     */
    fun normalizeAngleRad(angleRad: Double): Double {
        if (!angleRad.isFinite()) return 0.0
        var wrapped = (angleRad + Math.PI) % (2.0 * Math.PI)
        if (wrapped < 0.0) wrapped += 2.0 * Math.PI
        wrapped -= Math.PI
        return if (wrapped <= -Math.PI) Math.PI else wrapped
    }

    /**
     * Returns the ROS world heading in radians from `(fromX, fromY)` to `(toX, toY)`,
     * or `0.0` when inputs are non-finite or the points coincide.
     */
    fun bearingRad(fromX: Float, fromY: Float, toX: Float, toY: Float): Double {
        if (!fromX.isFinite() || !fromY.isFinite() || !toX.isFinite() || !toY.isFinite()) {
            return 0.0
        }
        val dx = (toX - fromX).toDouble()
        val dy = (toY - fromY).toDouble()
        if (hypot(dx, dy) < 1e-4) return 0.0
        return normalizeAngleRad(atan2(dy, dx))
    }
}

/**
 * Interactive 2D Reeman SLAM occupancy-grid canvas with pinch-to-zoom, pan,
 * virtual wall / LiDAR / saved-position / robot-pose overlays, and tap-to-drop navigation target.
 */
class SlamMapView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    companion object {
        private const val TEAL_BACKGROUND_HEX = "#2E8B99"
        private const val MIN_ZOOM = 0.5f
        private const val MAX_ZOOM = 8.0f
        private const val BUTTON_ZOOM_STEP = 1.3f
    }

    var onMapWorldTapped: ((worldX: Double, worldY: Double) -> Unit)? = null
    var onSavedPositionTapped: ((ReemanSavedPosition) -> Unit)? = null
    var isRelocateDragEnabled: Boolean = false
    var onRelocateHeadingChanged: ((thetaRad: Double) -> Unit)? = null

    private var mapBitmap: Bitmap? = null
    private var mapMetadata: ReemanMapMetadata? = null

    private var poseX: Float? = null
    private var poseY: Float? = null
    private var poseThetaRad: Float = 0f
    private var laserPts: List<Pair<Float, Float>> = emptyList()
    private var wallPts: List<Pair<Float, Float>> = emptyList()
    private var savedPositions: List<ReemanSavedPosition> = emptyList()
    private var pendingTargetWorld: Pair<Float, Float>? = null
    private var relocatePreviewWorld: Triple<Float, Float, Double>? = null
    private var loopWaypoints: List<ReemanSavedPosition> = emptyList()
    private var activeLoopIndex: Int = -1
    private var speakingPathPoints: List<ReemanSavedPosition> = emptyList()
    private var speakingInfoPoints: List<SpeakingInfoPoint> = emptyList()
    private var activeSpeakingPathIndex: Int = -1
    private var editingHighlightKind: String? = null
    private var editingHighlightIndex: Int = -1

    private var showPositions: Boolean = true
    private var showLaser: Boolean = true
    private var showWalls: Boolean = true

    private val displayMatrix = Matrix()
    private val inverseMatrix = Matrix()
    private val matrixValues = FloatArray(9)
    private val scratchPt = FloatArray(2)
    private val scratchPt2 = FloatArray(2)
    private var baseFitScale: Float = 1f
    private var hasFittedInitialMap: Boolean = false
    private var needsFitReset: Boolean = false

    private val density = resources.displayMetrics.density
    private val tapSlopPx = max(12f, 8f * density)
    private val pinHitRadiusPx = max(36f, 24f * density)

    private var activePointerId = MotionEvent.INVALID_POINTER_ID
    private var downX = 0f
    private var downY = 0f
    private var lastTouchX = 0f
    private var lastTouchY = 0f
    private var hasMovedBeyondSlop = false
    private var wasMultiTouch = false

    private val backgroundColor = Color.parseColor(TEAL_BACKGROUND_HEX)
    private val bitmapPaint = Paint().apply {
        isAntiAlias = false
        isFilterBitmap = false
    }
    private val wallPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EF4444")
        style = Paint.Style.STROKE
        strokeWidth = 2.5f * density
        strokeCap = Paint.Cap.ROUND
        pathEffect = DashPathEffect(floatArrayOf(6f * density, 6f * density), 0f)
    }
    private val loopLinePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        style = Paint.Style.STROKE
        strokeWidth = 3f * density
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val loopBadgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#0284C7")
        style = Paint.Style.FILL
    }
    private val loopActiveBadgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F59E0B")
        style = Paint.Style.FILL
    }
    private val loopNumberPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 11f * density
        isFakeBoldText = true
        textAlign = Paint.Align.CENTER
    }
    private val loopPath = Path()
    private val speakingLinePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#10B981")
        style = Paint.Style.STROKE
        strokeWidth = 3f * density
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val speakingBadgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#059669")
        style = Paint.Style.FILL
    }
    private val speakingActiveBadgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#34D399")
        style = Paint.Style.FILL
    }
    private val speakingPath = Path()
    private val speakingInfoFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EA580C")
        style = Paint.Style.FILL
    }
    private val editingHighlightPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22D3EE")
        style = Paint.Style.STROKE
        strokeWidth = 3f * density
        pathEffect = DashPathEffect(floatArrayOf(5f * density, 4f * density), 0f)
    }
    private val laserPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#F97316")
        style = Paint.Style.FILL
    }
    private val pinFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EC4899")
        style = Paint.Style.FILL
    }
    private val pinChargerFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#DB2777")
        style = Paint.Style.FILL
    }
    private val pinBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        style = Paint.Style.STROKE
        strokeWidth = 2f * density
    }
    private val labelBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#B30F172A")
        style = Paint.Style.FILL
    }
    private val labelTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 11f * density
        isFakeBoldText = true
    }
    private val targetHaloPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#800F172A")
        style = Paint.Style.STROKE
        strokeWidth = 4f * density
    }
    private val targetPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FACC15")
        style = Paint.Style.STROKE
        strokeWidth = 2.2f * density
        strokeCap = Paint.Cap.ROUND
    }
    private val targetCenterPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FACC15")
        style = Paint.Style.FILL
    }
    private val robotFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22C55E")
        style = Paint.Style.FILL
    }
    private val relocateFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#4D22D3EE")
        style = Paint.Style.FILL
    }
    private val relocateRingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22D3EE")
        style = Paint.Style.STROKE
        strokeWidth = 3f * density
    }
    private val relocateArrowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22D3EE")
        style = Paint.Style.FILL
    }
    private val robotBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        style = Paint.Style.STROKE
        strokeWidth = 2f * density
    }
    private val robotArrowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        style = Paint.Style.FILL
    }

    private val wallPath = Path()
    private val robotArrowPath = Path()
    private val labelRect = RectF()

    private val scaleDetector = ScaleGestureDetector(
        context,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                applyZoom(detector.scaleFactor, detector.focusX, detector.focusY)
                return true
            }
        }
    )

    fun updateMapBitmap(bitmap: Bitmap?, metadata: ReemanMapMetadata?) {
        val isFirstLoad = (bitmap != null && !hasFittedInitialMap)
        this.mapBitmap = bitmap
        this.mapMetadata = metadata
        if (bitmap == null) {
            hasFittedInitialMap = false
            needsFitReset = false
        } else if (isFirstLoad) {
            hasFittedInitialMap = true
            needsFitReset = true
            fitMapToViewIfReady()
        }
        invalidate()
    }

    fun updateTelemetry(
        poseX: Float?,
        poseY: Float?,
        thetaRad: Float,
        laserPts: List<Pair<Float, Float>>,
        wallPts: List<Pair<Float, Float>>,
        savedPositions: List<ReemanSavedPosition>
    ) {
        this.poseX = poseX
        this.poseY = poseY
        this.poseThetaRad = thetaRad
        this.laserPts = laserPts
        this.wallPts = wallPts
        this.savedPositions = savedPositions
        invalidate()
    }

    fun setLayerVisibility(showPositions: Boolean, showLaser: Boolean, showWalls: Boolean) {
        this.showPositions = showPositions
        this.showLaser = showLaser
        this.showWalls = showWalls
        invalidate()
    }

    fun setPendingTarget(worldX: Float?, worldY: Float?) {
        this.pendingTargetWorld = if (
            worldX != null && worldY != null && worldX.isFinite() && worldY.isFinite()
        ) {
            worldX to worldY
        } else {
            null
        }
        invalidate()
    }

    fun setRelocatePreview(worldX: Float?, worldY: Float?, thetaRad: Double = 0.0) {
        this.relocatePreviewWorld = if (
            worldX != null && worldY != null && worldX.isFinite() && worldY.isFinite()
        ) {
            Triple(worldX, worldY, SlamMapGestureMath.normalizeAngleRad(thetaRad))
        } else {
            null
        }
        invalidate()
    }

    fun getRelocatePreview(): Triple<Float, Float, Double>? = relocatePreviewWorld

    fun setLoopWaypoints(waypoints: List<ReemanSavedPosition>, activeIndex: Int = -1) {
        this.loopWaypoints = waypoints.toList()
        this.activeLoopIndex = activeIndex
        invalidate()
    }

    fun setSpeakingTourOverlays(
        pathPoints: List<ReemanSavedPosition>,
        infoPoints: List<SpeakingInfoPoint>,
        activePathIndex: Int = -1
    ) {
        this.speakingPathPoints = pathPoints.toList()
        this.speakingInfoPoints = infoPoints.toList()
        this.activeSpeakingPathIndex = activePathIndex
        invalidate()
    }

    fun setEditingHighlight(kind: String?, index: Int) {
        this.editingHighlightKind = kind
        this.editingHighlightIndex = index
        invalidate()
    }

    fun zoomIn() {
        if (width <= 0 || height <= 0) return
        applyZoom(BUTTON_ZOOM_STEP, width / 2f, height / 2f)
    }

    fun zoomOut() {
        if (width <= 0 || height <= 0) return
        applyZoom(1f / BUTTON_ZOOM_STEP, width / 2f, height / 2f)
    }

    fun resetExtent() {
        needsFitReset = true
        fitMapToViewIfReady()
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        if (w > 0 && h > 0 && (needsFitReset || (oldw == 0 && oldh == 0))) {
            fitMapToViewIfReady()
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        canvas.drawColor(backgroundColor)

        if (needsFitReset) {
            fitMapToViewIfReady()
        }

        mapBitmap?.let { bmp ->
            canvas.drawBitmap(bmp, displayMatrix, bitmapPaint)
        }

        val meta = mapMetadata ?: return

        if (showWalls && wallPts.isNotEmpty()) {
            drawVirtualWalls(canvas, meta)
        }
        if (showLaser && laserPts.isNotEmpty()) {
            drawLaserPoints(canvas, meta)
        }
        if (showPositions && savedPositions.isNotEmpty()) {
            drawSavedPositions(canvas, meta)
        }
        if (loopWaypoints.isNotEmpty()) {
            drawLoopWaypoints(canvas, meta)
        }
        if (speakingInfoPoints.isNotEmpty()) {
            drawSpeakingInfoPoints(canvas, meta)
        }
        if (speakingPathPoints.isNotEmpty()) {
            drawSpeakingPath(canvas, meta)
        }
        pendingTargetWorld?.let { (tx, ty) ->
            drawPendingTarget(canvas, meta, tx, ty)
        }
        relocatePreviewWorld?.let { (rxPreview, ryPreview, rTheta) ->
            drawRelocatePreview(canvas, meta, rxPreview, ryPreview, rTheta.toFloat())
        }
        val rx = poseX
        val ry = poseY
        if (rx != null && ry != null) {
            drawRobotPose(canvas, meta, rx, ry, poseThetaRad)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)

        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                activePointerId = event.getPointerId(0)
                downX = event.x
                downY = event.y
                lastTouchX = event.x
                lastTouchY = event.y
                hasMovedBeyondSlop = false
                wasMultiTouch = false
                parent?.requestDisallowInterceptTouchEvent(true)
            }
            MotionEvent.ACTION_POINTER_DOWN -> {
                wasMultiTouch = true
            }
            MotionEvent.ACTION_MOVE -> {
                val idx = event.findPointerIndex(activePointerId)
                if (idx >= 0) {
                    val x = event.getX(idx)
                    val y = event.getY(idx)
                    if (!scaleDetector.isInProgress && !wasMultiTouch) {
                        if (!hasMovedBeyondSlop &&
                            !SlamMapGestureMath.isSingleTap(x - downX, y - downY, tapSlopPx)
                        ) {
                            hasMovedBeyondSlop = true
                        }
                        if (hasMovedBeyondSlop) {
                            val preview = relocatePreviewWorld
                            val meta = mapMetadata
                            if (isRelocateDragEnabled && preview != null && meta != null &&
                                displayMatrix.invert(inverseMatrix)
                            ) {
                                scratchPt[0] = x
                                scratchPt[1] = y
                                inverseMatrix.mapPoints(scratchPt)
                                val worldPt = ReemanMapProjection.imagePixelToWorld(scratchPt[0], scratchPt[1], meta)
                                if (worldPt != null) {
                                    val newTheta = SlamMapGestureMath.bearingRad(
                                        preview.first,
                                        preview.second,
                                        worldPt.first,
                                        worldPt.second
                                    )
                                    relocatePreviewWorld = Triple(preview.first, preview.second, newTheta)
                                    onRelocateHeadingChanged?.invoke(newTheta)
                                    invalidate()
                                }
                            } else {
                                displayMatrix.postTranslate(x - lastTouchX, y - lastTouchY)
                                invalidate()
                            }
                        }
                    }
                    lastTouchX = x
                    lastTouchY = y
                }
            }
            MotionEvent.ACTION_POINTER_UP -> {
                val pointerIndex = event.actionIndex
                val pointerId = event.getPointerId(pointerIndex)
                if (pointerId == activePointerId) {
                    val newIndex = if (pointerIndex == 0) 1 else 0
                    if (newIndex < event.pointerCount) {
                        activePointerId = event.getPointerId(newIndex)
                        lastTouchX = event.getX(newIndex)
                        lastTouchY = event.getY(newIndex)
                    }
                }
            }
            MotionEvent.ACTION_UP -> {
                val idx = event.findPointerIndex(activePointerId)
                val upX = if (idx >= 0) event.getX(idx) else event.x
                val upY = if (idx >= 0) event.getY(idx) else event.y
                if (!wasMultiTouch &&
                    !hasMovedBeyondSlop &&
                    !scaleDetector.isInProgress &&
                    SlamMapGestureMath.isSingleTap(upX - downX, upY - downY, tapSlopPx)
                ) {
                    handleSingleTap(upX, upY)
                    performClick()
                }
                activePointerId = MotionEvent.INVALID_POINTER_ID
                parent?.requestDisallowInterceptTouchEvent(false)
            }
            MotionEvent.ACTION_CANCEL -> {
                activePointerId = MotionEvent.INVALID_POINTER_ID
                parent?.requestDisallowInterceptTouchEvent(false)
            }
        }
        return true
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }

    private fun handleSingleTap(tapX: Float, tapY: Float) {
        val meta = mapMetadata ?: return

        if (showPositions && savedPositions.isNotEmpty()) {
            val screenPins = buildScreenPins(meta)
            val hit = SlamMapGestureMath.findNearestPosition(
                tapX = tapX,
                tapY = tapY,
                screenPins = screenPins,
                hitRadiusPx = pinHitRadiusPx
            )
            if (hit != null) {
                onSavedPositionTapped?.invoke(hit)
                return
            }
        }

        if (!displayMatrix.invert(inverseMatrix)) return
        scratchPt[0] = tapX
        scratchPt[1] = tapY
        inverseMatrix.mapPoints(scratchPt)
        val imgPx = scratchPt[0]
        val imgPy = scratchPt[1]
        val boundW = (mapBitmap?.width ?: meta.width).toFloat()
        val boundH = (mapBitmap?.height ?: meta.height).toFloat()
        if (imgPx in 0f..boundW && imgPy in 0f..boundH) {
            val world = ReemanMapProjection.imagePixelToWorld(imgPx, imgPy, meta) ?: return
            onMapWorldTapped?.invoke(world.first.toDouble(), world.second.toDouble())
        }
    }

    private fun buildScreenPins(meta: ReemanMapMetadata): List<Pair<ReemanSavedPosition, Pair<Float, Float>>> {
        val pins = ArrayList<Pair<ReemanSavedPosition, Pair<Float, Float>>>(savedPositions.size)
        for (pos in savedPositions) {
            if (worldToScreenXY(pos.x.toFloat(), pos.y.toFloat(), meta, scratchPt)) {
                pins.add(pos to (scratchPt[0] to scratchPt[1]))
            }
        }
        return pins
    }

    private fun fitMapToViewIfReady(): Boolean {
        val viewW = width.toFloat()
        val viewH = height.toFloat()
        if (viewW <= 0f || viewH <= 0f) return false

        val contentW = (mapBitmap?.width ?: mapMetadata?.width ?: 0).toFloat()
        val contentH = (mapBitmap?.height ?: mapMetadata?.height ?: 0).toFloat()
        if (contentW <= 0f || contentH <= 0f) return false

        val fitScale = min(viewW / contentW, viewH / contentH)
        val dx = (viewW - contentW * fitScale) / 2f
        val dy = (viewH - contentH * fitScale) / 2f

        displayMatrix.reset()
        displayMatrix.postScale(fitScale, fitScale)
        displayMatrix.postTranslate(dx, dy)
        baseFitScale = fitScale
        needsFitReset = false
        return true
    }

    private fun applyZoom(scaleFactor: Float, focusX: Float, focusY: Float) {
        if (!scaleFactor.isFinite() || scaleFactor <= 0f) return
        displayMatrix.getValues(matrixValues)
        val currentScale = hypot(
            matrixValues[Matrix.MSCALE_X].toDouble(),
            matrixValues[Matrix.MSKEW_Y].toDouble()
        ).toFloat()
        if (currentScale <= 0f) return

        val minScale = baseFitScale * MIN_ZOOM
        val maxScale = baseFitScale * MAX_ZOOM
        val clampedTarget = (currentScale * scaleFactor).coerceIn(minScale, maxScale)
        val effectiveFactor = clampedTarget / currentScale
        if (effectiveFactor.isFinite() && effectiveFactor > 0f) {
            displayMatrix.postScale(effectiveFactor, effectiveFactor, focusX, focusY)
            invalidate()
        }
    }

    private fun worldToScreenXY(
        worldX: Float,
        worldY: Float,
        meta: ReemanMapMetadata,
        out: FloatArray
    ): Boolean {
        val imgPt = ReemanMapProjection.worldToImagePixel(worldX, worldY, meta) ?: return false
        out[0] = imgPt.first
        out[1] = imgPt.second
        displayMatrix.mapPoints(out)
        return out[0].isFinite() && out[1].isFinite()
    }

    private fun drawVirtualWalls(canvas: Canvas, meta: ReemanMapMetadata) {
        wallPath.reset()
        var hasSegments = false
        var i = 0
        while (i + 1 < wallPts.size) {
            val start = wallPts[i]
            val end = wallPts[i + 1]
            if (worldToScreenXY(start.first, start.second, meta, scratchPt) &&
                worldToScreenXY(end.first, end.second, meta, scratchPt2)
            ) {
                wallPath.moveTo(scratchPt[0], scratchPt[1])
                wallPath.lineTo(scratchPt2[0], scratchPt2[1])
                hasSegments = true
            }
            i += 2
        }
        if (hasSegments) {
            canvas.drawPath(wallPath, wallPaint)
        }
        if (wallPts.size % 2 == 1) {
            val orphan = wallPts.last()
            if (worldToScreenXY(orphan.first, orphan.second, meta, scratchPt)) {
                canvas.drawCircle(scratchPt[0], scratchPt[1], 3f * density, wallPaint)
            }
        }
    }

    private fun drawLaserPoints(canvas: Canvas, meta: ReemanMapMetadata) {
        val dotRadius = 2.5f * density
        for ((wx, wy) in laserPts) {
            if (worldToScreenXY(wx, wy, meta, scratchPt)) {
                canvas.drawCircle(scratchPt[0], scratchPt[1], dotRadius, laserPaint)
            }
        }
    }

    private fun drawSavedPositions(canvas: Canvas, meta: ReemanMapMetadata) {
        val pinRadius = 7f * density
        val chargerRadius = 8.5f * density
        val padH = 5f * density
        val padV = 2.5f * density
        val cornerRadius = 4f * density
        val fm = labelTextPaint.fontMetrics

        for (pos in savedPositions) {
            if (!worldToScreenXY(pos.x.toFloat(), pos.y.toFloat(), meta, scratchPt)) continue
            val sx = scratchPt[0]
            val sy = scratchPt[1]
            val isCharger = pos.name.equals("charging_pile", ignoreCase = true)
            val r = if (isCharger) chargerRadius else pinRadius

            canvas.drawCircle(sx, sy, r, if (isCharger) pinChargerFillPaint else pinFillPaint)
            canvas.drawCircle(sx, sy, r, pinBorderPaint)

            if (pos.name.isNotBlank()) {
                val textWidth = labelTextPaint.measureText(pos.name)
                val textHeight = fm.descent - fm.ascent
                val left = sx + r + 4f * density
                val top = sy - textHeight / 2f - padV
                labelRect.set(left, top, left + textWidth + padH * 2f, top + textHeight + padV * 2f)
                canvas.drawRoundRect(labelRect, cornerRadius, cornerRadius, labelBgPaint)
                canvas.drawText(pos.name, left + padH, top + padV - fm.ascent, labelTextPaint)
            }
        }
    }

    private fun drawLoopWaypoints(canvas: Canvas, meta: ReemanMapMetadata) {
        val screenPts = ArrayList<Pair<Float, Float>>(loopWaypoints.size)
        for (wp in loopWaypoints) {
            if (worldToScreenXY(wp.x.toFloat(), wp.y.toFloat(), meta, scratchPt)) {
                screenPts.add(scratchPt[0] to scratchPt[1])
            }
        }
        if (screenPts.size >= 2) {
            loopPath.reset()
            loopPath.moveTo(screenPts[0].first, screenPts[0].second)
            for (i in 1 until screenPts.size) {
                loopPath.lineTo(screenPts[i].first, screenPts[i].second)
            }
            loopPath.close()
            canvas.drawPath(loopPath, loopLinePaint)
        }
        val badgeRadius = 11f * density
        val textOffsetY = (loopNumberPaint.descent() + loopNumberPaint.ascent()) / 2f
        for (i in screenPts.indices) {
            val (sx, sy) = screenPts[i]
            if (editingHighlightKind == "loop" && editingHighlightIndex == i) {
                canvas.drawCircle(sx, sy, badgeRadius + 6f * density, editingHighlightPaint)
            }
            val fill = if (i == activeLoopIndex) loopActiveBadgePaint else loopBadgePaint
            canvas.drawCircle(sx, sy, badgeRadius, fill)
            canvas.drawCircle(sx, sy, badgeRadius, pinBorderPaint)
            canvas.drawText("${i + 1}", sx, sy - textOffsetY, loopNumberPaint)
        }
    }

    private fun drawSpeakingPath(canvas: Canvas, meta: ReemanMapMetadata) {
        val screenPts = ArrayList<Pair<Float, Float>>(speakingPathPoints.size)
        for (pt in speakingPathPoints) {
            if (worldToScreenXY(pt.x.toFloat(), pt.y.toFloat(), meta, scratchPt)) {
                screenPts.add(scratchPt[0] to scratchPt[1])
            }
        }
        if (screenPts.size >= 2) {
            speakingPath.reset()
            speakingPath.moveTo(screenPts[0].first, screenPts[0].second)
            for (i in 1 until screenPts.size) {
                speakingPath.lineTo(screenPts[i].first, screenPts[i].second)
            }
            speakingPath.close()
            canvas.drawPath(speakingPath, speakingLinePaint)
        }
        val badgeRadius = 11.5f * density
        val textOffsetY = (loopNumberPaint.descent() + loopNumberPaint.ascent()) / 2f
        for (i in screenPts.indices) {
            val (sx, sy) = screenPts[i]
            if (editingHighlightKind == "speaking_path" && editingHighlightIndex == i) {
                canvas.drawCircle(sx, sy, badgeRadius + 6f * density, editingHighlightPaint)
            }
            val fill = if (i == activeSpeakingPathIndex) speakingActiveBadgePaint else speakingBadgePaint
            canvas.drawCircle(sx, sy, badgeRadius, fill)
            canvas.drawCircle(sx, sy, badgeRadius, pinBorderPaint)
            canvas.drawText("P${i + 1}", sx, sy - textOffsetY, loopNumberPaint)
        }
    }

    private fun drawSpeakingInfoPoints(canvas: Canvas, meta: ReemanMapMetadata) {
        val markerRadius = 8.5f * density
        val padH = 5f * density
        val padV = 2.5f * density
        val cornerRadius = 4f * density
        val fm = labelTextPaint.fontMetrics

        for ((i, ip) in speakingInfoPoints.withIndex()) {
            val wx = ip.x.toFloat()
            val wy = ip.y.toFloat()
            if (!worldToScreenXY(wx, wy, meta, scratchPt)) continue
            val sx = scratchPt[0]
            val sy = scratchPt[1]

            if (editingHighlightKind == "speaking_info" && editingHighlightIndex == i) {
                canvas.drawCircle(sx, sy, markerRadius + 6f * density, editingHighlightPaint)
            }

            canvas.drawCircle(sx, sy, markerRadius, speakingInfoFillPaint)
            canvas.drawCircle(sx, sy, markerRadius, pinBorderPaint)

            if (ip.name.isNotBlank()) {
                val textWidth = labelTextPaint.measureText(ip.name)
                val textHeight = fm.descent - fm.ascent
                val left = sx + markerRadius + 4f * density
                val top = sy - textHeight / 2f - padV
                labelRect.set(left, top, left + textWidth + padH * 2f, top + textHeight + padV * 2f)
                canvas.drawRoundRect(labelRect, cornerRadius, cornerRadius, labelBgPaint)
                canvas.drawText(ip.name, left + padH, top + padV - fm.ascent, labelTextPaint)
            }
        }
    }

    private fun drawPendingTarget(
        canvas: Canvas,
        meta: ReemanMapMetadata,
        worldX: Float,
        worldY: Float
    ) {
        if (!worldToScreenXY(worldX, worldY, meta, scratchPt)) return
        val sx = scratchPt[0]
        val sy = scratchPt[1]
        val ringR = 11f * density
        val arm = 16f * density

        canvas.drawCircle(sx, sy, ringR, targetHaloPaint)
        canvas.drawLine(sx - arm, sy, sx + arm, sy, targetHaloPaint)
        canvas.drawLine(sx, sy - arm, sx, sy + arm, targetHaloPaint)

        canvas.drawCircle(sx, sy, ringR, targetPaint)
        canvas.drawLine(sx - arm, sy, sx + arm, sy, targetPaint)
        canvas.drawLine(sx, sy - arm, sx, sy + arm, targetPaint)
        canvas.drawCircle(sx, sy, 3f * density, targetCenterPaint)
    }

    private fun drawRelocatePreview(
        canvas: Canvas,
        meta: ReemanMapMetadata,
        worldX: Float,
        worldY: Float,
        thetaRad: Float
    ) {
        if (!thetaRad.isFinite()) return
        if (!worldToScreenXY(worldX, worldY, meta, scratchPt)) return
        val rx = scratchPt[0]
        val ry = scratchPt[1]
        val bodyRadius = 15f * density
        val shaftLen = 30f * density

        canvas.drawCircle(rx, ry, bodyRadius, relocateFillPaint)
        canvas.drawCircle(rx, ry, bodyRadius, relocateRingPaint)

        // ROS +theta is counter-clockwise with 0 rad along +X; Android canvas rotates clockwise.
        val screenAngleDeg = -Math.toDegrees(thetaRad.toDouble()).toFloat()
        canvas.save()
        canvas.translate(rx, ry)
        canvas.rotate(screenAngleDeg)
        canvas.drawLine(0f, 0f, shaftLen, 0f, relocateRingPaint)
        robotArrowPath.reset()
        robotArrowPath.moveTo(shaftLen + 8f * density, 0f)
        robotArrowPath.lineTo(shaftLen - 5f * density, -7f * density)
        robotArrowPath.lineTo(shaftLen - 5f * density, 7f * density)
        robotArrowPath.close()
        canvas.drawPath(robotArrowPath, relocateArrowPaint)
        canvas.restore()
    }

    private fun drawRobotPose(
        canvas: Canvas,
        meta: ReemanMapMetadata,
        worldX: Float,
        worldY: Float,
        thetaRad: Float
    ) {
        if (!thetaRad.isFinite()) return
        if (!worldToScreenXY(worldX, worldY, meta, scratchPt)) return
        val rx = scratchPt[0]
        val ry = scratchPt[1]
        val bodyRadius = 11f * density

        canvas.drawCircle(rx, ry, bodyRadius, robotFillPaint)
        canvas.drawCircle(rx, ry, bodyRadius, robotBorderPaint)

        // ROS +theta is counter-clockwise with 0 rad along +X; Android canvas rotates clockwise.
        val screenAngleDeg = -Math.toDegrees(thetaRad.toDouble()).toFloat()
        canvas.save()
        canvas.translate(rx, ry)
        canvas.rotate(screenAngleDeg)
        robotArrowPath.reset()
        robotArrowPath.moveTo(bodyRadius * 0.72f, 0f)
        robotArrowPath.lineTo(-bodyRadius * 0.42f, -bodyRadius * 0.48f)
        robotArrowPath.lineTo(-bodyRadius * 0.18f, 0f)
        robotArrowPath.lineTo(-bodyRadius * 0.42f, bodyRadius * 0.48f)
        robotArrowPath.close()
        canvas.drawPath(robotArrowPath, robotArrowPaint)
        canvas.restore()
    }
}
