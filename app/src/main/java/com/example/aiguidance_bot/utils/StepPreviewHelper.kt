package com.example.aiguidance_bot.utils

import android.app.AlertDialog
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.view.Gravity
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import com.example.aiguidance_bot.data.DirectionStep

/**
 * Loads real campus landmark photos from assets/step_photos/<image> if available,
 * or renders a crisp, offline-safe architectural waypoint preview illustration.
 */
object StepPreviewHelper {

    fun buildAssetCandidates(step: DirectionStep): List<String> {
        val candidates = linkedSetOf<String>()
        val img = step.image.trim().removePrefix("step_photos/")
        if (img.isNotBlank()) {
            candidates.add("step_photos/$img")
            if (img.endsWith(".jpg", ignoreCase = true)) {
                candidates.add("step_photos/${img.dropLast(4)}.png")
            } else if (!img.contains('.')) {
                candidates.add("step_photos/$img.jpg")
                candidates.add("step_photos/$img.png")
            }
        }
        val normalizedNode = step.nodeId.trim().lowercase().replace('-', '_')
        if (normalizedNode.isNotBlank()) {
            candidates.add("step_photos/$normalizedNode.jpg")
            candidates.add("step_photos/$normalizedNode.png")
        }
        return candidates.toList()
    }

    fun loadOrRenderPreview(context: Context, step: DirectionStep): Bitmap {
        val candidates = buildAssetCandidates(step)
        for (path in candidates) {
            try {
                context.assets.open(path).use { stream ->
                    val decoded = BitmapFactory.decodeStream(stream)
                    if (decoded != null) return decoded
                }
            } catch (_: Exception) {
                // Asset not provided yet; render architectural fallback graphic
            }
        }
        return renderWaypointGraphic(step)
    }

    fun stepAccentColor(type: String): Int {
        return when (type.uppercase()) {
            "START" -> Color.parseColor("#10B981")
            "STAIRS" -> Color.parseColor("#F59E0B")
            "BRIDGE" -> Color.parseColor("#8B5CF6")
            "ARRIVE" -> Color.parseColor("#EF4444")
            else -> Color.parseColor("#1987B8")
        }
    }

    fun stepBadgeLabel(step: DirectionStep): String {
        return when (step.type.uppercase()) {
            "START" -> "START • L${step.floor}"
            "STAIRS" -> "STAIRS • L${step.floor}"
            "BRIDGE" -> "WALKWAY • ${step.building}"
            "ARRIVE" -> "ARRIVE • L${step.floor}"
            else -> "CORRIDOR • L${step.floor}"
        }
    }

    fun showFullPhotoDialog(
        context: Context,
        step: DirectionStep,
        totalSteps: Int,
        onSpeakStep: ((String) -> Unit)?
    ) {
        val container = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(40, 36, 40, 28)
            setBackgroundColor(Color.WHITE)
        }

        val badge = TextView(context).apply {
            text = "STEP ${step.stepNumber} OF $totalSteps  •  ${stepBadgeLabel(step)}"
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setTextColor(stepAccentColor(step.type))
        }
        container.addView(badge)

        val title = TextView(context).apply {
            text = step.title
            textSize = 16f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#0F172A"))
            setPadding(0, 8, 0, 16)
        }
        container.addView(title)

        val imageView = ImageView(context).apply {
            setImageBitmap(loadOrRenderPreview(context, step))
            scaleType = ImageView.ScaleType.FIT_CENTER
            adjustViewBounds = true
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
        }
        container.addView(imageView)

        val instruction = TextView(context).apply {
            text = step.instruction
            textSize = 14f
            setTextColor(Color.parseColor("#1E293B"))
            setPadding(0, 18, 0, 8)
        }
        container.addView(instruction)

        if (step.landmark.isNotBlank()) {
            val landmark = TextView(context).apply {
                text = "Landmark: ${step.landmark}"
                textSize = 12f
                setTextColor(Color.parseColor("#475569"))
                setPadding(0, 0, 0, 12)
            }
            container.addView(landmark)
        }

        val builder = AlertDialog.Builder(context)
            .setView(container)
            .setNegativeButton("Close", null)

        if (onSpeakStep != null) {
            builder.setPositiveButton("🔊 Read Step") { _, _ ->
                onSpeakStep(buildSpeechText(step, totalSteps))
            }
        }

