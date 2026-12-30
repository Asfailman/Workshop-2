package com.example.aiguidance_bot.ui

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View
import android.view.animation.LinearInterpolator
import kotlin.math.sin

class RobotEyesView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    enum class Expression { BLINK, HAPPY, SLEEPY, SPEAKING }

    var expression: Expression = Expression.BLINK
        set(value) {
            if (field == value) return
            field = value
            updateAnimatorState()
            invalidate()
        }

    private var openFraction: Float = 1f
    private var animPhase: Float = 0f
    private var eyeAnimator: ValueAnimator? = null

    private val eyePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        style = Paint.Style.FILL
    }

    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#4438BDF8")
        style = Paint.Style.FILL
    }

    private val happyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#38BDF8")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    private val happyGlowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#3338BDF8")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    private val sleepyPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FBBF24")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    private val sleepyGlowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#33FBBF24")
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    private val leftRect = RectF()
    private val rightRect = RectF()

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        updateAnimatorState()
    }

    override fun onDetachedFromWindow() {
        stopAnimator()
        super.onDetachedFromWindow()
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        super.onVisibilityChanged(changedView, visibility)
        updateAnimatorState()
    }

    private fun updateAnimatorState() {
        val shouldAnimate = isAttachedToWindow &&
            visibility == VISIBLE &&
            (expression == Expression.BLINK ||
                expression == Expression.SLEEPY ||
                expression == Expression.SPEAKING)
        if (shouldAnimate) {
            startAnimator()
        } else {
            stopAnimator()
            openFraction = 1f
            animPhase = 0f
        }
    }

    private fun startAnimator() {
        stopAnimator()
        val durationMs = when (expression) {
            Expression.BLINK -> 4500L
            Expression.SLEEPY -> 3200L
            Expression.SPEAKING -> 900L
            Expression.HAPPY -> 1400L
        }
        eyeAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = durationMs
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener { anim ->
                val t = anim.animatedValue as Float
                animPhase = t
                if (expression == Expression.BLINK) {
                    openFraction = when {
                        t < 0.88f -> 1f
                        t < 0.94f -> 1f - ((t - 0.88f) / 0.06f) * 0.9f
                        else -> 0.1f + ((t - 0.94f) / 0.06f) * 0.9f
                    }
                } else {
                    openFraction = 1f
                }
                invalidate()
            }
            start()
        }
    }

    private fun stopAnimator() {
        eyeAnimator?.cancel()
        eyeAnimator = null
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val centerY = h * 0.5f
        val gap = (w * 0.16f).coerceAtLeast(36f)

        when (expression) {
            Expression.BLINK -> drawRoundedEyes(canvas, w, h, centerY, gap, openFraction)

            Expression.SPEAKING -> {
                val pulse = 0.90f + 0.14f * ((sin(animPhase * Math.PI * 2.0) + 1.0) * 0.5).toFloat()
                drawRoundedEyes(canvas, w, h, centerY, gap, pulse)
            }

            Expression.HAPPY -> {
                val eyeW = (w * 0.25f).coerceAtMost(h * 0.78f)
                val archH = eyeW * 0.65f
                val strokeW = (eyeW * 0.22f).coerceAtLeast(12f)
                happyPaint.strokeWidth = strokeW
                happyGlowPaint.strokeWidth = strokeW * 1.9f

                val leftCx = w * 0.5f - gap * 0.5f - eyeW * 0.5f
                val rightCx = w * 0.5f + gap * 0.5f + eyeW * 0.5f
                val topY = centerY - archH * 0.28f
                val bottomY = topY + archH * 1.4f

                leftRect.set(leftCx - eyeW * 0.5f, topY, leftCx + eyeW * 0.5f, bottomY)
                rightRect.set(rightCx - eyeW * 0.5f, topY, rightCx + eyeW * 0.5f, bottomY)

                canvas.drawArc(leftRect, 200f, 140f, false, happyGlowPaint)
                canvas.drawArc(rightRect, 200f, 140f, false, happyGlowPaint)
                canvas.drawArc(leftRect, 200f, 140f, false, happyPaint)
                canvas.drawArc(rightRect, 200f, 140f, false, happyPaint)
            }

            Expression.SLEEPY -> {
                val wave = ((sin(animPhase * Math.PI * 2.0) + 1.0) * 0.5).toFloat()
                val eyeW = (w * 0.25f).coerceAtMost(h * 0.78f) * (0.95f + 0.06f * wave)
                val archH = eyeW * 0.5f
                val strokeW = (eyeW * 0.16f).coerceAtLeast(12f)
                val alpha = (180 + (75 * wave).toInt()).coerceIn(0, 255)
                sleepyPaint.strokeWidth = strokeW
                sleepyPaint.alpha = alpha
                sleepyGlowPaint.strokeWidth = strokeW * 2.0f
                sleepyGlowPaint.alpha = (alpha * 0.35f).toInt()

                val leftCx = w * 0.5f - gap * 0.5f - eyeW * 0.5f
                val rightCx = w * 0.5f + gap * 0.5f + eyeW * 0.5f
                val topY = centerY - archH * 0.9f
                val bottomY = topY + archH * 1.35f

                leftRect.set(leftCx - eyeW * 0.5f, topY, leftCx + eyeW * 0.5f, bottomY)
                rightRect.set(rightCx - eyeW * 0.5f, topY, rightCx + eyeW * 0.5f, bottomY)

                canvas.drawArc(leftRect, 20f, 140f, false, sleepyGlowPaint)
                canvas.drawArc(rightRect, 20f, 140f, false, sleepyGlowPaint)
                canvas.drawArc(leftRect, 20f, 140f, false, sleepyPaint)
                canvas.drawArc(rightRect, 20f, 140f, false, sleepyPaint)
            }
        }
    }

    private fun drawRoundedEyes(
        canvas: Canvas,
        w: Float,
        h: Float,
        centerY: Float,
        gap: Float,
        heightScale: Float
    ) {
        val eyeW = (w * 0.24f).coerceAtMost(h * 0.68f)
        val fullEyeH = (h * 0.80f).coerceAtMost(eyeW * 1.42f)
        val curEyeH = (fullEyeH * heightScale).coerceAtLeast(eyeW * 0.16f)
        val radius = (eyeW * 0.5f).coerceAtMost(curEyeH * 0.5f)
        val glowPad = eyeW * 0.2f

        val leftCx = w * 0.5f - gap * 0.5f - eyeW * 0.5f
        val rightCx = w * 0.5f + gap * 0.5f + eyeW * 0.5f

        leftRect.set(
            leftCx - eyeW * 0.5f - glowPad,
            centerY - curEyeH * 0.5f - glowPad,
            leftCx + eyeW * 0.5f + glowPad,
            centerY + curEyeH * 0.5f + glowPad
        )
        rightRect.set(
            rightCx - eyeW * 0.5f - glowPad,
            centerY - curEyeH * 0.5f - glowPad,
            rightCx + eyeW * 0.5f + glowPad,
            centerY + curEyeH * 0.5f + glowPad
        )
        canvas.drawRoundRect(leftRect, radius + glowPad, radius + glowPad, glowPaint)
        canvas.drawRoundRect(rightRect, radius + glowPad, radius + glowPad, glowPaint)

        leftRect.set(
            leftCx - eyeW * 0.5f,
            centerY - curEyeH * 0.5f,
            leftCx + eyeW * 0.5f,
            centerY + curEyeH * 0.5f
        )
        rightRect.set(
            rightCx - eyeW * 0.5f,
            centerY - curEyeH * 0.5f,
            rightCx + eyeW * 0.5f,
            centerY + curEyeH * 0.5f
        )
        canvas.drawRoundRect(leftRect, radius, radius, eyePaint)
        canvas.drawRoundRect(rightRect, radius, radius, eyePaint)
    }
}
