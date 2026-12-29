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

class RobotEyesView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    enum class Expression { BLINK, HAPPY }

    var expression: Expression = Expression.BLINK
        set(value) {
            if (field == value) return
            field = value
            updateAnimatorState()
            invalidate()
        }

    private var openFraction: Float = 1f
    private var blinkAnimator: ValueAnimator? = null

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
            expression == Expression.BLINK
        if (shouldAnimate) {
            startBlinkAnimator()
        } else {
            stopAnimator()
            openFraction = 1f
        }
    }

    private fun startBlinkAnimator() {
        if (blinkAnimator?.isRunning == true) return
        blinkAnimator?.cancel()
        // Smooth 4.5s loop: eyes stay open ~90% of the time, then blink quickly.
        blinkAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 4500L
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener { anim ->
                val t = anim.animatedValue as Float
                openFraction = when {
                    t < 0.88f -> 1f
                    t < 0.94f -> 1f - ((t - 0.88f) / 0.06f) * 0.9f
                    else -> 0.1f + ((t - 0.94f) / 0.06f) * 0.9f
                }
                invalidate()
            }
            start()
        }
    }

    private fun stopAnimator() {
        blinkAnimator?.cancel()
        blinkAnimator = null
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val centerY = h * 0.5f
        val gap = (w * 0.16f).coerceAtLeast(24f)

        when (expression) {
            Expression.BLINK -> {
                val eyeW = (w * 0.24f).coerceAtMost(h * 0.62f)
                val fullEyeH = (h * 0.72f).coerceAtMost(eyeW * 1.42f)
                val curEyeH = (fullEyeH * openFraction).coerceAtLeast(eyeW * 0.16f)
                val radius = (eyeW * 0.5f).coerceAtMost(curEyeH * 0.5f)
                val glowPad = eyeW * 0.18f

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

            Expression.HAPPY -> {
                val eyeW = (w * 0.25f).coerceAtMost(h * 0.72f)
                val archH = eyeW * 0.65f
                val strokeW = (eyeW * 0.24f).coerceAtLeast(10f)
                happyPaint.strokeWidth = strokeW
                happyGlowPaint.strokeWidth = strokeW * 1.9f

                val leftCx = w * 0.5f - gap * 0.5f - eyeW * 0.5f
                val rightCx = w * 0.5f + gap * 0.5f + eyeW * 0.5f
                val topY = centerY - archH * 0.25f
                val bottomY = topY + archH * 1.4f

                leftRect.set(leftCx - eyeW * 0.5f, topY, leftCx + eyeW * 0.5f, bottomY)
                rightRect.set(rightCx - eyeW * 0.5f, topY, rightCx + eyeW * 0.5f, bottomY)

                canvas.drawArc(leftRect, 200f, 140f, false, happyGlowPaint)
                canvas.drawArc(rightRect, 200f, 140f, false, happyGlowPaint)
                canvas.drawArc(leftRect, 200f, 140f, false, happyPaint)
                canvas.drawArc(rightRect, 200f, 140f, false, happyPaint)
            }
        }
    }
}