        builder.show()
    }

    fun buildSpeechText(step: DirectionStep, totalSteps: Int): String {
        val landmarkPart = if (step.landmark.isNotBlank()) " ${step.landmark}" else ""
        return "Step ${step.stepNumber} of $totalSteps. ${step.title}, ${step.building}, Level ${step.floor}. ${step.instruction}$landmarkPart"
    }

    private fun renderWaypointGraphic(step: DirectionStep): Bitmap {
        val w = 640
        val h = 280
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val accent = stepAccentColor(step.type)

        val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG)
        bgPaint.color = when (step.type.uppercase()) {
            "STAIRS" -> Color.parseColor("#FFFBEB")
            "BRIDGE" -> Color.parseColor("#F5F3FF")
            "ARRIVE" -> Color.parseColor("#FEF2F2")
            "START" -> Color.parseColor("#ECFDF5")
            else -> Color.parseColor("#F0F9FF")
        }
        c.drawRect(0f, 0f, w.toFloat(), h.toFloat(), bgPaint)

        val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 6f
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
            color = accent
        }
        val fillSoft = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = accent
            alpha = 38
        }

        when (step.type.uppercase()) {
            "STAIRS" -> {
                val stairPath = Path().apply {
                    moveTo(150f, 210f)
                    lineTo(230f, 210f)
                    lineTo(230f, 172f)
                    lineTo(310f, 172f)
                    lineTo(310f, 134f)
                    lineTo(390f, 134f)
                    lineTo(390f, 96f)
                    lineTo(480f, 96f)
                }
                c.drawPath(stairPath, strokePaint)
                // Arrow pointing up/along
                c.drawLine(200f, 130f, 340f, 70f, strokePaint)
                c.drawLine(312f, 65f, 340f, 70f, strokePaint)
                c.drawLine(340f, 70f, 326f, 96f, strokePaint)
            }
            "BRIDGE" -> {
                c.drawRoundRect(RectF(100f, 80f, 540f, 200f), 20f, 20f, fillSoft)
                c.drawLine(100f, 185f, 540f, 185f, strokePaint)
                c.drawLine(200f, 135f, 440f, 135f, strokePaint)
                c.drawLine(416f, 117f, 440f, 135f, strokePaint)
                c.drawLine(416f, 153f, 440f, 135f, strokePaint)
            }
            "ARRIVE" -> {
                val door = RectF(250f, 68f, 390f, 224f)
                c.drawRoundRect(door, 12f, 12f, fillSoft)
                c.drawRoundRect(door, 12f, 12f, strokePaint)
                val plaque = RectF(270f, 92f, 370f, 126f)
                val plaquePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = accent }
                c.drawRoundRect(plaque, 8f, 8f, plaquePaint)
                c.drawCircle(368f, 156f, 8f, plaquePaint)
            }
            else -> {
                // Corridor / Start perspective
                val corridor = Path().apply {
                    moveTo(90f, 225f)
                    lineTo(230f, 90f)
                    lineTo(410f, 90f)
                    lineTo(550f, 225f)
                    close()
                }
                c.drawPath(corridor, fillSoft)
                c.drawLine(90f, 225f, 230f, 90f, strokePaint)
                c.drawLine(550f, 225f, 410f, 90f, strokePaint)
                // Forward direction arrow
                c.drawLine(320f, 206f, 320f, 120f, strokePaint)
                c.drawLine(296f, 144f, 320f, 120f, strokePaint)
                c.drawLine(344f, 144f, 320f, 120f, strokePaint)
            }
        }

        // Top-left pill badge
        val badgePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = accent }
        c.drawRoundRect(RectF(20f, 18f, 250f, 56f), 14f, 14f, badgePaint)
        val badgeTextPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE
            textSize = 20f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        c.drawText(stepBadgeLabel(step), 36f, 44f, badgeTextPaint)

        // Bottom caption bar
        val footerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#E6FFFFFF")
        }
        c.drawRect(0f, h - 52f, w.toFloat(), h.toFloat(), footerPaint)
        val titlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#0F172A")
            textSize = 22f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
        }
        val clippedTitle = if (step.title.length > 42) step.title.take(39) + "..." else step.title
        c.drawText(clippedTitle, 20f, h - 18f, titlePaint)

        return bmp
    }
}
