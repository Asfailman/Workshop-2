package com.example.aiguidance_bot.utils

import android.app.AlertDialog
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.view.LayoutInflater
import android.widget.Button
import android.widget.ImageView
import android.widget.TextView
import com.example.aiguidance_bot.BuildConfig
import com.example.aiguidance_bot.R
import com.example.aiguidance_bot.telemetry.ConversationIdleManager
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

object MapShareQrHelper {

    const val DEFAULT_TTL_MINUTES = 30

    fun buildShareUrl(
        baseUrl: String = BuildConfig.PUBLIC_MAP_URL,
        startName: String?,
        destinationName: String?,
        nowMillis: Long = System.currentTimeMillis(),
        ttlMinutes: Int = DEFAULT_TTL_MINUTES
    ): String {
        val trimmedBase = baseUrl.trim()
        require(trimmedBase.isNotEmpty()) { "publicMapUrl must not be blank" }

        val normalizedBase = if (trimmedBase.contains("?") || trimmedBase.endsWith("/")) {
            trimmedBase
        } else {
            "$trimmedBase/"
        }

        val queryParts = mutableListOf<String>()
        if (!startName.isNullOrBlank()) {
            queryParts.add("start=${encodeQueryValue(startName.trim())}")
        }
        if (!destinationName.isNullOrBlank()) {
            queryParts.add("dest=${encodeQueryValue(destinationName.trim())}")
        }

        val expiryMillis = nowMillis + ttlMinutes.coerceAtLeast(1) * 60L * 1000L
        queryParts.add("exp=$expiryMillis")

        val separator = if (normalizedBase.contains("?")) "&" else "?"
        return normalizedBase + separator + queryParts.joinToString("&")
    }

    fun formatExpiryTime(expiryMillis: Long, locale: Locale = Locale.getDefault()): String {
        val formatter = SimpleDateFormat("hh:mm a", locale)
        return formatter.format(Date(expiryMillis))
    }

    fun generateQrBitmap(content: String, sizePx: Int = 512): Bitmap {
        val hints = mapOf(
            EncodeHintType.MARGIN to 1,
            EncodeHintType.CHARACTER_SET to "UTF-8"
        )
        val matrix = QRCodeWriter().encode(content, BarcodeFormat.QR_CODE, sizePx, sizePx, hints)
        val width = matrix.width
        val height = matrix.height
        val pixels = IntArray(width * height)
        for (y in 0 until height) {
            val rowOffset = y * width
            for (x in 0 until width) {
                pixels[rowOffset + x] = if (matrix[x, y]) Color.BLACK else Color.WHITE
            }
        }
        return Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).apply {
            setPixels(pixels, 0, width, 0, 0, width, height)
        }
    }

    fun showQrDialog(
        context: Context,
        startName: String?,
        destinationName: String?,
        baseUrl: String = BuildConfig.PUBLIC_MAP_URL
    ) {
        ConversationIdleManager.resetIfActive()
        val nowMillis = System.currentTimeMillis()
        val expiryMillis = nowMillis + DEFAULT_TTL_MINUTES * 60L * 1000L
        val shareUrl = buildShareUrl(
            baseUrl = baseUrl,
            startName = startName,
            destinationName = destinationName,
            nowMillis = nowMillis,
            ttlMinutes = DEFAULT_TTL_MINUTES
        )

        val view = LayoutInflater.from(context).inflate(R.layout.dialog_qr_map, null)
        val tvTitle = view.findViewById<TextView>(R.id.tvQrRouteTitle)
        val ivQrCode = view.findViewById<ImageView>(R.id.ivQrCode)
        val tvExpiry = view.findViewById<TextView>(R.id.tvQrExpiry)
        val btnClose = view.findViewById<Button>(R.id.btnCloseQrDialog)

        val cleanStart = startName?.trim().orEmpty()
        val cleanDest = destinationName?.trim().orEmpty()
        tvTitle.text = when {
            cleanStart.isNotEmpty() && cleanDest.isNotEmpty() -> "$cleanStart → $cleanDest"
            cleanDest.isNotEmpty() -> "3D Map: $cleanDest"
            else -> "FTMK 3D Campus Map"
        }
        tvExpiry.text = "Expires at ${formatExpiryTime(expiryMillis)} ($DEFAULT_TTL_MINUTES min)"
        ivQrCode.setImageBitmap(generateQrBitmap(shareUrl, sizePx = 512))

        val dialog = AlertDialog.Builder(context)
            .setView(view)
            .create()
        dialog.window?.setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
        dialog.setOnDismissListener {
            ConversationIdleManager.resetIfActive()
        }
        btnClose.setOnClickListener {
            dialog.dismiss()
        }
        dialog.show()
    }

    private fun encodeQueryValue(value: String): String {
        return URLEncoder.encode(value, "UTF-8").replace("+", "%20")
    }
}
